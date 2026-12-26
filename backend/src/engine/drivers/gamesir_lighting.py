"""Lighting and settings of the GameSir T4 Kaleid controller (USB, 3537:1004 in its XInput
mode), set the way GameSir's own Windows app ("GameSir T4k" 0.3.3) sets them. The protocol was
read from that app's code and checked on a real T4 Kaleid (firmware 1.4.4):

- The controller has a second USB personality, "app mode" (3537:9129), with a vendor HID interface
  (usage page 0xFFF0; output report 0x0F, 63 bytes). From XInput mode the app gets there by
  rumbling the letters "T4KAPP": for each byte, both motors at that strength for 15 ms, then off
  for 5 ms. The controller disconnects and comes back in app mode about a second later. The rumble
  doesn't always take, so the app tries up to four times.
- In app mode it wants a heartbeat (0F 54 34 4B 00) about once a second, or goes back to XInput
  mode after about two seconds; 0F 00 00 3C 02 00 sends it back at once. Its answers are input
  report 0x10 with their kind in byte 4, among the pad's own input reports (0x01).
- Its settings are 925-byte profiles; profile 1 is the one in use. 0F 00 00 3C 04 01 HI LO N reads
  N (at most 55) bytes at offset HI LO (answer kind 05, the bytes from byte 9 on), and
  0F 00 00 3C 03 01 HI LO N <bytes> writes them (answer kind 06). A write is kept by the
  controller: there is no separate save step.
- The lighting is bytes 426-922: the slot that plays (one byte), then 4 slots of 124 bytes, each
  the number of keyframes, an "effect count" (GameSir's app always writes 5), the speed stored as
  20 - speed (speed 0-20), the brightness (0-100), then 8 keyframes of 5 colours (R G B). The
  lights fade from one keyframe to the next. Light 0 is the left side's lower half, 2 its upper
  half, 1 and 4 the same on the right, and 3 the logo in the middle.

- Settings outside the lighting, laid out as GameSir's app reads them: byte 33 is the report rate
  (bit 0: 500 Hz, bit 1: 1000 Hz, neither: 250 Hz), 34 and 35 the left and right motors' strength
  (0, 30, 40, 60, 80 or 100) and 57 the minutes without use before the lights go to sleep (0:
  never; GameSir's app offers 1, 5, 10 and 20). The bytes in between (the stick, trigger and
  sensor settings) are never written.

Only those commands are built: the heartbeat, reads of profile 1, writes inside its lighting and
of the settings above, and leaving app mode. GameSir's app also has commands that start a
firmware update, calibrate the sticks or set the device's ID; they are never sent.

Each change takes the controller out of XInput mode for about two seconds and writes its memory, so
it is touched only after the lighting or a setting is changed here (or reading the settings is
asked for), a moment after the last change, never when the app starts by itself, and only the
bytes that changed are written. Each trip reads the settings, so the app can show them. The
app's look goes into the slot that plays. What the lighting was before the app first changed it
is kept, and "Built-in" puts it back.
"""

import colorsys
import json
import logging
import os
import select
import threading
import time
from pathlib import Path

from ...frames import check_frame, to_rgb
from ..driver import IDLE, OK, PROBLEM, Driver

try:
    import evdev
    from evdev import ecodes, ff
except ImportError:  # pragma: no cover - evdev is a distro package
    evdev = ecodes = ff = None

logger = logging.getLogger(__name__)

DEFAULT_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "razerctrl"
    / "gamesir_lighting.json"
)

VENDOR = 0x3537
# The mode the app shows and remaps. In GameSir's app this ID is the T4 Kaleid's alone.
XINPUT_PRODUCT = 0x1004
APP_PRODUCT = 0x9129  # GameSir's app mode
DEVICE_ID = f"input:{VENDOR:04x}:{XINPUT_PRODUCT:04x}"
NAME = "GameSir T4 Kaleid"
VENDOR_PAGE = b"\x06\xf0\xff"  # Usage Page (0xFFF0) in the report descriptor
VIRTUAL_PHYS = "razerctrl/remap"  # the remapper's mirror of a pad (see input_devices)

MAGIC = b"T4KAPP"
RUMBLE_ON_SECONDS = 0.015
RUMBLE_OFF_SECONDS = 0.005
ENTER_ATTEMPTS = 4
ENTER_WAIT_SECONDS = 2.5
ACCESS_WAIT_SECONDS = 2.0
POLL_SECONDS = 0.02
ANSWER_SECONDS = 0.8
HEARTBEAT_SECONDS = 0.8

