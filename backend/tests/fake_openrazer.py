"""Small stand-ins for the OpenRazer client, its daemon and D-Bus, so the OpenRazer service can be
tested without them, and without reaching a real device. The `razer` fixture (conftest.py) loads
the service with them.
"""

import importlib
import sys
import types

from backend.src.frames import FrameStore

# What a wireless mouse reports for its battery and power settings.
POWER = (
    "battery",
    "get_idle_time",
    "set_idle_time",
    "get_low_battery_threshold",
    "set_low_battery_threshold",
)


class FakeFrame:
    def __init__(self, rows, cols):
        self.cells = {}

    def __setitem__(self, key, rgb):
        self.cells[key] = tuple(rgb)


class FakeAdvanced:
    def __init__(self, rows, cols):
        self.rows, self.cols = rows, cols
        self.matrix = FakeFrame(rows, cols)
        self.drawn = []

    def draw(self):
        self.drawn.append(dict(self.matrix.cells))


class FakeFx:
    """The main LEDs as the daemon reports them. Drawing a frame doesn't change what it reports,
    as with the real daemon."""

    def __init__(self, matrix):
        self.effect, self.colors, self.speed, self.wave_dir = "static", bytes([68, 214, 44]), 2, 1
        self.advanced = FakeAdvanced(*matrix) if matrix else None
        self.misc = None

    def has(self, method):
        return method in ("static", "spectrum", "none")

    def static(self, r, g, b):
        self.effect, self.colors = "static", bytes([r, g, b])
        return True

    def spectrum(self):
        self.effect = "spectrum"
        return True

    def none(self):
        self.effect = "none"
        return True


class FakeDevice:
    def __init__(self, serial, name, pid, matrix):
        self.serial, self.name, self._vid, self._pid = serial, name, 0x1532, pid
        self.type = "keypad" if matrix else "mouse"
        self.firmware_version = "v1.0"
        self.fx = FakeFx(matrix)
        # The Tartarus's profile lights: only the blue one on.
        self.profile_led_red, self.profile_led_green, self.profile_led_blue = False, False, True
        # A wireless mouse's battery and power settings, as the device keeps them.
        self.battery_level, self.is_charging = 80, False
        self.idle_time, self.low_battery_threshold = 120, 15
        self.scroll_smart_reel = False  # a mouse's free-spinning scroll wheel

    def has(self, capability):
        if capability == "lighting_profile_led_red":
            return self.type == "keypad"
        if capability in POWER or capability == "scroll_smart_reel":
            return self.type == "mouse"
        return capability == "lighting_led_matrix" and self.fx.advanced is not None

    def get_idle_time(self):
        return self.idle_time

    def set_idle_time(self, seconds):
        self.idle_time = seconds

    def get_low_battery_threshold(self):
        return self.low_battery_threshold

    def set_low_battery_threshold(self, percent):
        self.low_battery_threshold = percent


class Daemon:
    """What the fake daemon and system show: the session bus's ID, the daemon's name on it, the
    devices and their HID names."""

    def __init__(self):
        self.bus = "aaaa"
        self.owner = ":1.5"
        self.devices = [
            FakeDevice("PAD", "Razer Tartarus V2", 0x022B, (4, 6)),
            FakeDevice("MOUSE", "Razer Viper", 0x007C, None),
        ]
        self.hid = {0x022B: ["0001", "0002"], 0x007C: ["0005"]}
        self.connects = 0


def load_service(tmp_path, monkeypatch):
    """Load the OpenRazer service with stand-ins for the OpenRazer client and D-Bus, and yield
    it with the fake daemon behind it. For the `razer` fixture in conftest.py."""
    daemon = Daemon()

    class DaemonNotFound(Exception):
        pass

    class DeviceManager:
        def __init__(self):
            daemon.connects += 1
            self.devices = list(daemon.devices)

    class SessionBus:
        def get_name_owner(self, name):
            assert name == "org.razer"
            return daemon.owner

        def call_blocking(self, name, path, interface, method, signature, arguments):
            assert (name, path) == ("org.freedesktop.DBus", "/org/freedesktop/DBus")
            assert (interface, method) == ("org.freedesktop.DBus", "GetId")
            return daemon.bus

    client = types.ModuleType("openrazer.client")
    client.DaemonNotFound = DaemonNotFound
    client.DeviceManager = DeviceManager
    client.constants = types.SimpleNamespace(WAVE_LEFT=2, WAVE_RIGHT=1)
    package = types.ModuleType("openrazer")
    package.client = client
    monkeypatch.setitem(sys.modules, "openrazer", package)
    monkeypatch.setitem(sys.modules, "openrazer.client", client)
    monkeypatch.setitem(sys.modules, "dbus", types.SimpleNamespace(SessionBus=SessionBus))
    monkeypatch.delitem(sys.modules, "backend.src.engine.drivers.openrazer_service", raising=False)
    module = importlib.import_module("backend.src.engine.drivers.openrazer_service")

    def hid_names(pattern):
        pid = int(pattern.split(":")[2].split(".")[0], 16)
        return [f"/sys/bus/hid/devices/0003:1532:{pid:04X}.{n}" for n in daemon.hid.get(pid, [])]

    monkeypatch.setattr(module.glob, "glob", hid_names)
    svc = module.OpenRazerService(frames=FrameStore(tmp_path / "frames.json"))
    yield svc, daemon
    sys.modules.pop("backend.src.engine.drivers.openrazer_service", None)
