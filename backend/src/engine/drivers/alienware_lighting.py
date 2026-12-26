"""Lighting of Alienware desktops, through the case's lighting controller: Alienware's "AW-ELC",
USB 187c:0550, a raw HID device (vendor page 0xFF00, 33-byte reports, no report IDs). Alienware
Command Center drives it on Windows; its protocol was worked out by OpenRGB (AlienwareController),
the alienrgb crate and alien-lights, and checked on an Aurora R10 (platform 0x0809, firmware 1.1.7):

- Every command is 33 bytes starting with 03, written to the device (with a 00 report-ID byte in
  front, as hidraw wants), and answered with an input report read back with HIDIOCGINPUT; reading
  the node itself gets nothing. The answer repeats the command's first two bytes.
- 03 20 SS asks: SS 00 the firmware (bytes 3-5), 02 the platform (bytes 3-4) and zone count (5).
- A look is an animation the controller plays itself: 03 21 00 01 FF FF 00 00 starts one in the
  volatile slot 0xFFFF; for each zone, 03 23 01 00 01 ZZ selects it (looping) and 03 24 adds up
  to three actions [mode, duration (ms, 2 bytes), tempo (2 bytes), R, G, B], mode 00 a colour and
  02 a fade (morph) to the colour; 03 21 00 03 FF FF 00 00 plays it.
- 03 21 00 05 00 61 00 00 plays the look stored in the controller (slot 0x0061), the one it shows
  at power-on and Command Center saved: the app's "Built-in".

Only those commands are ever built. The ones that write the controller's flash (saving a look as
the default or power-on one, erasing it) are not: a volatile look shows until the controller is
reset (the PC is switched off, or after sleep), so the app sends it again when it starts and
after the PC wakes. Brightness is applied to the colours sent, not with the controller's own
dimming command, whose scale the sources disagree on.

The controller is said to crash when spammed, so reports go 70 ms apart, each answer is checked,
and a look is sent only when it changes.
"""

import fcntl
import json
import logging
import os
import threading
import time
from pathlib import Path

from ...frames import check_frame, to_rgb
from ..driver import IDLE, OK, PROBLEM, Driver
from .keyboard_lighting import ScreenSaver

logger = logging.getLogger(__name__)

DEFAULT_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "razerctrl"
    / "alienware_lighting.json"
)

VENDOR, PRODUCT = 0x187C, 0x0550
REPORT_SIZE = 33
# _IOC(READ | WRITE, 'H', 0x0A, len): read an input report through the control endpoint.
HIDIOCGINPUT = (3 << 30) | ((REPORT_SIZE + 1) << 16) | (ord("H") << 8) | 0x0A
GAP_SECONDS = 0.07  # between reports: the controller doesn't like being rushed

ASK_FIRMWARE = bytes([0x03, 0x20, 0x00])
ASK_CONFIG = bytes([0x03, 0x20, 0x02])
NEW_LOOK = bytes([0x03, 0x21, 0x00, 0x01, 0xFF, 0xFF, 0x00, 0x00])
PLAY_LOOK = bytes([0x03, 0x21, 0x00, 0x03, 0xFF, 0xFF, 0x00, 0x00])
PLAY_STORED = bytes([0x03, 0x21, 0x00, 0x05, 0x00, 0x61, 0x00, 0x00])
SELECT, ACTIONS = 0x23, 0x24
COLOUR, MORPH = 0x00, 0x02
MAX_ACTIONS = 3  # per 03 24 report


def allowed(report):
    """Whether a report is one this driver may send: the questions, a volatile look, and playing
    the stored look. Never anything that writes the controller's flash."""
    if len(report) < 3 or report[0] != 0x03:
        return False
    if report[1] == 0x20:
        return report[2] in (0x00, 0x02)
    if report[1] == 0x21:
        return report[:8] in (NEW_LOOK, PLAY_LOOK, PLAY_STORED)
    return report[1] in (SELECT, ACTIONS)


# Platforms whose zones are known, as the controller numbers them. Others are left alone: an
# Alienware laptop's controller has the same ID but dozens of keyboard and lid zones.
PLATFORMS = {
    0x0809: {
        "key": "aurora-r10",
        "catalog": "alienware-aurora-r10",
        "name": "Alienware Aurora R10",
        # Found on an Aurora R10 by lighting each zone alone. Zone 2 lights nothing on it.
        "zones": {"head": 0x00, "ring": 0x01, "lettering": 0x03},
    },
}

