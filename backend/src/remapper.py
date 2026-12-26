"""Key, button, wheel and controller remapper for evdev devices.

For each device with remapping switched on, the event nodes that emit a bound control
are grabbed (no other program sees them) and mirrored by a virtual uinput device:
unbound events pass straight through, bound ones are replaced by their binding.

Bindings use the frontend's format: "Passthrough" (unbound), "key:KEY_LEFTCTRL+KEY_S"
(keys or buttons held together, by Linux evdev name), "macro:<id>" (a saved macro, see
macros.py), "text:<text>" (text typed as on a US keyboard) or an action name from
functions.json. Most actions are input events; the ones in DEVICE_ACTIONS change a device's
DPI, lighting or profile instead, through the manager's action handler (device_actions.py).
Controls are named by the evdev code they send:
- KEY_*, BTN_*: keys and buttons
- REL_WHEEL+/-, REL_HWHEEL+/-: wheel directions
- ABS_Z+, ABS_HAT0Y-, ...: one direction of an axis (a trigger, the d-pad, one side of a
  stick), pressed once it is pushed past half way
- STICK_LEFT, STICK_RIGHT: a whole stick, bound to a stick mode (mouse, scroll, WASD, arrows)
Controller axes use xpad's names; controllers that report them differently over Bluetooth
are translated (see axis_layout).

On a controller, key and mouse output goes to a separate virtual keyboard/mouse, so the
virtual pad stays a plain gamepad that games recognise. Where possible the virtual pad is put
ahead of the real one, for games that use only the first (controller_order.py). Rumble passes
through: effects a game uploads to the virtual pad are uploaded to the real one, and played,
changed and erased there.

Remaps are saved per device: a Razer device by its model (input_devices.razer_key), which
covers every USB ID the model has been seen with, so its bindings follow it from its cable to
its dongle; other devices by catalog id or USB ID.

A control doesn't always send its usual code: vendor software on Windows can store a mapping on
the device itself (a mouse's side button that sends V, say), and Linux can't read or change it.
detect_press listens, without grabbing, for what a control really sends; a device's "sends" map
(control id -> code it sends, as found by detect) is saved with its remap, and the app keys
that control's binding by that code.

Game mode (set apart from the bindings, with its own switch) stops a keyboard sending the keys
that take you out of a game: the Windows key, and Tab or F4 while Alt is held. A blocked
press is dropped along with its repeats and release; Alt itself still works.

One switch turns all of it on or off (RemapManager.set_on), Game mode included. Off, no device
is grabbed and no virtual device exists, so other programs (Steam Input, say) have them as if the
app weren't there; each device's own settings are kept for when it's switched on again.

Safety: keys are only grabbed while none are held; Left Ctrl + Left Alt + Backspace on a
remapped keyboard, or View + Menu + Xbox together on a remapped controller, turns that switch
off; if this process dies the kernel drops the grabs with it.
"""

import collections
import ctypes
import errno
import fcntl
import json
import logging
import math
import os
import queue
import re
import select
import threading
import time
from pathlib import Path

from . import controller_order, input_devices
from .input_devices import ecodes, evdev

logger = logging.getLogger(__name__)

CONFIG_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "razerctrl" / "remaps.json"
)
PASSTHROUGH = "Passthrough"
MACRO_PREFIX = "macro:"
TEXT_PREFIX = "text:"
MAX_TEXT = 500
TEXT_KEY_MS = 3  # pause between typed characters, so no program misses one
MACRO_MIN_PASS_SECONDS = 0.02  # a repeating macro never loops faster than this
SUPERVISE_SECONDS = 2.0
RETRY_SECONDS = 10.0
DISCOVER_SECONDS = 5.0
# A Razer USB ID OpenRazer didn't name a few times running (one it doesn't handle, say) is
# asked about only this often. The first misses retry sooner: OpenRazer can take a moment to
# add a device after it is plugged in.
UNRESOLVED_SECONDS = 60.0
UNRESOLVED_AFTER = 3
USB_ID = re.compile(r"^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$")
RELEASE_WAIT_SECONDS = 3.0
# While a controller steps aside for its copy (controller_order.py): how long other programs get
# to notice that it's gone, and then to take up the copy.
GONE_SECONDS = 0.4
COPY_SECONDS = 1.0
NOT_ON_DEVICE = "The device doesn't send this control"

# Actions that are plain input events. Anything else is reported as not applied and the
# control keeps its normal function.
ACTIONS = {
    "Left Click": {"hold": ["BTN_LEFT"]},
    "Right Click": {"hold": ["BTN_RIGHT"]},
    "Middle Click": {"hold": ["BTN_MIDDLE"]},
    "Mouse Button 4": {"hold": ["BTN_SIDE"]},
    "Mouse Button 5": {"hold": ["BTN_EXTRA"]},
    "Scroll Up": {"rel": ("REL_WHEEL", 1)},
    "Scroll Down": {"rel": ("REL_WHEEL", -1)},
    "Scroll Left": {"rel": ("REL_HWHEEL", -1)},
    "Scroll Right": {"rel": ("REL_HWHEEL", 1)},
    "Play / Pause": {"hold": ["KEY_PLAYPAUSE"]},
    "Stop": {"hold": ["KEY_STOPCD"]},
    "Next Track": {"hold": ["KEY_NEXTSONG"]},
    "Previous Track": {"hold": ["KEY_PREVIOUSSONG"]},
    "Mute / Unmute": {"hold": ["KEY_MUTE"]},
    "Volume Up (+1)": {"hold": ["KEY_VOLUMEUP"]},
    "Volume Up (+5)": {"tap": ["KEY_VOLUMEUP"], "count": 5},
    "Volume Up (+10)": {"tap": ["KEY_VOLUMEUP"], "count": 10},
    "Volume Down (+1)": {"hold": ["KEY_VOLUMEDOWN"]},
    "Volume Down (+5)": {"tap": ["KEY_VOLUMEDOWN"], "count": 5},
    "Volume Down (+10)": {"tap": ["KEY_VOLUMEDOWN"], "count": 10},
    "Brightness Up": {"hold": ["KEY_BRIGHTNESSUP"]},
    "Brightness Down": {"hold": ["KEY_BRIGHTNESSDOWN"]},
    "Screenshot": {"hold": ["KEY_SYSRQ"]},
    "Switch Window": {"hold": ["KEY_LEFTALT", "KEY_TAB"]},
    "Paste Clipboard": {"hold": ["KEY_LEFTCTRL", "KEY_V"]},
    "Copy Selection": {"hold": ["KEY_LEFTCTRL", "KEY_C"]},
    "Caps Lock Toggle": {"hold": ["KEY_CAPSLOCK"]},
    "Num Lock Toggle": {"hold": ["KEY_NUMLOCK"]},
    "Scroll Lock Toggle": {"hold": ["KEY_SCROLLLOCK"]},
    "No Action": {},
    # Controller buttons: only a controller can send these (its virtual pad has them).
    "Gamepad Button A": {"hold": ["BTN_A"]},
    "Gamepad Button B": {"hold": ["BTN_B"]},
    "Gamepad Button X": {"hold": ["BTN_X"]},
    "Gamepad Button Y": {"hold": ["BTN_Y"]},
    "Gamepad Button LB": {"hold": ["BTN_TL"]},
    "Gamepad Button RB": {"hold": ["BTN_TR"]},
    "Gamepad Button LT": {"axes": [("ABS_Z", 1)]},
    "Gamepad Button RT": {"axes": [("ABS_RZ", 1)]},
    "Gamepad Button LS": {"hold": ["BTN_THUMBL"]},
    "Gamepad Button RS": {"hold": ["BTN_THUMBR"]},
    "Gamepad Button Start": {"hold": ["BTN_START"]},
    "Gamepad Button Select": {"hold": ["BTN_SELECT"]},
    "Gamepad Button Guide": {"hold": ["BTN_MODE"]},
    "D-Pad Up": {"axes": [("ABS_HAT0Y", -1)]},
    "D-Pad Down": {"axes": [("ABS_HAT0Y", 1)]},
    "D-Pad Left": {"axes": [("ABS_HAT0X", -1)]},
    "D-Pad Right": {"axes": [("ABS_HAT0X", 1)]},
}

# Actions that change a device rather than send input: the session hands them to the manager's
# action handler, which does them one at a time on a thread of its own.
DEVICE_ACTIONS = frozenset(
    {
        "DPI Up",
        "DPI Down",
        "DPI Cycle",
        *(f"Sensitivity Stage {n}" for n in range(1, 6)),
        "Profile Cycle",
        *(f"Profile {n}" for n in range(1, 6)),
        "Smart Reel Toggle",
        "Lighting Profile Cycle",
        "Toggle Lighting On/Off",
        "Brightness Up (Device)",
        "Brightness Down (Device)",
    }
)
ACTION_QUEUE = 8  # device actions waiting at most; presses beyond that are dropped