REPORT_SIZE = 64  # report ID 0x0F + 63 bytes
ANSWER_REPORT = 0x10
PROFILE = 1
PROFILE_LENGTH = 925
CHUNK = 55
LIGHT_START, LIGHT_LENGTH = 426, 497
LIGHT_END = LIGHT_START + LIGHT_LENGTH
SLOTS, SLOT_LENGTH = 4, 124
FRAMES, LIGHTS_PER_FRAME = 8, 5
EFFECT_COUNT = 5
MAX_SPEED = 20

HEARTBEAT = bytes([0x0F, 0x54, 0x34, 0x4B, 0x00])
EXIT_APP_MODE = bytes([0x0F, 0x00, 0x00, 0x3C, 0x02, 0x00])
COMMAND = bytes([0x0F, 0x00, 0x00, 0x3C])
WRITE, READ = 0x03, 0x04
READ_ANSWER, WRITE_ANSWER = 0x05, 0x06


# The settings outside the lighting (see above): read as one block, bytes 32-57.
SETTINGS_START, SETTINGS_LENGTH = 32, 26
REPORT_RATE_BYTE, MOTOR_BYTES, LIGHTS_OFF_BYTE = 33, (34, 35), 57
# The spans written: the report rate and motors together, and the lights' timer.
SETTINGS_SPANS = ((33, 36), (57, 58))
REPORT_RATES = {250: 0b00, 500: 0b01, 1000: 0b10}
MOTOR_LEVELS = (0, 30, 40, 60, 80, 100)  # what GameSir's app stores
# Rumble off isn't offered: the app reaches app mode by rumbling, and with the motors at 0 the
# controller might not hear it any more.
RUMBLE_LEVELS = MOTOR_LEVELS[1:]
LIGHTS_OFF_MINUTES = (0, 1, 5, 10, 20)
WRITABLE = ((LIGHT_START, LIGHT_END), *SETTINGS_SPANS)


def read_command(offset, length):
    return COMMAND + bytes([READ, PROFILE, offset >> 8, offset & 0xFF, length])


def write_command(offset, data):
    return COMMAND + bytes([WRITE, PROFILE, offset >> 8, offset & 0xFF, len(data)]) + bytes(data)


def allowed(command):
    """Whether a command is one this driver may send: the heartbeat, leaving app mode, reading
    profile 1, and writing inside its lighting or the settings in SETTINGS_SPANS. Nothing else
    the controller knows."""
    command = bytes(command)
    if command in (HEARTBEAT, EXIT_APP_MODE):
        return True
    if len(command) < 9 or command[:4] != COMMAND or command[5] != PROFILE:
        return False
    offset, length = (command[6] << 8) | command[7], command[8]
    if not 0 < length <= CHUNK:
        return False
    if command[4] == READ:
        return len(command) == 9 and offset + length <= PROFILE_LENGTH
    if command[4] == WRITE:
        return len(command) == 9 + length and any(
            offset >= start and offset + length <= end for start, end in WRITABLE
        )
    return False


def read_settings(block):
    """{"report_rate", "rumble": [left, right], "lights_off"} from the settings block."""
    bits = block[REPORT_RATE_BYTE - SETTINGS_START]
    rate = 1000 if bits & 0b10 else 500 if bits & 0b01 else 250
    # As GameSir's app reads a motor: the first level at or above what's stored.
    rumble = [
        next((level for level in MOTOR_LEVELS if block[b - SETTINGS_START] <= level), 100)
        for b in MOTOR_BYTES
    ]
    return {
        "report_rate": rate,
        "rumble": rumble,
        "lights_off": block[LIGHTS_OFF_BYTE - SETTINGS_START],
    }


def settings_target(block, wants):
    """The settings block with the wanted changes ({"report_rate", "rumble", "lights_off"},
    any of them) made, and nothing else."""
    out = bytearray(block)
    if wants.get("report_rate") is not None:
        i = REPORT_RATE_BYTE - SETTINGS_START
        out[i] = (out[i] & ~0b11) | REPORT_RATES[wants["report_rate"]]
    if wants.get("rumble") is not None:
        for b, level in zip(MOTOR_BYTES, wants["rumble"]):
            out[b - SETTINGS_START] = level
    if wants.get("lights_off") is not None:
        out[LIGHTS_OFF_BYTE - SETTINGS_START] = wants["lights_off"]
    return bytes(out)


