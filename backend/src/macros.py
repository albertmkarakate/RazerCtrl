"""Saved macros: key presses, releases and pauses, played by the remapper.

A macro is played only when a physical control bound to it ("macro:<id>") is pressed on a
remapped device. There is deliberately no API to play one: a request can save or delete a
macro, never type with it.

Stored in ~/.config/razerctrl/macros.json as
{"version": 1, "macros": [{"id", "name", "repeat", "steps": [...]}]}, where a step is
{"key": "KEY_A", "down": true} or {"delay": 50} (milliseconds).
"""

import copy
import json
import logging
import os
import re
import secrets
import threading
from pathlib import Path

from .input_devices import ecodes

logger = logging.getLogger(__name__)

CONFIG_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "razerctrl" / "macros.json"
)
REPEAT_MODES = ("once", "while_held", "toggle")
MAX_MACROS = 100
MAX_STEPS = 1000
MAX_DELAY_MS = 60_000
MAX_NAME = 60
ID_PATTERN = re.compile(r"^[a-z0-9]{1,32}$")
KEY_PATTERN = re.compile(r"^KEY_[A-Z0-9_]+$")
# Mouse buttons a macro may press. Controller buttons are left out: a macro can run from any
# device, and only a controller's virtual pad can send those.
MOUSE_BUTTONS = ("BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA")


def valid_key(name):
    """Whether a macro can press this evdev key name."""
    if not isinstance(name, str) or not (KEY_PATTERN.match(name) or name in MOUSE_BUTTONS):
        return False
    if ecodes is None:  # python-evdev missing: the remapper can't run anyway
        return True
    return isinstance(ecodes.ecodes.get(name), int)


def clean_macro(data):
    """Validate a macro from the API; returns its stored form or raises ValueError."""
    if not isinstance(data, dict):
        raise ValueError("A macro must be an object")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Give the macro a name")
    name = name.strip()[:MAX_NAME]
    repeat = data.get("repeat", "once")
    if repeat not in REPEAT_MODES:
        raise ValueError(f"repeat must be one of: {', '.join(REPEAT_MODES)}")
    steps = data.get("steps")
    if not isinstance(steps, list):
        raise ValueError("steps must be a list")
    if len(steps) > MAX_STEPS:
        raise ValueError(f"A macro can have at most {MAX_STEPS} steps")
    clean = []
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"Step {i} must be an object")
        if "delay" in step:
            delay = step["delay"]
            if isinstance(delay, bool) or not isinstance(delay, (int, float)):
                raise ValueError(f"Step {i}: the pause must be a number of milliseconds")
            if not 0 <= delay <= MAX_DELAY_MS:
                raise ValueError(f"Step {i}: pauses can be 0 to {MAX_DELAY_MS} ms")
            clean.append({"delay": int(round(delay))})
        else:
            key, down = step.get("key"), step.get("down")
            if not valid_key(key):
                raise ValueError(f"Step {i}: {key!r} isn't a key a macro can press")
            if not isinstance(down, bool):
                raise ValueError(f"Step {i}: say whether the key goes down or up")
            clean.append({"key": key, "down": down})
    return {"name": name, "repeat": repeat, "steps": clean}


class MacroStore:
    def __init__(self, path=CONFIG_PATH):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.listeners = []
        self.macros = self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}
        except Exception as e:
            logger.warning("Ignoring unreadable %s: %s", self.path, e)
            return {}
        macros = {}
        for item in data.get("macros", []) if isinstance(data, dict) else []:
            try:
                macro_id = item.get("id")
                if isinstance(macro_id, str) and ID_PATTERN.match(macro_id):
                    macros[macro_id] = {"id": macro_id, **clean_macro(item)}
            except (ValueError, AttributeError) as e:
                logger.warning("Skipping a saved macro: %s", e)
        return macros

    def _commit(self, macros):
        """Write the macros to disk, then use them (a failed write changes nothing)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "macros": list(macros.values())}, indent=2))
        tmp.replace(self.path)
        self.macros = macros

    def _changed(self):
        for listener in self.listeners:
            try:
                listener()
            except Exception:
                logger.exception("Macro change listener failed")

    def list(self):
        with self.lock:
            return copy.deepcopy(list(self.macros.values()))

    def snapshot(self):
        """Every macro by id, for the remapper."""
        with self.lock:
            return copy.deepcopy(self.macros)

    def create(self, data):
        macro = clean_macro(data)
        with self.lock:
            if len(self.macros) >= MAX_MACROS:
                raise ValueError(f"You can save at most {MAX_MACROS} macros")
            macro_id = secrets.token_hex(4)
            while macro_id in self.macros:
                macro_id = secrets.token_hex(4)
            self._commit({**self.macros, macro_id: {"id": macro_id, **macro}})
            result = copy.deepcopy(self.macros[macro_id])
        self._changed()
        return result

    def update(self, macro_id, data):
        macro = clean_macro(data)
        with self.lock:
            if macro_id not in self.macros:
                raise KeyError(macro_id)
            self._commit({**self.macros, macro_id: {"id": macro_id, **macro}})
            result = copy.deepcopy(self.macros[macro_id])
        self._changed()
        return result

    def delete(self, macro_id):
        with self.lock:
            if macro_id not in self.macros:
                raise KeyError(macro_id)
            self._commit({k: v for k, v in self.macros.items() if k != macro_id})
        self._changed()