# Desktop actions are the desktop's own shortcuts (their defaults), by XDG_CURRENT_DESKTOP name.
DESKTOP_SHORTCUTS = {
    "KDE": {
        "Virtual Desktop Left": ["KEY_LEFTCTRL", "KEY_LEFTMETA", "KEY_LEFT"],
        "Virtual Desktop Right": ["KEY_LEFTCTRL", "KEY_LEFTMETA", "KEY_RIGHT"],
        "Task View / Mission Control": ["KEY_LEFTMETA", "KEY_W"],
    },
    "GNOME": {
        "Virtual Desktop Left": ["KEY_LEFTMETA", "KEY_PAGEUP"],
        "Virtual Desktop Right": ["KEY_LEFTMETA", "KEY_PAGEDOWN"],
        "Task View / Mission Control": ["KEY_LEFTMETA", "KEY_S"],
    },
}
DESKTOP_ACTIONS = frozenset(name for shortcuts in DESKTOP_SHORTCUTS.values() for name in shortcuts)

# What Game mode can block: (keys blocked outright, keys blocked while Alt is held).
GAME_MODE_BLOCKS = {
    "meta": (("KEY_LEFTMETA", "KEY_RIGHTMETA"), ()),  # opens the desktop's launcher
    "alt_tab": ((), ("KEY_TAB",)),  # switches windows
    "alt_f4": ((), ("KEY_F4",)),  # closes the window
}
ALT_KEYS = ("KEY_LEFTALT", "KEY_RIGHTALT")


def game_mode_off():
    return {"enabled": False, "block": sorted(GAME_MODE_BLOCKS)}


def check_game_mode(game_mode):
    """{"enabled", "block": [names]} from what was sent, or ValueError saying what's wrong."""
    if not isinstance(game_mode, dict):
        raise ValueError("Game mode must be an object")
    block = game_mode.get("block", sorted(GAME_MODE_BLOCKS))
    if not isinstance(block, list) or any(b not in GAME_MODE_BLOCKS for b in block):
        raise ValueError(f"Game mode can block: {', '.join(sorted(GAME_MODE_BLOCKS))}")
    enabled = bool(game_mode.get("enabled"))
    if enabled and not block:
        raise ValueError("Pick at least one thing for Game mode to block")
    return {"enabled": enabled, "block": sorted(set(block))}


def game_mode_block(config):
    """The names Game mode blocks for a device's saved config: () when it's off."""
    game_mode = config.get("game_mode")
    return tuple(game_mode["block"]) if game_mode and game_mode["enabled"] else ()


# A desktop's shell, for when this process started before the desktop told systemd its name
# (the service starts at login, in parallel with the desktop).
PROC = Path("/proc")
DESKTOP_RESCAN_SECONDS = 10.0
DESKTOP_SHELLS = {
    "plasmashell": "KDE",
    "kwin_wayland": "KDE",
    "kwin_x11": "KDE",
    "gnome-shell": "GNOME",
}

# Type Text: the key, and whether Shift is held, for each character of a US keyboard.
TEXT_KEYS = {" ": ("KEY_SPACE", False), "\n": ("KEY_ENTER", False), "\t": ("KEY_TAB", False)}
for _c in "abcdefghijklmnopqrstuvwxyz":
    TEXT_KEYS[_c] = (f"KEY_{_c.upper()}", False)
    TEXT_KEYS[_c.upper()] = (f"KEY_{_c.upper()}", True)
for _plain, _shifted, _key in zip(
    "1234567890-=[]\\;',./`",
    '!@#$%^&*()_+{}|:"<>?~',
    "1 2 3 4 5 6 7 8 9 0 MINUS EQUAL LEFTBRACE RIGHTBRACE BACKSLASH SEMICOLON APOSTROPHE COMMA "
    "DOT SLASH GRAVE".split(),
):
    TEXT_KEYS[_plain] = (f"KEY_{_key}", False)
    TEXT_KEYS[_shifted] = (f"KEY_{_key}", True)
TEXT_PROBLEM = (
    f"Type Text types 1 to {MAX_TEXT} characters of a US keyboard: letters, digits, symbols "
    "and spaces"
)

# What a whole stick can do: move the pointer, scroll, or press keys (up, left, down, right).
STICK_MODES = {
    "Stick: Mouse Pointer": "mouse",
    "Stick: Scroll": "scroll",
    "Stick: WASD Keys": ("KEY_W", "KEY_A", "KEY_S", "KEY_D"),
    "Stick: Arrow Keys": ("KEY_UP", "KEY_LEFT", "KEY_DOWN", "KEY_RIGHT"),
}

WHEELS = ("REL_WHEEL", "REL_HWHEEL")
HI_RES = {"REL_WHEEL": "REL_WHEEL_HI_RES", "REL_HWHEEL": "REL_HWHEEL_HI_RES"}
POINTER_BASE = ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE"]
POINTER_REL = ["REL_X", "REL_Y", "REL_WHEEL", "REL_HWHEEL", "REL_WHEEL_HI_RES", "REL_HWHEEL_HI_RES"]
PANIC_KEYS = ("KEY_LEFTCTRL", "KEY_LEFTALT", "KEY_BACKSPACE")
PAD_PANIC = ("BTN_SELECT", "BTN_START", "BTN_MODE")

# Controller axes by their xpad names. Bluetooth Xbox controllers driven by hid-microsoft
# put the right stick on Z/RZ and the triggers on brake/gas.
LOGICAL_AXES = ("ABS_X", "ABS_Y", "ABS_RX", "ABS_RY", "ABS_Z", "ABS_RZ", "ABS_HAT0X", "ABS_HAT0Y")
TRIGGERS = ("ABS_Z", "ABS_RZ")
STICKS = {"STICK_LEFT": ("ABS_X", "ABS_Y"), "STICK_RIGHT": ("ABS_RX", "ABS_RY")}
BLUETOOTH_AXES = {"ABS_RX": "ABS_Z", "ABS_RY": "ABS_RZ", "ABS_Z": "ABS_BRAKE", "ABS_RZ": "ABS_GAS"}
PRESS_AT, RELEASE_AT = 0.5, 0.35  # stick and d-pad deflection that presses / releases
TRIGGER_PRESS_AT, TRIGGER_RELEASE_AT = 0.35, 0.2
DEADZONE = 0.15  # of a stick in mouse/scroll mode
MOUSE_SPEED = 1400  # pixels per second at full deflection
SCROLL_SPEED = 12  # wheel notches per second at full deflection
TICK_SECONDS = 0.008  # pointer/scroll updates while a stick is pushed
VIRTUAL_KBM_NAME = "Ctrl app virtual keyboard and mouse"

# Finding out what a control sends (detect): how long to wait for a press, how long a combo or
# a macro stored on the device may go on after it, and how long nothing has to be held for it
# to have ended.
DETECT_SECONDS = 5.0
DETECT_MAX_SECONDS = 15.0
DETECT_FOLLOW_SECONDS = 1.5
DETECT_QUIET_SECONDS = 0.3
DETECT_MAX_PRESSES = 32
DETECT_POLL_SECONDS = 0.02  # how often presses seen by a running remap are picked up
# Left click is never what a control is found to send: the click on Detect itself, or a click
# while waiting, would be taken for it, and binding it would take the mouse's left click away.
DETECT_IGNORED = {"BTN_LEFT"}
MODIFIER_KEYS = {
    "KEY_LEFTCTRL",
    "KEY_RIGHTCTRL",
    "KEY_LEFTSHIFT",
    "KEY_RIGHTSHIFT",
    "KEY_LEFTALT",
    "KEY_RIGHTALT",
    "KEY_LEFTMETA",
    "KEY_RIGHTMETA",
}
# Some codes have more than one name; these are the ones controls are named by (the app's
# device catalog uses BTN_A, not BTN_SOUTH or BTN_GAMEPAD).
PREFERRED_NAMES = {
    "KEY_MUTE",
    "KEY_HANGEUL",
    "KEY_SCREENLOCK",
    "KEY_ROTATE_DISPLAY",
    "KEY_DASHBOARD",
    "KEY_BRIGHTNESS_ZERO",
    "KEY_WWAN",
    "KEY_ZOOM",
    "KEY_SCREEN",
    "KEY_DISPLAYTOGGLE",
    "BTN_0",
    "BTN_LEFT",
    "BTN_TRIGGER",
    "BTN_A",
    "BTN_B",
    "BTN_X",
    "BTN_Y",
    "BTN_TOOL_PEN",
    "BTN_GEAR_DOWN",
    "BTN_TRIGGER_HAPPY1",
}
CONTROL_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
MAX_SENDS = 512


def _pad_code(code):
    """Whether a key code is a joystick/gamepad button (sent by the virtual pad)."""
    return (
        ecodes.BTN_JOYSTICK <= code <= 0x13F
        or ecodes.BTN_DPAD_UP <= code <= ecodes.BTN_DPAD_RIGHT
        or ecodes.BTN_TRIGGER_HAPPY1 <= code <= ecodes.BTN_TRIGGER_HAPPY40
    )


class MacroPlan:
    """A saved macro as input events: (key code, 1 or 0) presses and releases, and
    (None, seconds) pauses."""

    def __init__(self, macro):
        self.repeat = macro.get("repeat", "once")
        self.steps = []
        for step in macro.get("steps", []):
            if "delay" in step:
                self.steps.append((None, step["delay"] / 1000))
            else:
                code = ecodes.ecodes.get(step.get("key"))
                if isinstance(code, int):
                    self.steps.append((code, 1 if step.get("down") else 0))
        self.codes = {code for code, _ in self.steps if code is not None}