def check_settings(report_rate=None, rumble=None, lights_off=None):
    """The changes asked for, checked: ValueError saying what's allowed."""
    wants = {}
    if report_rate is not None:
        if report_rate not in REPORT_RATES:
            raise ValueError(f"The report rate can be {', '.join(map(str, REPORT_RATES))} Hz")
        wants["report_rate"] = report_rate
    if rumble is not None:
        if (
            not isinstance(rumble, (list, tuple))
            or len(rumble) != 2
            or any(level not in RUMBLE_LEVELS for level in rumble)
        ):
            raise ValueError(
                f"Rumble is a strength for each side: {', '.join(map(str, RUMBLE_LEVELS))}%"
            )
        wants["rumble"] = [int(level) for level in rumble]
    if lights_off is not None:
        if lights_off not in LIGHTS_OFF_MINUTES:
            raise ValueError("The lights can go to sleep after 1, 5, 10 or 20 minutes, or never")
        wants["lights_off"] = lights_off
    return wants


# Each light: (zone, how far across the controller it is, 0 left to 1 right).
LIGHTS = {
    0: ("left", 0.0),
    2: ("left", 0.0),
    3: ("logo", 0.5),
    4: ("right", 1.0),
    1: ("right", 1.0),
}
ZONES = ["left", "right", "logo"]
EFFECTS = ["static", "breath", "spectrum", "wave", "none", "onboard"]
ZONE_EFFECTS = ["static", "breath", "spectrum", "wave", "none"]
# The controller's speed (0-20) at each of the app's speeds (1 slow to 3 fast).
SPEEDS = {1: 6, 2: 12, 3: 18}

SCAN_SECONDS = 5.0  # while a change waits for the controller to be plugged in
QUIET_SECONDS = 1.5  # after the last change, before it is sent
START_SECONDS = 5.0  # a change left unsent when the app stopped is sent this long after start
RETRY_SECONDS = 10.0
RETRIES = 2
DENIED_SECONDS = 60.0  # after the controller's app mode was root-only, before trying again
RULE_SECONDS = 10.0  # how long the answer to "is the udev rule there" is kept

RULE_DIRS = (
    Path("/etc/udev/rules.d"),
    Path("/run/udev/rules.d"),
    Path("/usr/lib/udev/rules.d"),
    Path("/lib/udev/rules.d"),
)

DEFAULT_LOOK = {"effect": "static", "colour_hex": "#00ff41"}
DEFAULTS = {
    "mode": "onboard",  # "onboard" (the controller's own lighting) or "app" (the looks below)
    "zones": {},
    "speed": 2,
    "direction": "right",
    "brightness": 100,
    # The lighting bytes as they were before the app first changed them (hex), or None.
    "original": None,
    # A change not sent to the controller yet (it was unplugged, or the app stopped).
    "pending": False,
    # Settings changes not sent yet ({"report_rate", "rumble", "lights_off"}, any of them), and
    # whether reading the settings was asked for.
    "controller": {},
    "read": False,
    # The settings as last read from the controller, with when: None until they are.
    "device": None,
}

NOTES = {
    "ok": "The controller keeps these lights itself, on any PC or console. While a change is saved"
    " to it, it disconnects for about two seconds.",
    "no-access": "The Ctrl app can't reach the controller's lighting yet: the System page has the"
    " command that lets it.",
    "error": "The last change didn't reach the controller. Change the lighting again to retry.",
}


class NotReached(OSError):
    """The controller couldn't be put in app mode."""


class ControllerError(OSError):
    """The controller gave an answer that doesn't fit."""


# ---- finding the controller ----------------------------------------------------------------------


def app_node(root=Path("/sys/class/hidraw")):
    """The /dev/hidraw* node of the controller's app-mode vendor interface, or None."""
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return None
    for entry in entries:
        parts = (entry / "device").resolve().name.split(":")  # "0003:3537:9129.0010"
        if len(parts) != 3 or (parts[1].upper(), parts[2].split(".")[0].upper()) != (
            f"{VENDOR:04X}",
            f"{APP_PRODUCT:04X}",
        ):
            continue
        try:
            if VENDOR_PAGE in (entry / "device" / "report_descriptor").read_bytes():
                return Path("/dev") / entry.name
        except OSError:
            continue
    return None


