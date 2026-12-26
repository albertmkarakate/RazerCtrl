"""Thin wrapper around the OpenRazer D-Bus client used by the FastAPI app."""

import glob
import logging
import threading

import dbus
from openrazer.client import DaemonNotFound, DeviceManager
from openrazer.client import constants as razer_constants

from ...dpi import check_stages
from ...frames import FrameStore, check_frame, to_rgb
from ...power import check_idle_time, check_low_battery
from ..driver import OK, PROBLEM, Driver

logger = logging.getLogger(__name__)

# Polling rates to offer when the daemon can't tell us what a device supports.
DEFAULT_POLL_RATES = [125, 500, 1000]

# How often to check that per-key colours are still showing (see frames.py).
FRAME_CHECK_SECONDS = 5

# UI effect names -> OpenRazer fx method that must exist for the effect to be offered.
EFFECT_METHODS = {
    "static": "static",
    "spectrum": "spectrum",
    "wave": "wave",
    "breath": "breath_single",
    "breath_random": "breath_random",
    "reactive": "reactive",
    "starlight": "starlight_single",
    "starlight_random": "starlight_random",
    "ripple": "ripple",
    "none": "none",
}

EFFECT_ALIASES = {
    "breathing": "breath",
    "off": "none",
    "rainbow": "spectrum",
}

# The daemon's name for a zone's current effect -> the app's effect name. Effects missing here
# (dual-colour breathing...) can't be set by the app, so profiles can't save them. The daemon
# doesn't report per-key colours at all: see frames.py.
DAEMON_EFFECTS = {
    "static": "static",
    "spectrum": "spectrum",
    "wave": "wave",
    "breathSingle": "breath",
    "breathMono": "breath",
    "breathRandom": "breath_random",
    "reactive": "reactive",
    "starlightSingle": "starlight",
    "starlightRandom": "starlight_random",
    "ripple": "ripple",
    "none": "none",
}

# Lighting zones beyond the main LED matrix, as exposed under device.fx.misc.
MISC_ZONES = {
    "logo": "logo",
    "scroll": "scroll_wheel",
    "backlight": "backlight",
    "left": "left",
    "right": "right",
}