class Output:
    """What a bound control sends: keys held while it is held, keys tapped on press,
    a wheel step on press, controller axes pushed all the way while it is held, a macro, or a
    device action done on press. Empty means the control does nothing."""

    def __init__(self, hold=(), tap=(), count=1, rel=None, axes=(), macro=None, call=None):
        self.hold = [ecodes.ecodes[n] for n in hold]
        self.tap = [ecodes.ecodes[n] for n in tap]
        self.count = count
        self.rel = (ecodes.ecodes[rel[0]], rel[1]) if rel else None
        self.axes = list(axes)  # [(axis, sign)]: logical names until the device is known
        self.macro = macro  # MacroPlan
        self.call = call  # a DEVICE_ACTIONS name
        self.pad = bool(self.axes) or any(_pad_code(c) for c in self.hold + self.tap)

    def key_codes(self):
        codes = set(self.hold) | set(self.tap)
        if self.macro is not None:
            codes |= self.macro.codes
        return codes


class _Player:
    """One macro playing: where it is, when its next step is due and which keys it holds."""

    def __init__(self, ui, plan, loop):
        self.ui = ui
        self.plan = plan
        self.loop = loop
        self.index = 0
        self.due = self.pass_started = time.monotonic()
        self.pressed = set()


class StickMode:
    def __init__(self, mode):
        self.mode = mode  # "mouse", "scroll" or (up, left, down, right) key names


def parse_source(source):
    """'KEY_A' -> (EV_KEY, code, 0); 'REL_WHEEL+' -> (EV_REL, code, 1);
    'ABS_Z+' -> (EV_ABS, 'ABS_Z', 1); 'STICK_LEFT' -> ('stick', 'STICK_LEFT', 0).
    None if invalid."""
    if ecodes is None or not isinstance(source, str):
        return None
    if source in STICKS:
        return "stick", source, 0
    sign = {"+": 1, "-": -1}.get(source[-1:], 0)
    if sign and source[:-1] in WHEELS:
        return ecodes.EV_REL, ecodes.ecodes[source[:-1]], sign
    if sign and source[:-1] in LOGICAL_AXES:
        return ecodes.EV_ABS, source[:-1], sign
    if source.startswith(("KEY_", "BTN_")) and isinstance(ecodes.ecodes.get(source), int):
        return ecodes.EV_KEY, ecodes.ecodes[source], 0
    return None


def key_name(code):
    """A key or button code's name (BTN_A for 0x130, not BTN_SOUTH); None if it has none."""
    names = ecodes.keys.get(code)
    if isinstance(names, (list, tuple)):
        return next((n for n in names if n in PREFERRED_NAMES), names[0])
    return names


def _sendable(control, code):
    """Whether "control sends code" can be saved: a control id from the app's device catalog,
    and a code named as parse_source names one (a key, button, wheel or axis direction; not a
    whole stick)."""
    parsed = parse_source(code)
    return (
        isinstance(control, str)
        and bool(CONTROL_ID.match(control))
        and bool(parsed)
        and parsed[0] != "stick"
    )


def clean_sends(sends):
    """A device's "sends" map, checked: {control id: the code it sends}. ValueError if anything
    in it is wrong."""
    if not isinstance(sends, dict) or len(sends) > MAX_SENDS:
        raise ValueError(f"sends must map at most {MAX_SENDS} control ids to codes")
    for control, code in sends.items():
        if not _sendable(control, code):
            raise ValueError(f"Can't save that {control!r} sends {code!r}")
    return dict(sends)


_desktop = None
_desktop_checked = float("-inf")


def current_desktop():
    """The desktop this session runs ("KDE", "GNOME"), if it is one whose shortcuts are known."""
    global _desktop, _desktop_checked
    for name in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"):
        if name.upper() in DESKTOP_SHORTCUTS:
            return name.upper()
    if _desktop is None and time.monotonic() - _desktop_checked >= DESKTOP_RESCAN_SECONDS:
        # Started before the desktop said its name: look for its shell among this user's
        # processes (the desktop doesn't change while it runs, so once found it is kept).
        _desktop_checked = time.monotonic()
        uid = os.getuid()
        for proc in PROC.glob("[0-9]*"):
            try:
                if proc.stat().st_uid == uid:
                    _desktop = DESKTOP_SHELLS.get((proc / "comm").read_text().strip())
            except OSError:
                continue
            if _desktop:
                break
    return _desktop


def text_plan(text):
    """Type Text's text as a macro of key presses, or None if it can't be typed."""
    if not 1 <= len(text) <= MAX_TEXT or any(c not in TEXT_KEYS for c in text):
        return None
    steps = []
    for c in text:
        key, shift = TEXT_KEYS[c]
        keys = ["KEY_LEFTSHIFT", key] if shift else [key]
        steps += [{"key": k, "down": True} for k in keys]
        steps += [{"key": k, "down": False} for k in reversed(keys)]
        steps.append({"delay": TEXT_KEY_MS})
    return MacroPlan({"repeat": "once", "steps": steps})


def resolve(binding, macros=None):
    """Turn a binding string into an Output (or a StickMode); None if it can't be sent.
    macros: saved macros by id."""
    if not isinstance(binding, str) or binding == PASSTHROUGH:
        return None
    if binding in STICK_MODES:
        return StickMode(STICK_MODES[binding])
    if binding.startswith(MACRO_PREFIX):
        macro = (macros or {}).get(binding[len(MACRO_PREFIX) :])
        return Output(macro=MacroPlan(macro)) if macro else None
    if binding.startswith(TEXT_PREFIX):
        plan = text_plan(binding[len(TEXT_PREFIX) :])
        return Output(macro=plan) if plan else None
    if binding in DEVICE_ACTIONS:
        return Output(call=binding)
    if binding in DESKTOP_ACTIONS:
        keys = DESKTOP_SHORTCUTS.get(current_desktop(), {}).get(binding)
        return Output(hold=keys) if keys else None
    if binding.startswith("key:"):
        names = [n for n in binding[4:].split("+") if n]
        if not names or any(not n.startswith(("KEY_", "BTN_")) for n in names):
            return None
        if any(not isinstance(ecodes.ecodes.get(n), int) for n in names):
            return None
        return Output(hold=names)
    spec = ACTIONS.get(binding)
    return Output(**spec) if spec is not None else None


def why_unsent(binding):
    """Why resolve() can't send a binding, for the app to show next to the control."""
    if binding.startswith(MACRO_PREFIX):
        return "This macro was deleted"
    if binding.startswith(TEXT_PREFIX):
        return TEXT_PROBLEM
    if binding in DESKTOP_ACTIONS:
        return "The Ctrl app knows this shortcut on KDE Plasma and GNOME only"
    return "This action can't be sent from Linux yet"


def axis_layout(abs_codes):
    """Logical (xpad) axis name -> this controller's axis code."""
    bluetooth = ecodes.ABS_RX not in abs_codes and ecodes.ABS_GAS in abs_codes
    names = BLUETOOTH_AXES if bluetooth else {}
    return {n: ecodes.ecodes[names.get(n, n)] for n in LOGICAL_AXES}


# Rumble ioctls, made directly: python-evdev 2.0's begin_upload and begin_erase never pass the
# request id (so the kernel refuses them), and its upload_effect holds the interpreter lock while a
# device answers, stalling every other thread. fcntl.ioctl lets them run.


def _ioc(direction, kind, nr, size):
    return (direction << 30) | (size << 16) | (ord(kind) << 8) | nr


def _ff_ioctl(fd, nr, request):
    """UI_BEGIN/END_FF_UPLOAD (200, 201) and UI_BEGIN/END_FF_ERASE (202, 203) on a uinput fd."""
    direction = 3 if nr in (200, 202) else 1  # _IOWR for begin, _IOW for end
    fcntl.ioctl(fd, _ioc(direction, "U", nr, ctypes.sizeof(request)), request, True)


def _upload_effect(fd, effect):
    """EVIOCSFF: upload (or, with an existing id, change) an effect; returns its id."""
    fcntl.ioctl(fd, _ioc(1, "E", 0x80, ctypes.sizeof(effect)), effect, True)
    return effect.id


def _erase_effect(fd, effect_id):
    """EVIOCRMFF"""
    fcntl.ioctl(fd, _ioc(1, "E", 0x81, ctypes.sizeof(ctypes.c_int)), effect_id)


def _release_wait(devices):
    """Wait (briefly) until no key or button is held, so grabbing can't leave one stuck."""
    deadline = time.monotonic() + RELEASE_WAIT_SECONDS
    while time.monotonic() < deadline:
        if not any(dev.active_keys() for dev in devices):
            return
        time.sleep(0.03)


