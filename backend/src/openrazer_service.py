"""Thin wrapper around the OpenRazer D-Bus client used by the FastAPI app."""

import logging

from openrazer.client import DaemonNotFound, DeviceManager
from openrazer.client import constants as razer_constants

from .dpi import check_stages

logger = logging.getLogger(__name__)

# Polling rates to offer when the daemon can't tell us what a device supports.
DEFAULT_POLL_RATES = [125, 500, 1000]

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
# (dual-colour breathing, custom frames...) can't be set by the app, so profiles can't save them.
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


class OpenRazerService:
    def __init__(self):
        self.manager = None
        self._connect()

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
                "has_brightness": device.has("brightness"),
                "has_battery": device.has("battery"),
                "max_dpi": self._safe(lambda: device.max_dpi) if has_dpi else None,
                "poll_rates": self._poll_rates(device) if has_poll else [],
                "effects": effects,
                "zones": zones,
                "zone_effects": zone_effects,
            },
        }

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
        if device.has("brightness"):
            state["brightness"] = self._safe(lambda: round(float(device.brightness)))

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
        return lighting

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