EFFECTS = ["static", "breath", "spectrum", "none", "onboard"]
ZONE_EFFECTS = ["static", "breath", "spectrum", "none"]
SCAN_SECONDS = 5.0
CHECK_SECONDS = 2.0
WAKE_JUMP = 10.0  # the clock moved this much more than the monotonic one: the PC was asleep
# Each step of an effect, in ms, at each speed (1 slow to 3 fast). Command Center uses 1000-2500
# ms; alien-lights' 800 ms works too.
BREATH_MS = {1: 2500, 2: 1600, 3: 900}
SPECTRUM_MS = {1: 2500, 2: 1500, 3: 800}
MORPH_TEMPO = 64
SPECTRUM = ["#ff0000", "#ff7a00", "#ffff00", "#00d95f", "#00bfff", "#245bff", "#8a2be2"]

DEFAULT_LOOK = {"effect": "static", "colour_hex": "#00ff41", "speed": 2}
DEFAULTS = {
    "mode": "onboard",  # "onboard" (the stored look) or "app" (the zones' looks below)
    "zones": {},
    "brightness": 100,
    "off_with_screensaver": False,
}

NOTES = {
    "no-access": "The Ctrl app can't reach the case lighting yet: the System page has the command"
    " that lets it.",
    "unknown-model": "This Alienware's lighting controller is a model whose lights the Ctrl app"
    " doesn't know, so it leaves them alone.",
    "error": "The lighting controller stopped answering. The Ctrl app tries it again in a moment.",
}


def controller_node(root=Path("/sys/class/hidraw")):
    """The /dev/hidraw* node of the case's lighting controller, or None."""
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return None
    for entry in entries:
        parts = (entry / "device").resolve().name.split(":")  # "0003:187C:0550.000C"
        if len(parts) == 3 and (parts[1].upper(), parts[2].split(".")[0].upper()) == (
            f"{VENDOR:04X}",
            f"{PRODUCT:04X}",
        ):
            return Path("/dev") / entry.name
    return None


def product_name(path=Path("/sys/class/dmi/id/product_name")):
    """The computer's model as its firmware names it ("Alienware Aurora Ryzen Edition")."""
    try:
        return path.read_text().strip() or None
    except OSError:
        return None


class HidrawLink:
    """The controller's open hidraw node. Raises PermissionError when it's root-only."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR)

    def ask(self, report):
        """Send one report and return the controller's answer (33 bytes)."""
        if not allowed(report):
            raise ValueError(f"Refusing to send {bytes(report).hex(' ')}")
        os.write(self.fd, b"\x00" + bytes(report).ljust(REPORT_SIZE, b"\x00"))
        time.sleep(GAP_SECONDS)
        answer = bytearray(REPORT_SIZE + 1)
        n = fcntl.ioctl(self.fd, HIDIOCGINPUT, answer, True)
        return bytes(answer[1:n])  # without the report-ID byte

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class ControllerError(OSError):
    """The controller gave an answer that doesn't match the command."""


def _scale(rgb, brightness):
    level = max(0, min(int(brightness), 100)) / 100
    return tuple(round(v * level) for v in rgb)


def _action(mode, ms, tempo, rgb):
    return bytes([mode, ms >> 8, ms & 0xFF, tempo >> 8, tempo & 0xFF, *rgb])


def zone_actions(look, brightness):
    """The actions that play one zone's look, brightness applied."""
    effect = look.get("effect")
    speed = max(1, min(int(look.get("speed", 2)), 3))
    colour = _scale(to_rgb(look.get("colour_hex", DEFAULT_LOOK["colour_hex"])), brightness)
    if effect == "breath":
        ms = BREATH_MS[speed]
        return [
            _action(MORPH, ms, MORPH_TEMPO, colour),
            _action(MORPH, ms, MORPH_TEMPO, (0, 0, 0)),
        ]
    if effect == "spectrum":
        ms = SPECTRUM_MS[speed]
        return [_action(MORPH, ms, MORPH_TEMPO, _scale(to_rgb(c), brightness)) for c in SPECTRUM]
    if effect == "none":
        colour = (0, 0, 0)
    return [_action(COLOUR, 1, 2, colour)]  # static: alien-lights' timing