class Session(threading.Thread):
    """Runs one device's remap until stopped, unplugged or panicked."""

    def __init__(self, key, bindings, macros, on_panic, ids=(), run_action=None, block=()):
        super().__init__(name=f"remap-{key}", daemon=True)
        self.key = key
        self.run_action = run_action  # run_action(key, name) queues a device action
        self.ids = tuple(ids)  # USB IDs of a Razer model (see input_devices.node_paths)
        self.bindings = dict(bindings)
        self.macros = macros  # the saved macros its bindings use, by id
        self.on_panic = on_panic
        self.stop_event = threading.Event()
        self.ready = threading.Event()
        self.active = False
        self.error = None
        self.missing = {}  # bound source -> why it isn't applied
        # Game mode: the names it blocks (see GAME_MODE_BLOCKS), and those as key codes.
        self.block = tuple(block)
        self.blocked, self.alt_blocked = set(), set()
        for name in self.block:
            outright, with_alt = GAME_MODE_BLOCKS[name]
            self.blocked |= {ecodes.ecodes[n] for n in outright}
            self.alt_blocked |= {ecodes.ecodes[n] for n in with_alt}
        self.alt_codes = {ecodes.ecodes[n] for n in ALT_KEYS} if self.block else set()
        self.swallowed = set()  # blocked keys held down: their repeats and release are dropped

        self.is_pad = False
        # A controller's: whether its copy comes before it, for games that use only the first.
        self.in_front = None
        self.usb = None  # the USB side of a controller that stepped aside for its copy
        self.key_out = {}  # code -> Output
        self.rel_out = {}  # (code, sign) -> Output
        self.axis_out = {}  # (axis code, sign) -> Output
        self.motion = []  # [(mode, x axis code, y axis code)] sticks moving the pointer/wheel
        self.consumed = set()  # axis codes whose events are replaced
        self.triggers = set()  # one-sided axis codes (triggers)
        self.absinfo = {}  # axis code -> AbsInfo
        self.value = {}  # axis code -> latest value from the device
        self.sent = {}  # axis code -> value last sent to the virtual pad
        self.pressed = set()  # (axis code, sign) directions currently pressed
        self.remainder = {}  # sub-pixel / sub-notch motion carried to the next tick
        self.last_tick = None
        self.kbm = None  # virtual keyboard/mouse for a controller's key and mouse output

        self.hi_res = {ecodes.ecodes[HI_RES[w]]: ecodes.ecodes[w] for w in WHEELS}
        self.panic_keys = {ecodes.ecodes[n] for n in PANIC_KEYS}
        self.pad_panic = {ecodes.ecodes[n] for n in PAD_PANIC}
        self.down = set()
        self.held = {}  # source -> (uinput, [key codes], [(axis, sign)])
        self.passed = {}  # unbound key code held down -> uinput it was forwarded to
        self.out_refs = {}  # (id(uinput), code) -> count
        self.nodes = []  # [(InputDevice, UInput)]
        self.players = {}  # source -> _Player for macros playing
        self.effects = {}  # real device fd -> {virtual pad's effect id: real device's effect id}
        # Called with (node path, event) for every event read from the device, before it is
        # remapped: detect() hears the nodes this session has grabbed through it.
        self.taps = []

    # ---- setup ------------------------------------------------------------------------

    def _build(self, keys, rels, abss):
        """Turn the bindings into lookup tables for this device's controls."""
        if self.is_pad:
            layout = axis_layout(abss)
            self.triggers = {layout[n] for n in TRIGGERS}
        else:
            layout = {n: ecodes.ecodes[n] for n in LOGICAL_AXES}
        for source, binding in self.bindings.items():
            parsed, target = parse_source(source), resolve(binding, self.macros)
            if not parsed or target is None:
                continue
            kind, code, sign = parsed
            if kind == "stick":
                if not isinstance(target, StickMode):
                    self.missing[source] = "Choose a stick mode for a stick"
                    continue
                x, y = (layout[a] for a in STICKS[source])
                if x not in abss or y not in abss:
                    self.missing[source] = NOT_ON_DEVICE
                    continue
                self.consumed |= {x, y}
                if isinstance(target.mode, str):
                    self.motion.append((target.mode, x, y))
                else:
                    up, left, down, right = target.mode
                    for axis, s, name in ((y, -1, up), (x, -1, left), (y, 1, down), (x, 1, right)):
                        self.axis_out[(axis, s)] = Output(hold=[name])
                continue
            if isinstance(target, StickMode):
                self.missing[source] = "Stick modes only work on a stick"
                continue
            if target.pad and not self.is_pad:
                self.missing[source] = "Controller buttons can only be sent from a controller"
                continue
            target.axes = [(layout[n], s) for n, s in target.axes]
            if kind == ecodes.EV_KEY and code in keys:
                self.key_out[code] = target
            elif kind == ecodes.EV_REL and code in rels:
                self.rel_out[(code, sign)] = target
            elif kind == ecodes.EV_ABS and layout[code] in abss:
                self.axis_out[(layout[code], sign)] = target
                self.consumed.add(layout[code])
            else:
                self.missing[source] = NOT_ON_DEVICE

    def _outputs(self):
        return [*self.key_out.values(), *self.rel_out.values(), *self.axis_out.values()]

    def _wanted(self, caps):
        """Whether this node emits a bound control."""
        keys = set(caps.get(ecodes.EV_KEY, []))
        rels = set(caps.get(ecodes.EV_REL, []))
        abss = set(caps.get(ecodes.EV_ABS, []))
        return (
            any(c in keys for c in self.key_out)
            or any(c in keys for c in self.blocked | self.alt_blocked)
            or any(c in rels for c, _ in self.rel_out)
            or any(c in abss for c in self.consumed)
        )

    def _make_kbm(self):
        """A controller's key and mouse output goes to its own virtual keyboard/mouse: a
        pad with keyboard keys can be ignored by desktops, or not recognised by games."""
        outs = self._outputs()
        needed = bool(self.motion) or any(
            o.rel or any(not _pad_code(c) for c in o.key_codes()) for o in outs
        )
        if not needed:
            return
        keys = set(range(ecodes.KEY_ESC, ecodes.KEY_MICMUTE + 1))
        keys |= {ecodes.ecodes[n] for n in POINTER_BASE + ["BTN_SIDE", "BTN_EXTRA"]}
        for out in outs:
            keys |= {c for c in out.key_codes() if not _pad_code(c)}
        self.kbm = evdev.UInput(
            events={
                ecodes.EV_KEY: sorted(keys),
                ecodes.EV_REL: [ecodes.ecodes[n] for n in POINTER_REL],
            },
            name=VIRTUAL_KBM_NAME,
            phys=input_devices.VIRTUAL_PHYS,
            bustype=ecodes.BUS_VIRTUAL,
        )

    def _copy_spec(self, dev):
        caps = dev.capabilities(absinfo=True)
        for ev_type in (ecodes.EV_SYN, ecodes.EV_REP):
            caps.pop(ev_type, None)
        # Rumble: the virtual device offers the real one's effects, as many as it holds.
        max_effects = (dev.ff_effects_count or 16) if caps.get(ecodes.EV_FF) else 0
        if not max_effects:
            caps.pop(ecodes.EV_FF, None)
        keys = set(caps.get(ecodes.EV_KEY, []))
        rels = set(caps.get(ecodes.EV_REL, []))
        for out in self._outputs():
            codes = out.key_codes()
            if self.kbm is not None:
                codes = {c for c in codes if _pad_code(c)}  # the rest goes to the kbm
            keys |= codes
            if self.kbm is None and (
                out.rel or any(ecodes.BTN_MOUSE <= c <= ecodes.BTN_TASK for c in codes)
            ):
                keys |= {ecodes.ecodes[n] for n in POINTER_BASE}
                rels |= {ecodes.ecodes[n] for n in POINTER_REL}
        caps[ecodes.EV_KEY] = sorted(keys)
        if rels:
            caps[ecodes.EV_REL] = sorted(rels)
        if ecodes.EV_ABS in caps:
            # Replaced axes start at rest on the virtual pad.
            caps[ecodes.EV_ABS] = [
                (code, info._replace(value=self._rest(code)) if code in self.consumed else info)
                for code, info in caps[ecodes.EV_ABS]
            ]
            for code, info in caps[ecodes.EV_ABS]:
                self.sent[code] = info.value
        return {
            "events": caps,
            "name": dev.name[:79],
            "phys": input_devices.VIRTUAL_PHYS,
            "vendor": dev.info.vendor,
            "product": dev.info.product,
            "version": dev.info.version,
            "bustype": dev.info.bustype,
            "max_effects": max_effects,
        }

    @staticmethod
    def _make_copy(spec):
        ui = evdev.UInput(**spec)
        os.set_blocking(ui.fd, False)
        return ui

    def _copy_first(self, dev, usb):
        """Make a controller's copy while the real one steps aside, so the copy comes first.
        Returns (the real one opened again, its copy), or None if it wouldn't step aside."""
        spec = self._copy_spec(dev)
        _release_wait([dev])  # a button held now would stay held for whoever is listening
        try:
            usb.leave()
        except OSError as e:
            logger.warning("Remap %s: the controller can't step aside: %s", self.key, e)
            return None
        dev.close()
        ui = None
        try:
            try:
                self.stop_event.wait(GONE_SECONDS)
                ui = self._make_copy(spec)
                self.stop_event.wait(COPY_SECONDS)
            finally:
                usb.come_back()
            return usb.wait_back(evdev.InputDevice), ui
        except BaseException:
            if ui is not None:
                ui.close()
            raise

    # ---- rumble -----------------------------------------------------------------------

    def _ff_request(self, dev, ui, ev):
        """A game uploads or erases an effect on the virtual pad: do the same on the real one.

        The game waits until this answers, with the real device's result.
        """
        effects = self.effects.setdefault(dev.fd, {})
        upload = ev.code == ecodes.UI_FF_UPLOAD
        if not upload and ev.code != ecodes.UI_FF_ERASE:
            return
        request = evdev.ff.UInputUpload() if upload else evdev.ff.UInputErase()
        request.request_id = ev.value
        try:
            _ff_ioctl(ui.fd, 200 if upload else 202, request)
        except OSError as e:  # the game gave up waiting; nothing to answer
            logger.debug("Rumble request %s on %s is gone: %s", ev.value, dev.path, e)
            return
        try:
            if upload:
                effect = evdev.ff.Effect.from_buffer_copy(request.effect)
                virtual_id = effect.id
                effect.id = effects.get(virtual_id, -1)  # -1: a new effect
                effects[virtual_id] = _upload_effect(dev.fd, effect)
            else:
                real_id = effects.pop(request.effect_id, None)
                if real_id is not None:
                    _erase_effect(dev.fd, real_id)
            request.retval = 0
        except OSError as e:  # the real device's answer goes back to the game
            logger.debug("Rumble effect %s failed on %s: %s", ev.code, dev.path, e)
            request.retval = -(e.errno or errno.EIO)
        try:
            _ff_ioctl(ui.fd, 201 if upload else 203, request)
        except OSError as e:
            logger.debug("Rumble request %s on %s could not be answered: %s", ev.value, dev.path, e)

    def _ff_play(self, dev, ev):
        """Play or stop an effect, or set the gain or autocentre, on the real device."""
        if ev.code in (ecodes.FF_GAIN, ecodes.FF_AUTOCENTER):
            dev.write(ecodes.EV_FF, ev.code, ev.value)
            return
        real_id = self.effects.get(dev.fd, {}).get(ev.code)
        if real_id is not None:
            dev.write(ecodes.EV_FF, real_id, ev.value)

    def _ff_clear(self, dev):
        """Stop and remove what games left on the real device."""
        for real_id in self.effects.pop(dev.fd, {}).values():
            try:
                dev.write(ecodes.EV_FF, real_id, 0)
                _erase_effect(dev.fd, real_id)
            except OSError:
                pass

    def _open(self):
        paths = input_devices.node_paths(self.key, self.ids)
        if not paths:
            raise LookupError("Device is not connected")
        devs, caps = [], {}
        for path in paths:
            try:
                dev = evdev.InputDevice(path)
            except OSError:
                continue
            devs.append(dev)
            caps[dev.path] = dev.capabilities(absinfo=False)
        union = {t: set() for t in (ecodes.EV_KEY, ecodes.EV_REL, ecodes.EV_ABS)}
        for c in caps.values():
            for t in union:
                union[t] |= set(c.get(t, []))
        self.is_pad = any(
            ecodes.BTN_GAMEPAD in c.get(ecodes.EV_KEY, []) and ecodes.EV_ABS in c
            for c in caps.values()
        )
        self._build(union[ecodes.EV_KEY], union[ecodes.EV_REL], union[ecodes.EV_ABS])
        chosen = []
        for dev in devs:
            if self._wanted(caps[dev.path]):
                chosen.append(dev)
            else:
                dev.close()
        if not chosen:
            raise LookupError("None of the bound controls were found on the device")
        for dev in chosen:
            for code, info in dev.capabilities(absinfo=True).get(ecodes.EV_ABS, []):
                self.absinfo[code] = info
                self.value[code] = info.value
        moved = None
        if self.is_pad:
            self._make_kbm()
            usb = controller_order.usb_pad(chosen[0].path) if len(chosen) == 1 else None
            if usb is not None and usb.movable():
                moved = self._copy_first(chosen[0], usb)
            self.in_front = moved is not None
        if moved:
            self.usb = usb
            self.nodes.append(moved)
        else:
            for dev in chosen:
                self.nodes.append((dev, self._make_copy(self._copy_spec(dev))))
        _release_wait([dev for dev, _ in self.nodes])
        for dev, _ in self.nodes:
            dev.grab()

    # ---- axes -------------------------------------------------------------------------

    def _norm(self, code, value):
        return axis_position(self.absinfo[code], value, code in self.triggers)

    def _rest(self, code):
        info = self.absinfo.get(code)
        if info is None:
            return 0
        if code in self.triggers:
            return info.min
        return int(round((info.max + info.min) / 2))

    def _send_axis(self, ui, code, value):
        if self.sent.get(code) != value:
            self.sent[code] = value
            ui.write(ecodes.EV_ABS, code, value)

    def _emit_axis(self, ui, code, sign, on):
        info = self.absinfo.get(code)
        if info is None:
            return
        value = (info.max if sign > 0 else info.min) if on else self._rest(code)
        self._send_axis(ui, code, value)
        ui.syn()

    def _handle_axis(self, ui, ev):
        self.value[ev.code] = ev.value
        norm = self._norm(ev.code, ev.value)
        trigger = ev.code in self.triggers
        for sign in (1, -1):
            out = self.axis_out.get((ev.code, sign))
            if out is None:
                continue
            direction = (ev.code, sign)
            if direction in self.pressed:
                on = norm * sign > (TRIGGER_RELEASE_AT if trigger else RELEASE_AT)
            else:
                on = norm * sign > (TRIGGER_PRESS_AT if trigger else PRESS_AT)
            if on and direction not in self.pressed:
                self.pressed.add(direction)
                self._press(ui, ("abs",) + direction, out)
            elif not on and direction in self.pressed:
                self.pressed.discard(direction)
                self._release(("abs",) + direction)
        # The game sees the axis at rest while it is on a bound side (or a stick moves
        # the pointer); an unbound side still works as normal.
        replaced = (
            any(ev.code in (x, y) for _, x, y in self.motion)
            or (norm > 0 and (ev.code, 1) in self.axis_out)
            or (norm < 0 and (ev.code, -1) in self.axis_out)
        )
        self._send_axis(ui, ev.code, self._rest(ev.code) if replaced else ev.value)

    def _stick(self, x, y):
        nx = self._norm(x, self.value.get(x, self._rest(x)))
        ny = self._norm(y, self.value.get(y, self._rest(y)))
        return nx, ny, math.hypot(nx, ny)

    def _moving(self):
        return any(self._stick(x, y)[2] > DEADZONE for _, x, y in self.motion)

    def _tick(self):
        """Move the pointer / scroll for sticks in mouse or scroll mode."""
        now = time.monotonic()
        dt = min(now - (self.last_tick or now), 0.05)
        self.last_tick = now
        if self.kbm is None:
            return
        wrote = False
        for mode, x, y in self.motion:
            nx, ny, m = self._stick(x, y)
            if m <= DEADZONE:
                self.remainder.pop((mode, x), None)
                continue
            scale = ((min(m, 1.0) - DEADZONE) / (1 - DEADZONE)) ** 1.6
            ux, uy = nx / m, ny / m
            rx, ry, nh, nv = self.remainder.get((mode, x), (0.0, 0.0, 0.0, 0.0))
            if mode == "mouse":
                step = MOUSE_SPEED * scale * dt
                rx, ry = rx + ux * step, ry + uy * step
                dx, dy = int(rx), int(ry)
                rx, ry = rx - dx, ry - dy
                for code, d in ((ecodes.REL_X, dx), (ecodes.REL_Y, dy)):
                    if d:
                        self.kbm.write(ecodes.EV_REL, code, d)
                        wrote = True
            else:
                # Scroll in hi-res units (120 per notch); ignore the minor direction.
                step = SCROLL_SPEED * 120 * scale * dt
                ux = ux if abs(ux) > 0.35 else 0.0
                uy = uy if abs(uy) > 0.35 else 0.0
                rx, ry = rx + ux * step, ry - uy * step
                hx, hy = int(rx), int(ry)
                rx, ry = rx - hx, ry - hy
                nh, nv = nh + hx, nv + hy
                for hi, lo, d, acc in (
                    (ecodes.REL_HWHEEL_HI_RES, ecodes.REL_HWHEEL, hx, nh),
                    (ecodes.REL_WHEEL_HI_RES, ecodes.REL_WHEEL, hy, nv),
                ):
                    if d:
                        self.kbm.write(ecodes.EV_REL, hi, d)
                        wrote = True
                    notches = int(acc / 120)
                    if notches:
                        self.kbm.write(ecodes.EV_REL, lo, notches)
                if abs(nh) >= 120:
                    nh -= int(nh / 120) * 120
                if abs(nv) >= 120:
                    nv -= int(nv / 120) * 120
            self.remainder[(mode, x)] = (rx, ry, nh, nv)
        if wrote:
            self.kbm.syn()

    # ---- event handling ---------------------------------------------------------------

    def _out_key(self, ui, code, value):
        ref = (id(ui), code)
        count = self.out_refs.get(ref, 0) + (1 if value else -1)
        self.out_refs[ref] = max(count, 0)
        if (value and count == 1) or (not value and count <= 0):
            ui.write(ecodes.EV_KEY, code, value)
            ui.syn()

    def _emit_key(self, ui, code, value):
        target = ui if self.kbm is None or _pad_code(code) else self.kbm
        self._out_key(target, code, value)

    def _scroll(self, ui, code, value):
        ui = self.kbm or ui
        ui.write(ecodes.EV_REL, code, value)
        hi = {
            ecodes.REL_WHEEL: ecodes.REL_WHEEL_HI_RES,
            ecodes.REL_HWHEEL: ecodes.REL_HWHEEL_HI_RES,
        }
        ui.write(ecodes.EV_REL, hi[code], value * 120)
        ui.syn()

    def _press(self, ui, source, out):
        if out.call is not None:
            if self.run_action is not None:
                self.run_action(self.key, out.call)
            return
        if out.macro is not None:
            self._macro_press(ui, source, out.macro)
            return
        if out.rel:
            self._scroll(ui, *out.rel)
        for _ in range(out.count if out.tap else 0):
            for code in out.tap:
                self._emit_key(ui, code, 1)
            for code in reversed(out.tap):
                self._emit_key(ui, code, 0)
        for code in out.hold:
            self._emit_key(ui, code, 1)
        for axis, sign in out.axes:
            self._emit_axis(ui, axis, sign, True)
        if source is not None and (out.hold or out.axes):
            self.held[source] = (ui, list(out.hold), list(out.axes))

    def _release(self, source):
        player = self.players.get(source)
        if player is not None and player.plan.repeat == "while_held":
            self._stop_macro(source)
        ui, codes, axes = self.held.pop(source, (None, [], []))
        for code in reversed(codes):
            self._emit_key(ui, code, 0)
        for axis, sign in axes:
            self._emit_axis(ui, axis, sign, False)

    # ---- macros -----------------------------------------------------------------------

    def _macro_press(self, ui, source, plan):
        # A wheel step has no release, so it plays the macro once.
        key = source if source is not None else ("rel", id(plan))
        playing = key in self.players
        if plan.repeat == "toggle" and playing:
            self._stop_macro(key)
        elif not playing:
            loop = source is not None and plan.repeat in ("while_held", "toggle")
            self.players[key] = _Player(ui, plan, loop)
            self._run_macros()

    def _stop_macro(self, key):
        player = self.players.pop(key, None)
        if player is not None:
            for code in player.pressed:
                self._emit_key(player.ui, code, 0)

    def _run_macros(self):
        """Send every macro step that is due."""
        now = time.monotonic()
        for key, p in list(self.players.items()):
            while p.due <= now:
                if p.index >= len(p.plan.steps):
                    if not p.loop:
                        self._stop_macro(key)
                        break
                    p.index = 0
                    p.due = max(p.due, p.pass_started + MACRO_MIN_PASS_SECONDS, now)
                    p.pass_started = p.due
                    continue
                code, value = p.plan.steps[p.index]
                p.index += 1
                if code is None:
                    p.due = now + value
                elif value and code not in p.pressed:
                    p.pressed.add(code)
                    self._emit_key(p.ui, code, 1)
                elif not value and code in p.pressed:
                    p.pressed.discard(code)
                    self._emit_key(p.ui, code, 0)

    def _macro_wait(self):
        """Seconds until the next macro step, or None when none is playing."""
        if not self.players:
            return None
        return max(0.0, min(p.due for p in self.players.values()) - time.monotonic())

    def _handle(self, dev, ui, ev):
        if ev.type == ecodes.EV_KEY:
            if ev.value == 1:
                self.down.add(ev.code)
                if self.panic_keys <= self.down or (self.is_pad and self.pad_panic <= self.down):
                    raise _Panic()
            elif ev.value == 0:
                self.down.discard(ev.code)
            if self._blocked(ev.code, ev.value):
                return
            out = self.key_out.get(ev.code)
            if out is None:
                ui.write(ev.type, ev.code, ev.value)
                if ev.value == 1:
                    self.passed[ev.code] = ui
                elif ev.value == 0:
                    self.passed.pop(ev.code, None)
            elif ev.value == 1:
                self._press(ui, ev.code, out)
            elif ev.value == 0:
                self._release(ev.code)
            return
        if ev.type == ecodes.EV_ABS and ev.code in self.consumed:
            self._handle_axis(ui, ev)
            return
        if ev.type == ecodes.EV_REL and ev.value:
            sign = 1 if ev.value > 0 else -1
            if ev.code in self.hi_res:
                if (self.hi_res[ev.code], sign) in self.rel_out:
                    return  # the low-res event of the same step does the remap
            else:
                out = self.rel_out.get((ev.code, sign))
                if out is not None:
                    for _ in range(abs(ev.value)):
                        self._press(ui, None, out)
                        for code in reversed(out.hold):
                            self._emit_key(ui, code, 0)
                        for axis, s in out.axes:
                            self._emit_axis(ui, axis, s, False)
                    return
        if ev.type == ecodes.EV_ABS:
            self.sent[ev.code] = ev.value
        ui.write(ev.type, ev.code, ev.value)

    def _blocked(self, code, value):
        """Game mode: whether to drop this key event. A press is dropped when its key is
        blocked, or blocked with Alt while Alt is held; its repeats and release go with it,
        even if Alt is let go first."""
        if value == 1:
            if code in self.blocked or (code in self.alt_blocked and self.down & self.alt_codes):
                self.swallowed.add(code)
                return True
            return False
        if code in self.swallowed:
            if value == 0:
                self.swallowed.discard(code)
            return True
        return False

    # ---- thread -----------------------------------------------------------------------

    def run(self):
        panicked = False
        try:
            self._open()
            self.active = bool(self.nodes)
            self.ready.set()
            by_fd = {}
            for dev, ui in self.nodes:
                by_fd[dev.fd] = ("dev", dev, ui)
                by_fd[ui.fd] = ("ui", dev, ui)
            while self.nodes and not self.stop_event.is_set():
                timeout = TICK_SECONDS if self.motion and self._moving() else 0.25
                macro_wait = self._macro_wait()
                if macro_wait is not None:
                    timeout = min(timeout, macro_wait)
                readable, _, _ = select.select(list(by_fd), [], [], timeout)
                for fd in readable:
                    kind, dev, ui = by_fd[fd]
                    if kind == "dev":
                        for ev in dev.read():
                            for tap in tuple(self.taps):
                                tap(dev.path, ev)
                            self._handle(dev, ui, ev)
                    else:
                        try:
                            for ev in ui.read():
                                if ev.type == ecodes.EV_LED:
                                    dev.set_led(ev.code, ev.value)
                                elif ev.type == ecodes.EV_UINPUT:
                                    self._ff_request(dev, ui, ev)
                                elif ev.type == ecodes.EV_FF:
                                    self._ff_play(dev, ev)
                        except BlockingIOError:
                            pass
                if self.motion:
                    self._tick()
                if self.players:
                    self._run_macros()
        except _Panic:
            panicked = True
            logger.warning("Panic combo pressed - switching all remapping off")
        except OSError as e:
            if e.errno == errno.ENODEV:
                self.error = "Device disconnected"
            elif e.errno == errno.EBUSY:
                self.error = "Another program has grabbed this device"
            elif e.errno in (errno.EACCES, errno.EPERM):
                self.error = (
                    "No permission to read the device or /dev/uinput (join the 'input' group)"
                )
            else:
                self.error = str(e)
            logger.warning("Remap %s stopped: %s", self.key, self.error)
        except LookupError as e:
            self.error = str(e)
        except Exception as e:  # keep the device usable whatever went wrong
            self.error = f"Remapper error: {e}"
            logger.exception("Remap %s crashed", self.key)
        finally:
            self._close()
            self.active = False
            self.ready.set()
        if panicked:
            self.on_panic()

    def _close(self):
        try:
            for key in list(self.players):
                self._stop_macro(key)
            for source in list(self.held):
                self._release(source)
            for code, ui in self.passed.items():
                ui.write(ecodes.EV_KEY, code, 0)
                ui.syn()
        except OSError:
            pass
        self.passed = {}
        for dev, ui in self.nodes:
            self._ff_clear(dev)
            for action in (dev.ungrab, ui.close, dev.close):
                try:
                    action()
                except OSError:
                    pass
        self.nodes = []
        if self.kbm is not None:
            try:
                self.kbm.close()
            except OSError:
                pass
            self.kbm = None
        if self.usb is not None:
            self._first_again(self.usb)
            self.usb = None

    def _first_again(self, usb):
        """Reconnect a controller whose copy, now gone, was ahead of it: Steam and games would
        go on counting it as the second one."""
        if not usb.movable():  # unplugged, say
            return
        try:
            usb.leave()
            try:
                time.sleep(GONE_SECONDS)
            finally:
                usb.come_back()
            usb.wait_back(evdev.InputDevice).close()
        except (OSError, LookupError) as e:
            logger.warning("Remap %s: reconnecting the controller failed: %s", self.key, e)

    def stop(self, wait=True):
        self.stop_event.set()
        if wait and self.is_alive() and threading.current_thread() is not self:
            self.join(timeout=2)