def pad_nodes():
    """Event nodes of the controller in XInput mode that can rumble: its own first, then the
    remapper's mirror of it, which passes rumble on to it."""
    if evdev is None:
        return []
    found = []
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
        except OSError:
            continue
        try:
            if (dev.info.vendor, dev.info.product) == (VENDOR, XINPUT_PRODUCT) and (
                ecodes.FF_RUMBLE in dev.capabilities().get(ecodes.EV_FF, [])
            ):
                found.append((dev.phys == VIRTUAL_PHYS, path))
        finally:
            dev.close()
    return [path for _, path in sorted(found)]


def rule_installed(dirs=RULE_DIRS):
    """Whether a udev rule names the controller's app mode (3537:9129), which is root-only
    without one."""
    for folder in dirs:
        try:
            files = sorted(folder.glob("*.rules"))
        except OSError:
            continue
        for path in files:
            try:
                text = path.read_text(errors="replace").lower()
            except OSError:
                continue
            if f"{VENDOR:04x}" in text and f"{APP_PRODUCT:04x}" in text:
                return True
    return False


def rumble_magic(path):
    """Rumble "T4KAPP" on an event node, as GameSir's app does to put the controller in app mode.
    The rumble ioctls are made directly (see remapper.py); writing to the node works while the
    remapper grabs it, since a grab keeps only events from other readers."""
    from ...remapper import _erase_effect, _upload_effect

    dev = evdev.InputDevice(path)
    effect = ff.Effect(
        ecodes.FF_RUMBLE,
        -1,
        0,
        ff.Trigger(0, 0),
        ff.Replay(0, 0),
        ff.EffectType(ff_rumble_effect=ff.Rumble(strong_magnitude=0, weak_magnitude=0)),
    )
    effect_id = None
    try:
        effect_id = _upload_effect(dev.fd, effect)
        dev.write(ecodes.EV_FF, effect_id, 1)  # plays until stopped; its strength changes below
        rumble = effect.u.ff_rumble_effect
        for byte in MAGIC:
            # xpad sends magnitude / 256 to the motors, so this reaches them as `byte`.
            rumble.strong_magnitude = rumble.weak_magnitude = byte * 257
            _upload_effect(dev.fd, effect)
            time.sleep(RUMBLE_ON_SECONDS)
            rumble.strong_magnitude = rumble.weak_magnitude = 0
            _upload_effect(dev.fd, effect)
            time.sleep(RUMBLE_OFF_SECONDS)
    finally:
        try:
            if effect_id is not None:
                dev.write(ecodes.EV_FF, effect_id, 0)
                _erase_effect(dev.fd, effect_id)
        except OSError:
            pass  # the controller already left for app mode
        dev.close()


class AppModeLink:
    """The controller's open app-mode node. Raises PermissionError when it's root-only."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def send(self, command):
        if not allowed(command):
            raise ValueError(f"Refusing to send {bytes(command).hex(' ')}")
        os.write(self.fd, bytes(command).ljust(REPORT_SIZE, b"\x00"))

    def receive(self, timeout):
        """The controller's next answer (report 0x10) within `timeout` seconds, or None. The
        pad's own input reports are skipped."""
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            ready, _, _ = select.select([self.fd], [], [], left)
            if not ready:
                return None
            data = os.read(self.fd, 1024)
            if data[:1] == bytes([ANSWER_REPORT]):
                return data

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


# ---- the lighting bytes --------------------------------------------------------------------------


def _hue(h):
    return tuple(round(v * 255) for v in colorsys.hsv_to_rgb(h % 1.0, 1.0, 1.0))


def frame_count(looks):
    """Keyframes the zones' looks need: 8 for a colour cycle, 2 to breathe, 1 when still."""
    effects = {look["effect"] for look in looks.values()}
    if effects & {"spectrum", "wave"}:
        return FRAMES
    return 2 if "breath" in effects else 1


def light_colour(look, frame, x, direction):
    """(R, G, B) of a light `x` across the controller in keyframe `frame` of a zone's look."""
    effect = look["effect"]
    if effect == "none":
        return (0, 0, 0)
    if effect == "spectrum":
        return _hue(frame / FRAMES)
    if effect == "wave":
        # Half a cycle across the controller; the colours move towards `direction`.
        shift = x * FRAMES / 2
        return _hue((frame - shift if direction == "right" else frame + shift) / FRAMES)
    colour = to_rgb(look.get("colour_hex", DEFAULT_LOOK["colour_hex"]))
    if effect == "breath" and frame % 2:
        return (0, 0, 0)
    return colour