class OpenRazerService(Driver):
    id = "razer"
    name = "Razer devices"
    service = "OpenRazer"

    def __init__(self, frames=None):
        self.manager = None
        self._stop = threading.Event()
        self.frames = frames if frames is not None else FrameStore()
        self._connect()

    # ---- running -------------------------------------------------------------------

    def start(self):
        threading.Thread(target=self._keep_frames, name="frames", daemon=True).start()

    def shutdown(self):
        self._stop.set()

    def _keep_frames(self):
        """Draw per-key colours again when the daemon has put the old effect back, after the
        device was plugged in again or the daemon restarted."""
        while not self._stop.wait(FRAME_CHECK_SECONDS):
            try:
                for serial in self.restore_frames():
                    logger.info("Drew the per-key colours of %s again", serial)
            except Exception as e:
                logger.debug("Checking per-key colours failed: %s", e)

    def status(self):
        if self.check_daemon():
            return OK, "Through OpenRazer's service and kernel drivers."
        return PROBLEM, "OpenRazer's service isn't running: the Setup tab has the command."

    # ---- daemon / device lookup -------------------------------------------------

    def _connect(self):
        try:
            self.manager = DeviceManager()
        except DaemonNotFound:
            self.manager = None
        return self.manager is not None

    def check_daemon(self):
        return self.manager is not None or self._connect()

    def refresh(self):
        """Re-enumerate devices so hot-plugged hardware shows up."""
        return self._connect()

    def _require_daemon(self):
        if not self.check_daemon():
            raise RuntimeError(
                "openrazer daemon not running. "
                "Start it with: systemctl --user start openrazer-daemon"
            )

    def _get_device(self, serial):
        if not self.check_daemon():
            return None
        for device in self.manager.devices:
            if device.serial == serial:
                return device
        # Device may have been plugged in after we enumerated.
        self.refresh()
        if self.manager is None:
            return None
        for device in self.manager.devices:
            if device.serial == serial:
                return device
        return None

    # ---- reads ------------------------------------------------------------------

    def get_devices(self):
        self.refresh()
        self._require_daemon()
        return [self._describe(device) for device in self.manager.devices]

    def connections(self):
        """(name, "vvvv:pppp") of each connected device: a quick get_devices."""
        self.refresh()
        self._require_daemon()
        return [
            (device.name, f"{device._vid:04x}:{device._pid:04x}") for device in self.manager.devices
        ]

    def _zone_effects(self, device):
        """Effects per lighting zone: the main LED matrix and extra zones such as a mouse's logo
        or scroll wheel, which often support fewer effects."""
        fx = getattr(device, "fx", None)
        zone_effects = {}
        if fx is not None:
            effects = [name for name, method in EFFECT_METHODS.items() if fx.has(method)]
            if effects:
                zone_effects["matrix"] = effects
            misc = getattr(fx, "misc", None)
            for zone, attr in MISC_ZONES.items():
                target = getattr(misc, attr, None) if misc is not None else None
                if target is not None:
                    zone_effects[zone] = [
                        name
                        for name, method in EFFECT_METHODS.items()
                        if self._safe(lambda: target.has(method))
                    ]
        return zone_effects

    def _describe(self, device):
        zone_effects = self._zone_effects(device)
        effects = zone_effects.get("matrix", [])
        zones = list(zone_effects)

        has_dpi = device.has("dpi")
        has_poll = device.has("poll_rate")

        return {
            "id": device.serial,
            "name": device.name,
            "type": device.type,
            "vid_pid": f"{device._vid:04x}:{device._pid:04x}",
            "firmware": self._safe(lambda: device.firmware_version),
            "capabilities": {
                "has_lighting": any(zone_effects.values()),
                "has_dpi": has_dpi,
                "has_dpi_stages": device.has("dpi_stages"),
                "has_poll_rate": has_poll,
                "has_matrix": device.has("lighting_led_matrix"),
                # [rows, columns] of LEDs that take per-key colours, or None.
                "matrix": self._matrix_size(device),
                "has_brightness": device.has("brightness"),
                # The scroll wheel spins freely when scrolled fast (a binding can toggle it).
                "has_smart_reel": device.has("scroll_smart_reel"),
                "has_battery": device.has("battery"),
                # A wireless device's sleep timer and low-battery level, kept by the device.
                "has_idle_time": device.has("set_idle_time"),
                "has_low_battery_threshold": device.has("set_low_battery_threshold"),
                "max_dpi": self._safe(lambda: device.max_dpi) if has_dpi else None,
                "poll_rates": self._poll_rates(device) if has_poll else [],
                "effects": effects,
                "zones": zones,
                "zone_effects": zone_effects,
            },
        }

    def _matrix_size(self, device):
        advanced = getattr(getattr(device, "fx", None), "advanced", None)
        if advanced is None or not device.has("lighting_led_matrix"):
            return None
        size = self._safe(lambda: [int(advanced.rows), int(advanced.cols)])
        return size if size and all(n > 0 for n in size) else None

    def _poll_rates(self, device):
        rates = self._safe(lambda: list(device.supported_poll_rates))
        return sorted(rates) if rates else DEFAULT_POLL_RATES

    def get_device_state(self, serial):
        device = self._get_device(serial)
        if not device:
            return None

        state = {
            "serial": device.serial,
            "name": device.name,
            "type": device.type,
            "firmware": self._safe(lambda: device.firmware_version),
            "battery": None,
            "charging": None,
        }

        if device.has("battery"):
            state["battery"] = self._safe(lambda: int(device.battery_level))
            state["charging"] = self._safe(lambda: bool(device.is_charging))
        if device.has("dpi"):
            state["dpi"] = self._safe(lambda: list(device.dpi))
        if device.has("dpi_stages"):
            stages = self._safe(lambda: device.dpi_stages)
            if stages:
                active, values = stages
                state["dpi_stages"] = {"active": active, "stages": [list(v) for v in values]}
        if device.has("poll_rate"):
            state["poll_rate"] = self._safe(lambda: int(device.poll_rate))
        if device.has("scroll_smart_reel"):
            state["smart_reel"] = self._safe(lambda: bool(device.scroll_smart_reel))
        if device.has("brightness"):
            state["brightness"] = self._safe(lambda: round(float(device.brightness)))
        if device.has("get_idle_time"):
            state["idle_time"] = self._safe(lambda: int(device.get_idle_time()))
        if device.has("get_low_battery_threshold"):
            state["low_battery_threshold"] = self._safe(
                lambda: int(device.get_low_battery_threshold())
            )
        if device.has("lighting_profile_led_red"):
            # The single-colour lights that show a keypad's profile (the Tartarus's three).
            state["profile_leds"] = {
                colour: self._safe(lambda c=colour: bool(getattr(device, f"profile_led_{c}")))
                for colour in ("red", "green", "blue")
            }

        return state

    def get_lighting(self, serial):
        """Each zone's current effect, as the daemon last set it:
        {zone: {"effect", "colour_hex", "speed", "direction"}}, or {zone: {"unsupported": name}}
        for an effect the app can't set. None if the device isn't connected."""
        device = self._get_device(serial)
        if not device:
            return None
        lighting = {}
        for zone in self._zone_effects(device):
            target = self._zone_target(device, zone)
            name = self._safe(lambda: str(target.effect))
            if not name:
                continue
            effect = DAEMON_EFFECTS.get(name)
            if effect is None:
                lighting[zone] = {"unsupported": name}
                continue
            colours = self._safe(lambda: bytes(target.colors)) or b""
            speed = self._safe(lambda: int(target.speed)) or 2
            wave_dir = self._safe(lambda: int(target.wave_dir))
            lighting[zone] = {
                "effect": effect,
                "colour_hex": (
                    "#%02x%02x%02x" % tuple(colours[:3]) if len(colours) >= 3 else "#ffffff"
                ),
                "speed": max(1, min(speed, 3)),
                "direction": "left" if wave_dir == razer_constants.WAVE_LEFT else "right",
            }
        frame = self._showing_frame(device)
        if frame is not None:
            lighting["matrix"] = {"effect": "custom", "frame": frame}
        return lighting

    # ---- per-key colours (see frames.py) -------------------------------------------

    def _look(self, device):
        """What the daemon reports for the main LEDs, as plain JSON values."""
        fx = device.fx
        return [
            self._safe(lambda: str(fx.effect)),
            list(self._safe(lambda: bytes(fx.colors)) or b""),
            self._safe(lambda: int(fx.speed)),
            self._safe(lambda: int(fx.wave_dir)),
        ]

    def _marker(self, device):
        """What changes when the device is plugged in again (its HID device names) or the
        daemon restarts (its D-Bus name). Both often come back the same after the computer
        restarts, and the D-Bus name after logging in again, so the session bus's own ID, a new
        one each time it starts, goes with the name."""
        try:
            bus = dbus.SessionBus()
            name = "org.freedesktop.DBus"
            bus_id = bus.call_blocking(name, "/org/freedesktop/DBus", name, "GetId", "", ())
            owner = f"{bus_id}{bus.get_name_owner('org.razer')}"
        except Exception:
            owner = None
        hid = sorted(
            path.rsplit("/", 1)[-1]
            for path in glob.glob(f"/sys/bus/hid/devices/*:{device._vid:04X}:{device._pid:04X}.*")
        )
        return {"daemon": owner, "hid": hid}

    def _showing_frame(self, device):
        if device.serial not in self.frames.serials():
            return None
        look = self._look(device)
        if look[0] is None:
            return None  # the daemon can't be read now: judge the frame another time
        if self.frames.check(device.serial, look, self._marker(device)) != "showing":
            return None
        return self.frames.get(device.serial)["frame"]

    def _known_device(self, serial):
        """The device from the last listing, without listing them again."""
        devices = self.manager.devices if self.manager is not None else []
        return next((d for d in devices if d.serial == serial), None)

    def _draw(self, device, frame):
        advanced = device.fx.advanced
        for row, colours in enumerate(frame):
            for col, colour in enumerate(colours):
                advanced.matrix[row, col] = to_rgb(colour)
        advanced.draw()

    def set_frame(self, serial, frame):
        """Give each LED of the device's matrix its own colour (see frames.py)."""
        device = self._get_device(serial)
        if not device:
            raise LookupError("Device not found")
        size = self._matrix_size(device)
        if not size:
            raise ValueError(f"{device.name} has no per-key lighting")
        frame = check_frame(frame, *size)
        self._draw(device, frame)
        self.frames.remember(serial, frame, self._look(device), self._marker(device))
        return True

    def restore_frames(self):
        """Draw again each remembered frame the daemon replaced with the old effect when its
        device was plugged in again or the daemon restarted. Returns the serials drawn."""
        drawn = []
        for serial in self.frames.serials():
            entry = self.frames.get(serial)
            device = self._known_device(serial) if entry else None
            if device is None:
                continue
            marker = self._marker(device)
            if marker["daemon"] and entry["marker"].get("daemon") != marker["daemon"]:
                # A restarted daemon: the old connection's proxies no longer reach it.
                self.refresh()
                device = self._known_device(serial)
                if device is None:
                    continue
            if not marker["hid"]:
                continue  # unplugged: drawn again once it's back
            look = self._look(device)
            if look[0] is None:
                continue  # the daemon can't be read now
            if self.frames.check(serial, look, marker) != "lost":
                continue
            try:
                self._draw(device, entry["frame"])
            except Exception as e:
                logger.warning("Couldn't draw %s's per-key colours again: %s", device.name, e)
                continue
            self.frames.moved_on(serial, marker)
            drawn.append(serial)
        return drawn

    # ---- writes -----------------------------------------------------------------

    def set_lighting(self, serial, zone, effect, colour_hex, speed, direction):
        """Apply a lighting effect. Raises ValueError with a user-facing message on failure."""
        device = self._get_device(serial)
        if not device:
            raise LookupError("Device not found")

        effect = EFFECT_ALIASES.get(effect.lower(), effect.lower())
        if effect not in EFFECT_METHODS:
            raise ValueError(f"Unknown effect '{effect}'")

        target = self._zone_target(device, zone)
        if not target.has(EFFECT_METHODS[effect]):
            where = (
                device.name if zone in (None, "", "matrix", "all") else f"{device.name} ({zone})"
            )
            raise ValueError(f"{where} does not support the '{effect}' effect")

        r, g, b = self._hex_to_rgb(colour_hex)
        speed = max(1, min(int(speed), 3))

        if effect == "static":
            ok = target.static(r, g, b)
        elif effect == "spectrum":
            ok = target.spectrum()
        elif effect == "wave":
            ok = target.wave(
                razer_constants.WAVE_LEFT
                if direction in ("left", "up")
                else razer_constants.WAVE_RIGHT
            )
        elif effect == "breath":
            ok = target.breath_single(r, g, b)
        elif effect == "breath_random":
            ok = target.breath_random()
        elif effect == "reactive":
            # 1 = 500ms ... 3 = 1500ms afterglow
            ok = target.reactive(r, g, b, speed)
        elif effect == "starlight":
            ok = target.starlight_single(r, g, b, speed)
        elif effect == "starlight_random":
            ok = target.starlight_random(speed)
        elif effect == "ripple":
            ok = target.ripple(r, g, b, 0.05)
        else:  # none
            ok = target.none()

        if ok is not False and zone in (None, "", "matrix", "all"):
            self.frames.forget(serial)  # the effect replaces the per-key colours
        # Some fx methods return None on success.
        return ok is not False

    def set_brightness(self, serial, brightness):
        device = self._get_device(serial)
        if not device:
            raise LookupError("Device not found")
        if not device.has("brightness"):
            raise ValueError(f"{device.name} does not support brightness control")
        device.brightness = float(max(0, min(int(brightness), 100)))
        return True

    def set_smart_reel(self, serial, enabled):
        device = self._get_device(serial)
        if not device:
            raise LookupError("Device not found")
        if not device.has("scroll_smart_reel"):
            raise ValueError(f"{device.name} has no Smart Reel")
        device.scroll_smart_reel = bool(enabled)
        return True

    def set_power(self, serial, idle_time=None, low_battery_threshold=None):
        """Set a wireless device's sleep timer (seconds without use) and the battery percent at
        which it blinks to warn it's low. The device keeps both. Both are checked before either
        is sent."""
        device = self._get_device(serial)
        if not device:
            raise LookupError("Device not found")
        if idle_time is None and low_battery_threshold is None:
            raise ValueError("Nothing to change: give a sleep timer or a low-battery level")
        if idle_time is not None:
            if not device.has("set_idle_time"):
                raise ValueError(f"{device.name} has no sleep timer")
            idle_time = check_idle_time(idle_time)
        if low_battery_threshold is not None:
            if not device.has("set_low_battery_threshold"):
                raise ValueError(f"{device.name} has no low-battery level")
            low_battery_threshold = check_low_battery(low_battery_threshold)
        if idle_time is not None:
            device.set_idle_time(idle_time)
        if low_battery_threshold is not None:
            device.set_low_battery_threshold(low_battery_threshold)
        return True

    def set_performance(self, serial, dpi_x, dpi_y, poll_rate, dpi_stage=None, dpi_stages=None):
        """Set any of: the DPI, the polling rate, the active DPI stage, and the stages
        themselves ([[x, y], ...]; dpi_stage then picks the active one, else it stays)."""
        device = self._get_device(serial)
        if not device:
            raise LookupError("Device not found")

        if dpi_x is not None or dpi_y is not None:
            if not device.has("dpi"):
                raise ValueError(f"{device.name} does not support DPI changes")
            max_dpi = self._safe(lambda: device.max_dpi) or 30000
            dpi_x = int(dpi_x if dpi_x is not None else dpi_y)
            dpi_y = int(dpi_y if dpi_y is not None else dpi_x)
            dpi_x = max(100, min(dpi_x, max_dpi))
            dpi_y = max(100, min(dpi_y, max_dpi))
            device.dpi = (dpi_x, dpi_y)

        if dpi_stage is not None or dpi_stages is not None:
            if not device.has("dpi_stages"):
                raise ValueError(f"{device.name} does not support DPI stages")
            active, stages = device.dpi_stages
            if dpi_stages is not None:
                stages = check_stages(dpi_stages, self._safe(lambda: device.max_dpi) or 30000)
            if dpi_stage is None:
                dpi_stage = min(active, len(stages))
            if not 1 <= dpi_stage <= len(stages):
                raise ValueError(f"DPI stage must be between 1 and {len(stages)}")
            device.dpi_stages = (int(dpi_stage), stages)
            device.dpi = tuple(stages[dpi_stage - 1])

        if poll_rate is not None:
            if not device.has("poll_rate"):
                raise ValueError(f"{device.name} does not support polling rate changes")
            allowed = self._poll_rates(device)
            if int(poll_rate) not in allowed:
                raise ValueError(f"Polling rate must be one of {allowed}")
            device.poll_rate = int(poll_rate)

        return True

    # ---- helpers ----------------------------------------------------------------

    def _zone_target(self, device, zone):
        if zone in (None, "", "matrix", "all"):
            return device.fx
        attr = MISC_ZONES.get(zone)
        misc = getattr(device.fx, "misc", None)
        target = getattr(misc, attr, None) if attr and misc is not None else None
        if target is None:
            raise ValueError(f"{device.name} has no '{zone}' lighting zone")
        return target

    @staticmethod
    def _safe(getter):
        try:
            return getter()
        except Exception as exc:  # D-Bus errors, NotImplementedError, etc.
            logger.debug("OpenRazer read failed: %s", exc)
            return None

    @staticmethod
    def _hex_to_rgb(hex_str):
        hex_str = (hex_str or "#000000").lstrip("#")
        if len(hex_str) == 3:
            hex_str = "".join(c * 2 for c in hex_str)
        if len(hex_str) != 6:
            raise ValueError(f"Invalid colour '{hex_str}'")
        return tuple(int(hex_str[i : i + 2], 16) for i in (0, 2, 4))