class _Panic(Exception):
    pass


def axis_position(info, value, trigger):
    """Where an axis is: -1..1 from centre for sticks and the d-pad, 0..1 for triggers."""
    if trigger:
        span = info.max - info.min
        return (value - info.min) / span if span else 0.0
    half = (info.max - info.min) / 2
    return (value - (info.max + info.min) / 2) / half if half else 0.0


class _Presses:
    """The controls pressed while detect_press listens, named as parse_source names them, from
    a device's raw events."""

    def __init__(self):
        self.presses = []  # in the order they were pressed
        self.held = set()
        self.first_at = None
        self.last_at = None
        self.axes = {}  # node path -> {axis code: (logical name, AbsInfo, is a trigger)}
        self.wheels = {ecodes.ecodes[w]: w for w in WHEELS}

    def watch_axes(self, dev):
        """A controller's axes count as pressed once pushed past half way, as when remapping."""
        caps = dev.capabilities(absinfo=True)
        axes = dict(caps.get(ecodes.EV_ABS, []))
        if ecodes.BTN_GAMEPAD not in caps.get(ecodes.EV_KEY, []) or not axes:
            return
        layout = axis_layout(set(axes))
        triggers = {layout[n] for n in TRIGGERS}
        self.axes[dev.path] = {
            code: (name, axes[code], code in triggers)
            for name, code in layout.items()
            if code in axes
        }

    def _add(self, source, now):
        if len(self.presses) < DETECT_MAX_PRESSES:
            self.presses.append(source)
        if self.first_at is None:
            self.first_at = now
        self.last_at = now

    def _down(self, source, now):
        if source not in self.held:
            self.held.add(source)
            self._add(source, now)

    def _up(self, source, now):
        if source in self.held:
            self.held.discard(source)
            self.last_at = now

    def feed(self, path, ev, now):
        if ev.type == ecodes.EV_KEY and ev.value in (0, 1):  # 2 is a key repeating
            name = key_name(ev.code)
            if not name or name in DETECT_IGNORED:
                return
            (self._down if ev.value else self._up)(name, now)
        elif ev.type == ecodes.EV_REL and ev.value and ev.code in self.wheels:
            source = self.wheels[ev.code] + ("+" if ev.value > 0 else "-")
            if self.presses[-1:] != [source]:  # a held tilt repeats; count it once
                self._add(source, now)
            self.last_at = now
        elif ev.type == ecodes.EV_ABS and ev.code in self.axes.get(path, {}):
            name, info, trigger = self.axes[path][ev.code]
            position = axis_position(info, ev.value, trigger)
            press_at, release_at = (
                (TRIGGER_PRESS_AT, TRIGGER_RELEASE_AT) if trigger else (PRESS_AT, RELEASE_AT)
            )
            for sign, suffix in ((1, "+"), (-1, "-")):
                source = name + suffix
                if source in self.held and position * sign <= release_at:
                    self._up(source, now)
                elif source not in self.held and position * sign > press_at:
                    self._down(source, now)

    def ends_at(self, deadline):
        """When to stop listening: at the deadline if nothing was pressed; else once nothing has
        been held for a moment, so a combo or a macro the device plays is heard whole."""
        if self.first_at is None:
            return deadline
        end = self.first_at + DETECT_FOLLOW_SECONDS
        if not self.held:
            end = min(end, self.last_at + DETECT_QUIET_SECONDS)
        return end

    def result(self):
        # Ctrl + V is bound by V: the first press that isn't a modifier, if there is one.
        main = [s for s in self.presses if s not in MODIFIER_KEYS] or self.presses
        return {"code": main[0] if main else None, "presses": list(self.presses)}