def slot_bytes(looks, speed, brightness, direction):
    """One slot's 124 bytes playing the zones' looks ({zone: look})."""
    count = frame_count(looks)
    data = bytearray(SLOT_LENGTH)
    data[0], data[1] = count, EFFECT_COUNT
    data[2] = MAX_SPEED - SPEEDS[max(1, min(int(speed), 3))]
    data[3] = max(0, min(int(brightness), 100))
    for frame in range(count):
        for light, (zone, x) in LIGHTS.items():
            at = 4 + frame * LIGHTS_PER_FRAME * 3 + light * 3
            data[at : at + 3] = bytes(light_colour(looks[zone], frame, x, direction))
    return bytes(data)


def with_slot(section, slot, data):
    """The lighting bytes with slot `slot` replaced by `data`."""
    start = 1 + slot * SLOT_LENGTH
    return bytes(section[:start]) + bytes(data) + bytes(section[start + SLOT_LENGTH :])


def changed_span(old, new):
    """(first, last) index where two byte strings differ, or None if they don't."""
    diff = [i for i, (a, b) in enumerate(zip(old, new)) if a != b]
    return (diff[0], diff[-1]) if diff else None


class GameSirLighting(Driver):
    """The T4 Kaleid's lighting: the looks, saved in gamesir_lighting.json, and the thread that
    saves them to the controller. Its device is the controller as input_devices lists it."""

    id = "gamesir"
    name = "GameSir controllers"

    def __init__(
        self,
        path=None,
        enabled=True,
        find_app=app_node,
        find_pads=pad_nodes,
        rumble=rumble_magic,
        open_link=AppModeLink,
        has_rule=rule_installed,
        accessible=lambda node: os.access(node, os.R_OK | os.W_OK),
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        self.path = Path(path) if path else DEFAULT_PATH
        self.enabled = enabled
        self._find_app = find_app
        self._find_pads = find_pads
        self._rumble = rumble
        self._open_link = open_link
        self._has_rule = has_rule
        self._accessible = accessible
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._settings = self._load()
        self._version = 0  # counts changes, so a change made while one is sent isn't lost
        self._due = None  # when the pending change is sent
        self._failures = 0
        self._status = "ok"  # or "error" after a change didn't reach the controller
        self._denied_until = None
        self._rule = None  # (checked at, answer)
        self._beat = None  # when the last heartbeat went
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    # ---- saved looks ---------------------------------------------------------------------------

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
            if name in ZONES and isinstance(look, dict) and look.get("effect") in ZONE_EFFECTS:
                try:
                    colour = check_frame([[look.get("colour_hex")]], 1, 1)[0][0]
                except ValueError:
                    colour = DEFAULT_LOOK["colour_hex"]
                settings["zones"][name] = {"effect": look["effect"], "colour_hex": colour}
        speed = settings["speed"]
        settings["speed"] = max(1, min(speed, 3)) if isinstance(speed, int) else 2
        if settings["direction"] not in ("left", "right"):
            settings["direction"] = "right"
        brightness = settings["brightness"]
        settings["brightness"] = (
            max(0, min(brightness, 100)) if isinstance(brightness, int) else 100
        )
        original = settings["original"]
        try:
            ok = isinstance(original, str) and len(bytes.fromhex(original)) == LIGHT_LENGTH
        except ValueError:
            ok = False
        settings["original"] = original if ok else None
        settings["pending"] = bool(settings["pending"])
        try:
            controller = settings["controller"]
            settings["controller"] = check_settings(**controller) if controller else {}
        except (TypeError, ValueError):
            settings["controller"] = {}
        settings["read"] = bool(settings["read"])
        device = settings["device"]
        if not (
            isinstance(device, dict)
            and device.get("report_rate") in REPORT_RATES
            and isinstance(device.get("rumble"), list)
            and isinstance(device.get("lights_off"), int)
        ):
            settings["device"] = None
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
            self._settings.update(changes, pending=True)
            self._save()
            self._version += 1
            self._due = self._clock() + QUIET_SECONDS
            self._failures = 0
        self._wake.set()
        return True

    # ---- the device ----------------------------------------------------------------------------

    @staticmethod
    def handles(device_id):
        return device_id == DEVICE_ID

    def _present(self):
        return bool(self._find_pads() or self._find_app())

    def _check_id(self, device_id):
        if not self.handles(device_id) or not self.enabled or not self._present():
            raise LookupError("Device not found")

    def _reachable(self):
        """Whether the app may open the controller's app mode, as far as it can tell before
        trying: a udev rule lets it, and it wasn't refused a moment ago."""
        now = self._clock()
        if self._denied_until is not None and now < self._denied_until:
            return False
        if self._rule is None or now - self._rule[0] > RULE_SECONDS:
            self._rule = (now, self._has_rule())
        return self._rule[1]

    def _require_ready(self, device_id):
        self._check_id(device_id)
        if not self._reachable():
            raise ValueError(NOTES["no-access"])

    def status(self):
        if not self.enabled or not self._present():
            return IDLE, "Plug a T4 Kaleid in with its cable to set its lights and settings."
        if not self._reachable():
            return PROBLEM, NOTES["no-access"]
        return (OK if self._status == "ok" else PROBLEM), NOTES[self._status]

    def capabilities_for(self, device):
        return self.capabilities()

    def capabilities(self):
        """Capabilities to put on the controller's device entry."""
        if not self.enabled:
            return {}
        if not self._reachable():
            return {"has_lighting": False, "lighting_note": NOTES["no-access"]}
        return {
            "has_lighting": True,
            "has_brightness": True,
            "has_controller_settings": True,
            "report_rates": list(REPORT_RATES),
            "rumble_levels": list(RUMBLE_LEVELS),
            "lights_off_minutes": list(LIGHTS_OFF_MINUTES),
            "effects": list(EFFECTS),
            # "matrix" is every zone at once ("All").
            "zones": ["matrix", *ZONES],
            "zone_effects": {"matrix": list(EFFECTS), **{z: list(ZONE_EFFECTS) for z in ZONES}},
            "lighting_note": NOTES[self._status],
        }

    def state(self, device_id):
        """Lighting values for the controller's state."""
        if not self.handles(device_id) or not self.enabled:
            return {}
        with self._lock:
            return {
                "brightness": self._settings["brightness"],
                "controller": self._controller_state(),
            }

    def _controller_state(self):
        """The settings as the controller has them, with the changes on their way to it."""
        s = self._settings
        device = s["device"]
        shown = {k: v for k, v in (device or {}).items() if k != "read_at"}
        shown.update(s["controller"])
        return {
            "report_rate": shown.get("report_rate"),
            "rumble": shown.get("rumble"),
            "lights_off": shown.get("lights_off"),
            "known": device is not None,
            "read_at": device.get("read_at") if device else None,
            "pending": bool(s["pending"] and (s["controller"] or s["read"])),
            "status": self._status,
        }

    # ---- the lighting API (see ../driver.py) -----------------------------------------------------

    def _looks(self):
        zones = self._settings["zones"]
        return {name: dict(zones.get(name) or DEFAULT_LOOK) for name in ZONES}

    def get_lighting(self, device_id):
        self._check_id(device_id)
        with self._lock:
            s = self._settings
            shared = {"speed": s["speed"], "direction": s["direction"]}
            if s["mode"] == "onboard":
                return {"matrix": dict(DEFAULT_LOOK, effect="onboard", **shared)}
            looks = self._looks()
        lighting = {}
        # "All" shows a look only while every zone has it.
        if len({json.dumps(look, sort_keys=True) for look in looks.values()}) == 1:
            lighting["matrix"] = dict(next(iter(looks.values())))
        lighting.update(looks)
        return {zone: dict(look, **shared) for zone, look in lighting.items()}

    def set_lighting(self, device_id, zone, effect, colour_hex, speed, direction=None):
        self._require_ready(device_id)
        if zone in (None, "", "matrix", "all"):
            targets = list(ZONES)
        elif zone in ZONES:
            targets = [zone]
        else:
            raise ValueError(f"The {NAME} has no '{zone}' lighting zone")
        effect = {"breathing": "breath", "off": "none", "rainbow": "spectrum"}.get(
            (effect or "").lower(), (effect or "").lower()
        )
        if effect == "onboard":
            if len(targets) != len(ZONES):
                raise ValueError("Built-in sets every zone at once: pick All")
            return self._change(mode="onboard")
        if effect not in ZONE_EFFECTS:
            raise ValueError(f"The {NAME} does not support the '{effect}' effect")
        colour = check_frame([[colour_hex]], 1, 1)[0][0]
        with self._lock:
            looks = self._looks()
            old_direction = self._settings["direction"]
        looks.update({name: {"effect": effect, "colour_hex": colour} for name in targets})
        # The controller plays one animation, so the speed and direction are shared by every zone.
        return self._change(
            mode="app",
            zones=looks,
            speed=max(1, min(int(speed), 3)),
            direction=direction if direction in ("left", "right") else old_direction,
        )

    def set_frame(self, device_id, frame):
        self._require_ready(device_id)
        raise ValueError(f"The {NAME} has no per-key colours")

    def set_brightness(self, device_id, brightness):
        self._require_ready(device_id)
        return self._change(brightness=max(0, min(int(brightness), 100)))

    # ---- the controller's settings -------------------------------------------------------------

    def set_controller_settings(self, device_id, report_rate=None, rumble=None, lights_off=None):
        """Change the report rate (Hz), the rumble strength ([left, right], %) or the minutes
        before the lights sleep (0: never). Sent a moment after the last change, like the
        lighting. Returns the settings as they'll be."""
        self._require_ready(device_id)
        wants = check_settings(report_rate, rumble, lights_off)
        if not wants:
            raise ValueError("Nothing to change")
        with self._lock:
            controller = dict(self._settings["controller"], **wants)
        self._change(controller=controller)
        with self._lock:
            return self._controller_state()

    def read_controller_settings(self, device_id):
        """Read the settings from the controller, in a moment. (Like a change, this takes the
        controller out of XInput mode for about two seconds.)"""
        self._require_ready(device_id)
        self._change(read=True)
        with self._lock:
            return self._controller_state()

    # ---- saving the looks to the controller ----------------------------------------------------

    def resume(self):
        """Send a change left unsent when the app last stopped, in a moment."""
        with self._lock:
            if self._settings["pending"]:
                self._due = self._clock() + START_SECONDS

    def start(self):
        if not self.enabled or self._thread:
            return
        self.resume()
        self._thread = threading.Thread(target=self._run, name="gamesir-lighting", daemon=True)
        self._thread.start()

    def shutdown(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self):
        while not self._stop.is_set():
            try:
                delay = self.tick(self._clock())
            except Exception:
                logger.exception("GameSir lighting failed")
                delay = RETRY_SECONDS
            self._wake.wait(delay)
            self._wake.clear()

    def tick(self, now):
        """Send the pending change once it is due. Returns how long until it should run again
        (None: until something changes)."""
        with self._lock:
            if not self._settings["pending"] or self._due is None:
                return None
            if now < self._due:
                return self._due - now
            wanted = json.loads(json.dumps(self._settings))
            version = self._version
        lighting_idle = wanted["mode"] == "onboard" and not wanted["original"]
        if lighting_idle and not (wanted["controller"] or wanted["read"]):
            return self._done(wanted, version, "nothing to put back")
        if not self._present():
            return SCAN_SECONDS
        if not self._reachable():
            return DENIED_SECONDS
        try:
            written = self._send(wanted)
        except PermissionError:
            logger.warning("The %s's app mode is root-only: its lighting can't be set", NAME)
            self._denied_until = self._clock() + DENIED_SECONDS
            return DENIED_SECONDS
        except OSError as e:
            with self._lock:
                self._failures += 1
                if self._failures > RETRIES:
                    logger.warning("Gave up setting the %s's lighting: %s", NAME, e)
                    self._status = "error"
                    self._due = None
                    return None
                logger.info("Couldn't set the %s's lighting (%s): trying again", NAME, e)
                self._due = self._clock() + RETRY_SECONDS
                return RETRY_SECONDS
        return self._done(wanted, version, f"{written} bytes written")

    def _done(self, wanted, version, what):
        """The controller shows `wanted`, the settings as they were at `version`."""
        logger.info("Set the %s's lighting (%s)", NAME, what)
        with self._lock:
            self._status = "ok"
            self._failures = 0
            if wanted["mode"] == "onboard":
                self._settings["original"] = None
            if self._version == version:
                self._settings["pending"] = False
                self._settings["controller"] = {}
                self._settings["read"] = False
                self._due = None
            self._save()
            return None if self._due is None else max(0.0, self._due - self._clock())

    def _enter(self):
        """The app-mode node, putting the controller in app mode if it isn't. NotReached if it
        doesn't go."""
        node = self._find_app()
        for attempt in range(ENTER_ATTEMPTS):
            if node is not None:
                break
            pads = self._find_pads()
            if not pads:
                raise NotReached(f"the {NAME} isn't connected in XInput mode")
            self._rumble(pads[attempt % len(pads)])
            deadline = self._clock() + ENTER_WAIT_SECONDS
            while node is None and self._clock() < deadline:
                self._sleep(POLL_SECONDS)
                node = self._find_app()
        if node is None:
            raise NotReached(f"the {NAME} didn't switch to app mode")
        deadline = self._clock() + ACCESS_WAIT_SECONDS
        while not self._accessible(node) and self._clock() < deadline:
            self._sleep(POLL_SECONDS)  # udev hands the new node to the input group
        return node

    def _send(self, wanted):
        """Make the controller's lighting what `wanted` (the settings) says. Returns how many
        bytes were written."""
        link = self._open_link(self._enter())
        self._beat = None
        try:
            written = self._send_settings(link, wanted["controller"])
            section = self._read(link, LIGHT_START, LIGHT_LENGTH)
            target = self._target(section, wanted)
            span = changed_span(section, target) if target is not None else None
            if span is None:
                return written
            first, last = span
            for at in range(first, last + 1, CHUNK):
                data = target[at : min(at + CHUNK, last + 1)]
                self._ask(link, write_command(LIGHT_START + at, data), WRITE_ANSWER)
            check = self._read(link, LIGHT_START + first, last - first + 1)
            if check != target[first : last + 1]:
                raise ControllerError("the lighting read back isn't what was written")
            return written + last - first + 1
        finally:
            try:
                link.send(EXIT_APP_MODE)
            except OSError:
                pass
            link.close()

    def _send_settings(self, link, wants):
        """Read the settings, write the wanted changes, and note what the controller has.
        Returns how many bytes were written."""
        block = self._read(link, SETTINGS_START, SETTINGS_LENGTH)
        target = settings_target(block, wants)
        written = 0
        for start, end in SETTINGS_SPANS:
            old = block[start - SETTINGS_START : end - SETTINGS_START]
            new = target[start - SETTINGS_START : end - SETTINGS_START]
            if old != new:
                self._ask(link, write_command(start, new), WRITE_ANSWER)
                written += len(new)
        if written:
            if self._read(link, SETTINGS_START, SETTINGS_LENGTH) != target:
                raise ControllerError("the settings read back aren't what was written")
            logger.info("Set the %s's settings: %s", NAME, read_settings(target))
        with self._lock:
            self._settings["device"] = dict(
                read_settings(target), read_at=time.strftime("%Y-%m-%dT%H:%M:%S%z")
            )
            self._save()
        return written

    def _target(self, section, wanted):
        """The lighting bytes to write over `section`, or None for nothing to do."""
        if wanted["mode"] == "onboard":
            original = wanted["original"]
            return bytes.fromhex(original) if original else None
        slot = section[0]
        if slot >= SLOTS:
            raise ControllerError(f"the controller says slot {slot} plays")
        with self._lock:
            if self._settings["original"] is None:
                # Kept before anything is written, for Built-in.
                self._settings["original"] = bytes(section).hex()
                self._save()
        looks = {name: dict(wanted["zones"].get(name) or DEFAULT_LOOK) for name in ZONES}
        data = slot_bytes(looks, wanted["speed"], wanted["brightness"], wanted["direction"])
        return with_slot(section, slot, data)

    def _ask(self, link, command, kind, offset=None):
        """Send a command and return the controller's answer of `kind` (for a read, the one for
        `offset`), sending the heartbeat as it goes."""
        now = self._clock()
        if self._beat is None or now - self._beat >= HEARTBEAT_SECONDS:
            link.send(HEARTBEAT)
            self._beat = now
        link.send(command)
        deadline = self._clock() + ANSWER_SECONDS
        while True:
            answer = link.receive(max(0.0, deadline - self._clock()))
            if answer is None:
                raise ControllerError(f"no answer to {bytes(command[:9]).hex(' ')}")
            if len(answer) > 8 and answer[4] == kind:
                if offset is None or ((answer[6] << 8) | answer[7]) == offset:
                    return answer

    def _read(self, link, start, length):
        data = bytearray()
        for offset in range(start, start + length, CHUNK):
            n = min(CHUNK, start + length - offset)
            answer = self._ask(link, read_command(offset, n), READ_ANSWER, offset)
            if answer[8] != n or len(answer) < 9 + n:
                raise ControllerError(f"a short answer reading {n} bytes at {offset}")
            data += answer[9 : 9 + n]
        return bytes(data)