def look_reports(zone_ids, looks, brightness):
    """The reports that make the controller play `looks` ({zone: look}), zone ids by name."""
    reports = [NEW_LOOK]
    for name, zone in zone_ids.items():
        reports.append(bytes([0x03, SELECT, 0x01, 0x00, 0x01, zone]))
        actions = zone_actions(looks[name], brightness)
        for i in range(0, len(actions), MAX_ACTIONS):
            reports.append(bytes([0x03, ACTIONS]) + b"".join(actions[i : i + MAX_ACTIONS]))
    reports.append(PLAY_LOOK)
    return reports


class AlienwareLighting(Driver):
    """The case lighting of an Alienware desktop: its looks, saved in alienware_lighting.json,
    and the thread that sends them. The device's id is "alienware:<catalog id>"."""

    id = "alienware"
    name = "Alienware case lights"

    def __init__(
        self,
        path=None,
        enabled=True,
        open_link=HidrawLink,
        find=controller_node,
        model_name=product_name,
        clock=time.time,
    ):
        self.path = Path(path) if path else DEFAULT_PATH
        self.enabled = enabled
        self._open_link = open_link
        self._find = find
        self._model_name = model_name
        self._clock = clock
        self.screensaver = ScreenSaver()
        self._lock = threading.Lock()  # the settings
        self._send_lock = threading.Lock()  # the link
        self._settings = self._load()
        self._link = None
        self._node = None
        self._status = "absent"
        self._platform = None
        self._firmware = None
        self._next_scan = 0.0
        self._shown = None  # what the controller was last made to show
        self._last_clocks = None
        self._screensaver_on = False
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    # ---- saved looks ---------------------------------------------------------------------

    def _load(self):
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as e:
            logger.warning("Couldn't read %s (%s): starting with defaults", self.path, e)
            data = {}
        settings = dict(DEFAULTS, zones={})
        if isinstance(data, dict):
            settings.update({k: data[k] for k in DEFAULTS if k in data})
        if settings["mode"] not in ("onboard", "app"):
            settings["mode"] = "onboard"
        zones = settings["zones"] if isinstance(settings["zones"], dict) else {}
        settings["zones"] = {}
        for name, look in zones.items():
            if isinstance(look, dict) and look.get("effect") in ZONE_EFFECTS:
                try:
                    colour = check_frame([[look.get("colour_hex")]], 1, 1)[0][0]
                except ValueError:
                    colour = DEFAULT_LOOK["colour_hex"]
                speed = look.get("speed") if isinstance(look.get("speed"), int) else 2
                settings["zones"][name] = {
                    "effect": look["effect"],
                    "colour_hex": colour,
                    "speed": max(1, min(speed, 3)),
                }
        if not isinstance(settings["brightness"], int):
            settings["brightness"] = 100
        settings["off_with_screensaver"] = bool(settings["off_with_screensaver"])
        return settings

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._settings, indent=1))
            tmp.replace(self.path)
        except OSError as e:
            logger.warning("Couldn't save %s: %s", self.path, e)

    def _change(self, **changes):
        with self._lock:
            self._settings.update(changes)
            self._save()
        self._wake.set()
        return True

    # ---- the device ------------------------------------------------------------------------

    @property
    def platform(self):
        return PLATFORMS.get(self._platform)

    def device_id(self):
        platform = self.platform
        return f"alienware:{platform['key'] if platform else 'lighting'}"

    @staticmethod
    def handles(device_id):
        return isinstance(device_id, str) and device_id.startswith("alienware:")

    def _check_id(self, device_id):
        if not self.handles(device_id) or self._status == "absent" or device_id != self.device_id():
            raise LookupError("Device not found")

    def _zone_ids(self):
        return self.platform["zones"]

    def _require_ready(self, device_id):
        self._check_id(device_id)
        if self._status != "ok":
            raise ValueError(NOTES.get(self._status, "The case lighting can't be set right now."))

    def capabilities(self):
        if self._status != "ok":
            return {"has_lighting": False, "lighting_note": NOTES.get(self._status)}
        zones = list(self._zone_ids())
        return {
            "has_lighting": True,
            "has_brightness": True,
            "has_screensaver_off": True,
            "effects": list(EFFECTS),
            # "matrix" is every zone at once ("All").
            "zones": ["matrix", *zones],
            "zone_effects": {"matrix": list(EFFECTS), **{z: list(ZONE_EFFECTS) for z in zones}},
        }

    def status(self):
        if not self.enabled or self._status == "absent":
            return IDLE, "This computer has no Alienware lighting controller."
        if self._status == "ok":
            return OK, "Sends its looks to the case's lighting controller."
        return PROBLEM, NOTES[self._status]

    def get_devices(self):
        """The case lighting as a device entry, while its controller is there."""
        if not self.enabled or self._status == "absent":
            return []
        platform = self.platform
        name = self._model_name() or (platform["name"] if platform else "Alienware lighting")
        return [
            {
                "id": self.device_id(),
                "name": name,
                "type": "pc",
                "vid_pid": f"{VENDOR:04x}:{PRODUCT:04x}",
                "firmware": self._firmware,
                "connection": "Internal USB",
                "catalog_id": platform["catalog"] if platform else None,
                "remap_id": None,
                "capabilities": {
                    "has_lighting": False,
                    "has_dpi": False,
                    "has_dpi_stages": False,
                    "has_poll_rate": False,
                    "has_matrix": False,
                    "has_brightness": False,
                    "has_battery": False,
                    "has_remap": False,
                    "max_dpi": None,
                    "poll_rates": [],
                    "effects": [],
                    "zones": [],
                    **self.capabilities(),
                },
            }
        ]

    def get_device_state(self, device_id):
        try:
            self._check_id(device_id)
        except LookupError:
            return None
        entry = self.get_devices()[0]
        state = {
            "serial": entry["id"],
            "name": entry["name"],
            "type": entry["type"],
            "firmware": entry["firmware"],
            "battery": None,
            "charging": None,
            "connection": entry["connection"],
        }
        if self._status == "ok":
            with self._lock:
                state["brightness"] = self._settings["brightness"]
                state["lights_off_with_screensaver"] = self._settings["off_with_screensaver"]
        return state

    # ---- the lighting API (see ../driver.py) -------------------------------------------------

    def _looks(self):
        """Every zone's look in "app" mode, filling in the default for zones never set."""
        zones = self._settings["zones"]
        return {name: dict(zones.get(name) or DEFAULT_LOOK) for name in self._zone_ids()}

    def get_lighting(self, device_id):
        self._check_id(device_id)
        if self._status != "ok":
            return {}
        with self._lock:
            onboard = self._settings["mode"] == "onboard"
            looks = self._looks()
        lighting = {}
        if onboard:
            lighting["matrix"] = dict(DEFAULT_LOOK, effect="onboard")
        else:
            # "All" shows a look only while every zone has it.
            if len({json.dumps(look, sort_keys=True) for look in looks.values()}) == 1:
                lighting["matrix"] = dict(next(iter(looks.values())))
            lighting.update(looks)
        return {zone: dict(look, direction="right") for zone, look in lighting.items()}

    def set_lighting(self, device_id, zone, effect, colour_hex, speed, direction=None):
        self._require_ready(device_id)
        zones = self._zone_ids()
        if zone in (None, "", "matrix", "all"):
            targets = list(zones)
        elif zone in zones:
            targets = [zone]
        else:
            raise ValueError(f"The case lighting has no '{zone}' zone")
        effect = {"breathing": "breath", "off": "none", "rainbow": "spectrum"}.get(
            (effect or "").lower(), (effect or "").lower()
        )
        if effect == "onboard":
            if len(targets) != len(zones):
                raise ValueError("Built-in sets every zone at once: pick All")
            return self._change(mode="onboard")
        if effect not in ZONE_EFFECTS:
            raise ValueError(f"The case lighting does not support the '{effect}' effect")
        colour = check_frame([[colour_hex]], 1, 1)[0][0]
        look = {"effect": effect, "colour_hex": colour, "speed": max(1, min(int(speed), 3))}
        with self._lock:
            looks = self._looks()
        looks.update({name: dict(look) for name in targets})
        return self._change(mode="app", zones=looks)

    def set_frame(self, device_id, frame):
        self._require_ready(device_id)
        raise ValueError("The case lighting has no per-key colours")

    def set_brightness(self, device_id, brightness):
        self._require_ready(device_id)
        return self._change(brightness=max(0, min(int(brightness), 100)))

    def set_screensaver_off(self, device_id, enabled):
        self._require_ready(device_id)
        return self._change(off_with_screensaver=bool(enabled))

    # ---- sending the looks ---------------------------------------------------------------------

    def start(self):
        if not self.enabled or self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="alienware-lighting", daemon=True)
        self._thread.start()

    def shutdown(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._drop_link()

    def _run(self):
        while not self._stop.is_set():
            try:
                delay = self.tick(time.monotonic())
            except Exception:
                logger.exception("Alienware lighting failed")
                delay = SCAN_SECONDS
            self._wake.wait(delay)
            self._wake.clear()

    def _drop_link(self):
        if self._link:
            self._link.close()
        self._link = None

    def _ask(self, report):
        answer = self._link.ask(report)
        if len(answer) < 3 or answer[:2] != bytes(report[:2]):
            raise ControllerError(f"answered {answer[:8].hex(' ')} to {bytes(report[:8]).hex(' ')}")
        return answer

    def _connect(self):
        node = self._find()
        if node is None:
            self._status = "absent"
            return
        if self._status == "unknown-model" and node == self._node:
            return  # asked already
        try:
            self._link = self._open_link(node)
        except PermissionError:
            self._status = "no-access"
            self._node = node
            return
        except OSError as e:
            logger.debug("Couldn't open %s: %s", node, e)
            self._status = "absent"
            return
        try:
            firmware = self._ask(ASK_FIRMWARE)
            config = self._ask(ASK_CONFIG)
        except OSError as e:
            logger.info("The lighting controller at %s didn't answer: %s", node, e)
            self._drop_link()
            self._status = "error"
            return
        self._node = node
        self._firmware = "%d.%d.%d" % tuple(firmware[3:6])
        self._platform = (config[3] << 8) | config[4]
        if self._platform not in PLATFORMS:
            logger.info(
                "Lighting controller at %s is platform 0x%04x with %d zones, whose lights aren't"
                " known: leaving it alone",
                node,
                self._platform,
                config[5],
            )
            self._drop_link()
            self._status = "unknown-model"
            return
        logger.info(
            "Driving the case lighting of the %s at %s (firmware %s)",
            self.platform["name"],
            node,
            self._firmware,
        )
        self._status = "ok"
        self._shown = None

    def _woke(self, now):
        """Whether the PC slept since the last tick: the wall clock jumped ahead of `now`."""
        wall = self._clock()
        last, self._last_clocks = self._last_clocks, (wall, now)
        return last is not None and (wall - last[0]) - (now - last[1]) > WAKE_JUMP

    def wanted(self):
        """What the controller should show now: "onboard", or the looks with brightness."""
        with self._lock:
            settings = json.loads(json.dumps(self._settings))
        if settings["off_with_screensaver"] and self._screensaver_on:
            return ("dark",)
        if settings["mode"] == "onboard":
            return ("onboard",)
        with self._lock:
            looks = self._looks()
        return ("app", json.dumps(looks, sort_keys=True), settings["brightness"])

    def _show(self, wanted):
        if wanted[0] == "onboard":
            # At start-up the controller already shows its stored look: send nothing.
            if self._shown is not None:
                self._ask(PLAY_STORED)
            return
        zones = self._zone_ids()
        if wanted[0] == "dark":
            looks = {name: {"effect": "none"} for name in zones}
            brightness = 0
        else:
            looks, brightness = json.loads(wanted[1]), wanted[2]
        for report in look_reports(zones, looks, brightness):
            self._ask(report)

    def tick(self, now):
        """Connect to the controller and make it show the wanted look. Returns how long until the
        next tick."""
        if self._link is None:
            if now < self._next_scan:
                return self._next_scan - now
            self._next_scan = now + SCAN_SECONDS
            self._connect()
            if self._link is None:
                return SCAN_SECONDS
        if self._woke(now):
            logger.info("The PC woke from sleep: sending the case lighting again")
            self._shown = None if self._shown == ("onboard",) else ("woke",)
        with self._lock:
            watch = self._settings["off_with_screensaver"]
        if watch:
            self._screensaver_on = self.screensaver.active()
        wanted = self.wanted()
        if wanted != self._shown:
            try:
                with self._send_lock:
                    self._show(wanted)
            except OSError as e:
                logger.info("Lost the case lighting controller: %s", e)
                self._drop_link()
                self._status = "error"
                self._next_scan = now + SCAN_SECONDS
                return SCAN_SECONDS
            self._shown = wanted
        return CHECK_SECONDS
