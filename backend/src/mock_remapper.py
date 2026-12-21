"""The remapper of forced mock mode (RAZERCTRL_MOCK=1).

It answers like the real one (remapper.RemapManager): bindings are checked, saved and reported
as applied or not, with the same reasons, so Customize, Detect and the bindings part of profiles
can be tried without hardware. But it never opens, grabs or sends to an input device, and keeps
the bindings in memory, like the mock devices' own settings: this computer's keyboards, mice
and saved remaps (remaps.json) are left alone.
"""

import os

from . import input_devices
from .remapper import DETECT_MAX_SECONDS, DETECT_SECONDS, RemapManager, game_mode_block


class MockSession:
    """Stands in for a running remap (remapper.Session): it applies its bindings at once."""

    def __init__(self, bindings, macros, block=()):
        self.bindings = bindings
        self.macros = macros
        self.block = block
        self.active = True
        self.error = None
        self.missing = {}  # bound controls the device doesn't send: none, on a mock device

    def is_alive(self):
        return self.active

    def stop(self, wait=True):
        self.active = False


class MockRemapManager(RemapManager):
    """connected, if given, returns the remap keys of the connected mock devices: the others
    can't be remapped or listened to, as with the real remapper."""

    def __init__(self, macros=None, connected=None):
        self.connected = connected
        super().__init__(path=os.devnull, macros=macros)

    def _load(self):
        return {}, {}

    def _save(self):
        pass

    def start(self):
        pass  # a mock session never ends by itself, so there's nothing to watch

    def _is_connected(self, key):
        return self.connected is None or key in self.connected()

    def _reconcile(self, key, now=False, macros=None):
        if macros is None:
            macros = self._macros()
        config = self.configs.get(key, {"enabled": False, "bindings": {}})
        wanted = self._applicable(config["bindings"], macros) if config["enabled"] else {}
        used = self._used_macros(wanted, macros)
        block = game_mode_block(config)
        session = self.sessions.get(key)
        if (
            session
            and session.bindings == wanted
            and session.macros == used
            and session.block == block
        ):
            return
        if session:
            session.stop()
            del self.sessions[key]
        if not (wanted or block):
            self.errors.pop(key, None)
        elif not self._is_connected(key):
            self.errors[key] = "Device is not connected"
        else:
            self.errors.pop(key, None)
            self.sessions[key] = MockSession(wanted, used, block)

    def state(self, key):
        return {**super().state(key), "mock": True}

    def detect(self, key, seconds=DETECT_SECONDS):
        """Nobody can press a mock device's controls: wait as the real detect does, then
        report that nothing was pressed. LookupError if the device isn't connected."""
        input_devices.check_key(key)
        if not self._is_connected(key):
            raise LookupError("Device is not connected")
        self._stop.wait(min(max(float(seconds), 0.1), DETECT_MAX_SECONDS))
        return {"code": None, "presses": []}