def detect_press(paths, seconds=DETECT_SECONDS, session=None):
    """Find out what a device's control really sends: listen to the device's event nodes
    (paths) until a control is pressed, or for `seconds`. Read-only: nothing is grabbed and
    nothing is sent to the device. A node that session (the device's running remap) has grabbed
    sends nothing to other readers, so its events are heard through the session instead.

    Returns {"code": what to key the control's binding by, None if nothing was pressed;
    "presses": every control pressed, in order: more than one for a combo, or a macro stored on
    the device}. LookupError if no node can be opened, PermissionError if none may be read."""
    seconds = min(max(float(seconds), 0.1), DETECT_MAX_SECONDS)
    watch = _Presses()
    devs, denied = [], False
    for path in paths:
        try:
            dev = evdev.InputDevice(path)
        except PermissionError:
            denied = True
            continue
        except OSError:
            continue
        devs.append(dev)
        try:
            watch.watch_axes(dev)
        except OSError:
            pass
    if not devs:
        if denied:
            raise PermissionError("No permission to read the device (join the 'input' group)")
        raise LookupError("Device is not connected")

    heard = collections.deque()  # (node path, event) from the session's thread

    def tap(path, ev):
        heard.append((path, ev))

    if session is not None:
        session.taps.append(tap)
    by_fd = {dev.fd: dev for dev in devs}
    deadline = time.monotonic() + seconds
    try:
        while by_fd or session is not None:
            now = time.monotonic()
            end = watch.ends_at(deadline)
            if now >= end:
                break
            wait = end - now if session is None else min(end - now, DETECT_POLL_SECONDS)
            readable, _, _ = select.select(list(by_fd), [], [], wait)
            now = time.monotonic()
            for fd in readable:
                dev = by_fd[fd]
                try:
                    for ev in dev.read():
                        watch.feed(dev.path, ev, now)
                except BlockingIOError:
                    pass
                except OSError:  # unplugged
                    del by_fd[fd]
            while heard:
                watch.feed(*heard.popleft(), now)
    finally:
        if session is not None and tap in session.taps:
            session.taps.remove(tap)
        for dev in devs:
            try:
                dev.close()
            except OSError:
                pass
    return watch.result()


