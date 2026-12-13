"""Per-key colours: checking frames, remembering them, and the OpenRazer service drawing them
again after a device is plugged in again or the daemon restarts.

The service is loaded with small stand-ins for the OpenRazer client and D-Bus, so these tests
need neither, and they never reach a real device.
"""

import importlib
import sys
import types

import pytest

from backend.src.frames import FrameStore, check_frame, to_rgb

GREEN, RED, OFF = "#44d62c", "#ff0000", "#000000"


def frame_of(rows, cols, colour=GREEN):
    return [[colour] * cols for _ in range(rows)]


# ---- checking ------------------------------------------------------------------------------


def test_a_frame_is_checked_and_its_colours_written_the_same_way():
    assert check_frame([["#ABCDEF", "123456"]], 1, 2) == [["#abcdef", "#123456"]]
    assert to_rgb("#44d62c") == (0x44, 0xD6, 0x2C)


@pytest.mark.parametrize(
    "frame, message",
    [
        ([[GREEN, GREEN]], "has 2 rows of 2 colours"),  # a row missing
        ([[GREEN], [GREEN, GREEN]], "has 2 rows of 2 colours"),  # a short row
        ("#44d62c", "has 2 rows of 2 colours"),
        ([[GREEN, "green"], [GREEN, GREEN]], "'green' isn't a colour"),
        ([[GREEN, None], [GREEN, GREEN]], "None isn't a colour"),
    ],
)
def test_a_frame_that_does_not_fit_is_refused(frame, message):
    with pytest.raises(ValueError, match=message):
        check_frame(frame, 2, 2)


# ---- remembering ---------------------------------------------------------------------------

LOOK = ["static", [68, 214, 44], 2, 1]
MARKER = {"daemon": ":1.5", "hid": ["0003:1532:022B.0001"]}


def test_a_remembered_frame_is_showing_until_the_device_changes(tmp_path):
    store = FrameStore(tmp_path / "frames.json")
    assert store.check("pad", LOOK, MARKER) is None
    store.remember("pad", frame_of(1, 2), LOOK, MARKER)
    assert store.check("pad", LOOK, MARKER) == "showing"

    # Plugged in again: the daemon put the old effect back, so the frame is to be drawn again.
    replugged = {"daemon": ":1.5", "hid": ["0003:1532:022B.0004"]}
    assert store.check("pad", LOOK, replugged) == "lost"
    store.moved_on("pad", replugged)
    assert store.check("pad", LOOK, replugged) == "showing"

    # Another app set an effect: the frame is gone for good.
    assert store.check("pad", ["spectrum", [], 2, 1], replugged) is None
    assert store.serials() == []


def test_frames_are_kept_across_restarts(tmp_path):
    path = tmp_path / "frames.json"
    FrameStore(path).remember("pad", frame_of(1, 2), LOOK, MARKER)
    again = FrameStore(path)
    assert again.get("pad")["frame"] == frame_of(1, 2)
    assert again.check("pad", LOOK, MARKER) == "showing"

    path.write_text("{not json")
    assert FrameStore(path).serials() == []


# ---- the OpenRazer service, with stand-ins for the daemon -----------------------------------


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

    def has(self, capability):
        if capability == "lighting_profile_led_red":
            return self.type == "keypad"
        return capability == "lighting_led_matrix" and self.fx.advanced is not None


class Daemon:
    """What the fake daemon and system show: its D-Bus name, the devices and their HID names."""

    def __init__(self):
        self.owner = ":1.5"
        self.devices = [
            FakeDevice("PAD", "Razer Tartarus V2", 0x022B, (4, 6)),
            FakeDevice("MOUSE", "Razer Viper", 0x007C, None),
        ]
        self.hid = {0x022B: ["0001", "0002"], 0x007C: ["0005"]}
        self.connects = 0


@pytest.fixture
def service(tmp_path, monkeypatch):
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

    client = types.ModuleType("openrazer.client")
    client.DaemonNotFound = DaemonNotFound
    client.DeviceManager = DeviceManager
    client.constants = types.SimpleNamespace(WAVE_LEFT=2, WAVE_RIGHT=1)
    package = types.ModuleType("openrazer")
    package.client = client
    monkeypatch.setitem(sys.modules, "openrazer", package)
    monkeypatch.setitem(sys.modules, "openrazer.client", client)
    monkeypatch.setitem(sys.modules, "dbus", types.SimpleNamespace(SessionBus=SessionBus))
    monkeypatch.delitem(sys.modules, "backend.src.openrazer_service", raising=False)
    module = importlib.import_module("backend.src.openrazer_service")

    def hid_names(pattern):
        pid = int(pattern.split(":")[2].split(".")[0], 16)
        return [f"/sys/bus/hid/devices/0003:1532:{pid:04X}.{n}" for n in daemon.hid.get(pid, [])]

    monkeypatch.setattr(module.glob, "glob", hid_names)
    svc = module.OpenRazerService(frames=FrameStore(tmp_path / "frames.json"))
    yield svc, daemon
    sys.modules.pop("backend.src.openrazer_service", None)