def _is_usb_id(value):
    return isinstance(value, str) and bool(USB_ID.match(value))


class RemapManager:
    """Keeps one Session per enabled device in step with the saved configuration.

    discover, if given, returns [(remap key, "vvvv:pppp")] for the connected Razer devices
    (from OpenRazer). It is asked when a Razer device's remap can't find the device and a
    Razer USB ID it hasn't seen is connected: the same mouse over its dongle, say.
    """

    def __init__(self, path=CONFIG_PATH, macros=None, discover=None, actions=None):
        self.path = Path(path)
        self.macro_store = macros  # MacroStore
        self.discover = discover
        # actions(key, name) does a device action (see DEVICE_ACTIONS) for a press on key's
        # device; it may raise LookupError or ValueError when it can't.
        self.actions = actions
        self.action_queue = queue.Queue(ACTION_QUEUE)
        self.action_thread = None
        self.action_lock = threading.Lock()  # not self.lock: sessions call run_action
        self.lock = threading.RLock()
        # ids: Razer model key -> {"vvvv:pppp"}; on: the switch for all remapping (set_on).
        self.configs, self.ids, self.on = self._load()
        self.unresolved = {}  # Razer USB ID discover didn't name -> (misses, ask again at)
        self.discover_at = 0.0
        self.sessions = {}
        self.errors = {}
        self.retry_at = {}
        self.missing = {}
        self._stop = threading.Event()
        self._thread = None

    # ---- persistence -------------------------------------------------------------------

    def _load(self):
        try:
            data = json.loads(self.path.read_text())
            devices = data.get("devices", {})
            configs = {}
            for k, v in devices.items():
                configs[k] = {
                    "enabled": bool(v.get("enabled")),
                    "bindings": dict(v.get("bindings", {})),
                }
                sends = {c: s for c, s in (v.get("sends") or {}).items() if _sendable(c, s)}
                if sends:
                    configs[k]["sends"] = sends
                if v.get("game_mode") is not None:
                    try:
                        configs[k]["game_mode"] = check_game_mode(v["game_mode"])
                    except ValueError as e:
                        logger.warning("Ignoring the Game mode of %s: %s", k, e)
        except FileNotFoundError:
            return {}, {}, True
        except Exception as e:
            logger.warning("Ignoring unreadable %s: %s", self.path, e)
            return {}, {}, True
        ids = {}
        for key, values in (data.get("ids") or {}).items():
            if input_devices.is_razer_key(key) and isinstance(values, list):
                ids[key] = {v.lower() for v in values if _is_usb_id(v)}
        return configs, ids, data.get("on") is not False  # not there: saved by an older version

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        data = {
            "version": 1,
            "on": self.on,
            "devices": self.configs,
            "ids": {k: sorted(v) for k, v in sorted(self.ids.items()) if v},
        }
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(self.path)

    def learn(self, key, usb_id):
        """Note that a Razer model is connected with this USB ID ("vvvv:pppp"), so its remap
        covers that connection from now on. A remap saved under the USB ID, as older versions
        did, moves to the model. Returns whether anything changed."""
        if not input_devices.is_razer_key(key) or not _is_usb_id(usb_id):
            return False
        usb_id = usb_id.lower()
        if usb_id in self.ids.get(key, ()) and usb_id not in self.configs:
            return False  # nothing new: the usual case, without waiting for the lock
        with self.lock:
            self.ids.setdefault(key, set()).add(usb_id)
            self.unresolved.pop(usb_id, None)
            old = self.configs.pop(usb_id, None)
            current = self.configs.get(key)
            if old is not None and (
                current is None
                or not (current["bindings"] or current["enabled"] or current.get("game_mode"))
            ):
                self.configs[key] = old
                self.retry_at.pop(key, None)
            self._save()
        return True

    def _discover(self, key):
        """Learn the USB IDs of the connected Razer devices when key's device can't be found
        and a Razer device not seen before is connected. Returns whether anything changed."""
        razer = input_devices.is_razer_key(key) or key.startswith(
            f"{input_devices.RAZER_VENDOR:04x}:"
        )
        now = time.monotonic()
        if self.discover is None or not razer or now < self.discover_at:
            return False
        waiting = {i for i, (_, at) in self.unresolved.items() if now < at}
        seen = set().union(*self.ids.values()) | waiting
        unseen = {
            input_devices.vid_pid(*ids)
            for ids in input_devices.present_ids()
            if ids[0] == input_devices.RAZER_VENDOR
        } - seen
        if not unseen:
            return False
        self.discover_at = now + DISCOVER_SECONDS
        try:
            found = self.discover()
        except Exception as e:
            logger.info("Couldn't ask OpenRazer which devices are connected: %s", e)
            return False
        changed = False
        for model, usb_id in found:
            changed |= self.learn(model, usb_id)
        for usb_id in unseen - set().union(*self.ids.values()):
            misses = self.unresolved.get(usb_id, (0, 0))[0] + 1
            wait = UNRESOLVED_SECONDS if misses >= UNRESOLVED_AFTER else DISCOVER_SECONDS
            self.unresolved[usb_id] = (misses, now + wait)
        return changed

    # ---- lifecycle ---------------------------------------------------------------------

    def start(self):
        if not input_devices.available() or self._thread:
            return
        self._thread = threading.Thread(
            target=self._supervise, name="remap-supervisor", daemon=True
        )
        self._thread.start()

    def shutdown(self):
        self._stop.set()
        with self.lock:
            for session in self.sessions.values():
                session.stop()
            self.sessions.clear()
        with self.action_lock:
            if self.action_thread is not None:
                # Actions still waiting are dropped; one being done is let finish.
                try:
                    while True:
                        self.action_queue.get_nowait()
                except queue.Empty:
                    pass
                self.action_queue.put_nowait(None)
                self.action_thread = None

    # ---- device actions ----------------------------------------------------------------

    def run_action(self, key, name):
        """Queue a device action (from a session's thread: it must not wait for the device)."""
        if self.actions is None:
            return
        with self.action_lock:
            if self.action_thread is None:
                self.action_thread = threading.Thread(
                    target=self._do_actions, name="remap-actions", daemon=True
                )
                self.action_thread.start()
        try:
            self.action_queue.put_nowait((key, name))
        except queue.Full:
            logger.warning("Too many device actions waiting: %s on %s dropped", name, key)

    def _do_actions(self):
        while True:
            item = self.action_queue.get()
            if item is None:
                return
            key, name = item
            try:
                done = self.actions(key, name)
                logger.info("%s (%s): %s", name, key, done or "done")
            except (LookupError, ValueError, RuntimeError) as e:
                logger.warning("%s (%s) not done: %s", name, key, e)
            except Exception:
                logger.exception("%s (%s) failed", name, key)

    def _supervise(self):
        while not self._stop.wait(SUPERVISE_SECONDS):
            try:
                with self.lock:
                    macros = self._macros()
                    for key in set(self.configs) | set(self.sessions):
                        self._reconcile(key, macros=macros)
            except Exception:
                logger.exception("Remap supervisor error")

    def _macros(self):
        return self.macro_store.snapshot() if self.macro_store is not None else {}

    @staticmethod
    def _applicable(bindings, macros):
        return {
            s: b for s, b in bindings.items() if parse_source(s) and resolve(b, macros) is not None
        }

    @staticmethod
    def _used_macros(bindings, macros):
        ids = {b[len(MACRO_PREFIX) :] for b in bindings.values() if b.startswith(MACRO_PREFIX)}
        return {i: macros[i] for i in ids if i in macros}

    def _wants(self, key, macros):
        """What key's device should be doing now: (its bindings, the macros they use, what Game
        mode blocks), all empty while remapping is switched off."""
        config = self.configs.get(key)
        if config is None or not self.on:
            return {}, {}, ()
        wanted = self._applicable(config["bindings"], macros) if config["enabled"] else {}
        return wanted, self._used_macros(wanted, macros), game_mode_block(config)

    def _reconcile(self, key, now=False, macros=None):
        if macros is None:
            macros = self._macros()
        wanted, used, block = self._wants(key, macros)
        session = self.sessions.get(key)
        if session and (
            not session.is_alive()
            or session.bindings != wanted
            or session.macros != used
            or session.block != block
        ):
            ended_by_itself = not session.is_alive()
            session.stop()
            if session.error:
                self.errors[key] = session.error
            if ended_by_itself and session.error != "Device disconnected":
                self.retry_at[key] = time.monotonic() + RETRY_SECONDS
            self.missing[key] = session.missing
            del self.sessions[key]
            session = None
        if session or not (wanted or block):
            if not (wanted or block):
                self.errors.pop(key, None)
            return
        if not now and time.monotonic() < self.retry_at.get(key, 0):
            return
        if not input_devices.node_paths(key, self.ids.get(key, ())) and not (
            self._discover(key)
            and key in self.configs  # else it moved to its model's key
            and input_devices.node_paths(key, self.ids.get(key, ()))
        ):
            if key in self.configs:
                self.errors[key] = "Device is not connected"
            return
        self.errors.pop(key, None)
        session = Session(
            key, wanted, used, self._panic, self.ids.get(key, ()), self.run_action, block=block
        )
        self.sessions[key] = session
        session.start()
        if now:
            session.ready.wait(RELEASE_WAIT_SECONDS + 2)
            self.missing[key] = session.missing
            if session.error:
                self.errors[key] = session.error

    def refresh(self):
        """Restart the remaps whose macros changed, so edits take effect straight away."""
        with self.lock:
            macros = self._macros()
            for key in set(self.configs) | set(self.sessions):
                self._reconcile(key, now=True, macros=macros)

    def _panic(self):
        with self.lock:
            self.on = False
            # Let go first: a settings file that can't be saved mustn't hold a keyboard.
            for session in self.sessions.values():
                session.stop(wait=False)
            self._save()

    # ---- API ---------------------------------------------------------------------------

    def overview(self):
        """The switch for all remapping, and the devices it holds: "remapped" are the keys of
        those set up to be remapped, "active" of those being remapped now."""
        with self.lock:
            macros = self._macros()
            return {
                "available": input_devices.available(),
                "on": self.on,
                "remapped": sorted(
                    key
                    for key, config in self.configs.items()
                    if game_mode_block(config)
                    or (config["enabled"] and self._applicable(config["bindings"], macros))
                ),
                "active": sorted(key for key, s in self.sessions.items() if s.active),
            }

    def set_on(self, on):
        """Switch all remapping on or off, Game mode included. Each device's own settings stay
        as they are. It is done even if it can't be saved (OSError)."""
        with self.lock:
            self.on = bool(on)
            self.retry_at.clear()
            macros = self._macros()
            for key in set(self.configs) | set(self.sessions):
                self._reconcile(key, now=True, macros=macros)
            self._save()
        return self.overview()

    def state(self, key):
        with self.lock:
            config = self.configs.get(key, {"enabled": False, "bindings": {}})
            session = self.sessions.get(key)
            not_applied = {}
            macros = self._macros()
            for source, binding in config["bindings"].items():
                if not parse_source(source):
                    not_applied[source] = "Unknown control"
                elif resolve(binding, macros) is None and binding != PASSTHROUGH:
                    not_applied[source] = why_unsent(binding)
            missing = session.missing if session else self.missing.get(key, {})
            for source, reason in missing.items():
                not_applied.setdefault(source, reason)
            return {
                "remap_id": key,
                "available": input_devices.available(),
                "enabled": config["enabled"],
                "bindings": config["bindings"],
                "sends": dict(config.get("sends", {})),
                "game_mode": dict(config.get("game_mode") or game_mode_off()),
                "active": bool(session and session.active),
                "in_front": session.in_front if session and session.active else None,
                "error": (session.error if session else None) or self.errors.get(key),
                "not_applied": not_applied,
            }

    def update(self, key, enabled, bindings, sends=None):
        """Save and apply a device's remap. sends: the codes its controls really send (see
        detect_press), or None to keep the saved ones. ValueError on a bad key or sends."""
        input_devices.check_key(key)
        clean = {
            str(s): str(b) for s, b in bindings.items() if isinstance(b, str) and b != PASSTHROUGH
        }
        sends = None if sends is None else clean_sends(sends)
        with self.lock:
            old = self.configs.get(key, {})
            if sends is None:
                sends = old.get("sends", {})
            self.configs[key] = {"enabled": bool(enabled), "bindings": clean}
            if sends:
                self.configs[key]["sends"] = sends
            if old.get("game_mode"):
                self.configs[key]["game_mode"] = old["game_mode"]
            self._save()
            self.retry_at.pop(key, None)
            self._reconcile(key, now=True)
        return self.state(key)

    def set_game_mode(self, key, game_mode):
        """Save and apply a keyboard's Game mode ({"enabled", "block"}), apart from its
        bindings: it runs whether remapping is on or not. ValueError on a bad key or value."""
        input_devices.check_key(key)
        game_mode = check_game_mode(game_mode)
        with self.lock:
            config = self.configs.setdefault(key, {"enabled": False, "bindings": {}})
            config["game_mode"] = game_mode
            self._save()
            self.retry_at.pop(key, None)
            self._reconcile(key, now=True)
        return self.state(key)

    def detect(self, key, seconds=DETECT_SECONDS):
        """What a control of key's device really sends, when it is pressed within `seconds`:
        see detect_press. Read-only. LookupError if the device isn't connected."""
        input_devices.check_key(key)
        with self.lock:
            ids = self.ids.get(key, ())
            session = self.sessions.get(key)
        paths = input_devices.node_paths(key, ids)
        if not paths:
            raise LookupError("Device is not connected")
        if session is not None and not session.is_alive():
            session = None
        return detect_press(paths, seconds, session)