def pad(daemon):
    return daemon.devices[0]


def test_the_matrix_size_is_listed(service):
    svc, _ = service
    sizes = {d["id"]: d["capabilities"]["matrix"] for d in svc.get_devices()}
    assert sizes == {"PAD": [4, 6], "MOUSE": None}


def test_the_profile_lights_are_read(service):
    svc, _ = service
    assert svc.get_device_state("PAD")["profile_leds"] == {
        "red": False,
        "green": False,
        "blue": True,
    }
    assert "profile_leds" not in svc.get_device_state("MOUSE")


def test_a_frame_is_drawn_and_read_back(service):
    svc, daemon = service
    frame = frame_of(4, 6)
    frame[0][0] = RED
    assert svc.set_frame("PAD", frame)
    drawn = pad(daemon).fx.advanced.drawn
    assert len(drawn) == 1 and drawn[0][(0, 0)] == (255, 0, 0) and drawn[0][(3, 5)] == (68, 214, 44)
    assert svc.get_lighting("PAD")["matrix"] == {"effect": "custom", "frame": frame}


def test_frames_that_do_not_fit_are_refused(service):
    svc, _ = service
    with pytest.raises(ValueError, match="no per-key lighting"):
        svc.set_frame("MOUSE", [[GREEN]])
    with pytest.raises(ValueError, match="4 rows of 6 colours"):
        svc.set_frame("PAD", frame_of(1, 6))
    with pytest.raises(LookupError):
        svc.set_frame("NOPE", frame_of(4, 6))


def test_an_effect_replaces_the_frame(service):
    svc, _ = service
    svc.set_frame("PAD", frame_of(4, 6))
    svc.set_lighting("PAD", "matrix", "spectrum", GREEN, 2, "right")
    assert svc.get_lighting("PAD")["matrix"]["effect"] == "spectrum"
    assert svc.frames.serials() == []


def test_another_app_changing_the_effect_ends_the_frame(service):
    svc, daemon = service
    svc.set_frame("PAD", frame_of(4, 6))
    pad(daemon).fx.effect = "wave"  # set by another app
    assert svc.get_lighting("PAD")["matrix"]["effect"] != "custom"
    assert svc.restore_frames() == []
    assert len(pad(daemon).fx.advanced.drawn) == 1


def test_a_frame_is_drawn_again_after_the_device_is_plugged_in_again(service):
    svc, daemon = service
    svc.set_frame("PAD", frame_of(4, 6, RED))
    assert svc.restore_frames() == []  # still showing: nothing to do

    daemon.hid[0x022B] = []  # unplugged
    assert svc.restore_frames() == []
    daemon.hid[0x022B] = ["0007", "0008"]  # back, showing the daemon's old effect
    assert svc.get_lighting("PAD")["matrix"]["effect"] == "static"

    assert svc.restore_frames() == ["PAD"]
    assert len(pad(daemon).fx.advanced.drawn) == 2
    assert svc.get_lighting("PAD")["matrix"] == {"effect": "custom", "frame": frame_of(4, 6, RED)}
    assert svc.restore_frames() == []


def test_a_frame_is_drawn_again_after_the_daemon_restarts(service):
    svc, daemon = service
    svc.set_frame("PAD", frame_of(4, 6))
    connects = daemon.connects
    daemon.owner = ":1.42"
    assert svc.restore_frames() == ["PAD"]
    assert daemon.connects == connects + 1  # reconnected to the new daemon first


def test_a_frame_is_kept_while_the_daemon_cannot_be_read(service, monkeypatch):
    svc, daemon = service
    svc.set_frame("PAD", frame_of(4, 6))
    monkeypatch.setattr(type(svc), "_look", lambda self, device: [None, [], None, None])
    assert "custom" not in str(svc.get_lighting("PAD"))
    assert svc.restore_frames() == []
    assert svc.frames.serials() == ["PAD"]
