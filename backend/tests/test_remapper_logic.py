"""Bindings, controls and saved remaps, without any device."""

import json
import threading

import pytest

pytest.importorskip("evdev")

from evdev import AbsInfo, InputEvent, ecodes as e  # noqa: E402

from backend.src import input_devices, remapper  # noqa: E402
from backend.src.remapper import axis_layout, parse_source, resolve  # noqa: E402


@pytest.mark.parametrize(
    "source, expected",
    [
        ("KEY_A", (e.EV_KEY, e.KEY_A, 0)),
        ("BTN_SOUTH", (e.EV_KEY, e.BTN_SOUTH, 0)),
        ("REL_WHEEL+", (e.EV_REL, e.REL_WHEEL, 1)),
        ("REL_HWHEEL-", (e.EV_REL, e.REL_HWHEEL, -1)),
        ("ABS_Z+", (e.EV_ABS, "ABS_Z", 1)),
        ("ABS_HAT0Y-", (e.EV_ABS, "ABS_HAT0Y", -1)),
        ("STICK_LEFT", ("stick", "STICK_LEFT", 0)),
    ],
)
def test_parse_source(source, expected):
    assert parse_source(source) == expected


@pytest.mark.parametrize(
    "source", ["KEY_NOPE", "REL_X+", "ABS_BRAKE+", "STICK_MIDDLE", "LED_CAPSL", "", None, 5]
)
def test_parse_source_rejects(source):
    assert parse_source(source) is None


def test_resolve_keys_and_combos():
    combo = resolve("key:KEY_LEFTCTRL+KEY_S")
    assert combo.hold == [e.KEY_LEFTCTRL, e.KEY_S]
    assert not combo.pad
    assert resolve("key:BTN_A").pad


def test_resolve_actions():
    assert resolve("Scroll Up").rel == (e.REL_WHEEL, 1)
    volume = resolve("Volume Up (+5)")
    assert volume.tap == [e.KEY_VOLUMEUP] and volume.count == 5
    assert resolve("Gamepad Button X").pad
    assert resolve("D-Pad Up").axes == [("ABS_HAT0Y", -1)]
    nothing = resolve("No Action")
    assert nothing.key_codes() == set() and nothing.rel is None and not nothing.axes


def test_resolve_stick_modes():
    assert resolve("Stick: Mouse Pointer").mode == "mouse"
    assert resolve("Stick: WASD Keys").mode == ("KEY_W", "KEY_A", "KEY_S", "KEY_D")


@pytest.mark.parametrize(
    "binding",
    [
        "Passthrough",
        "key:",
        "key:KEY_A+LED_CAPSL",
        "key:KEY_NOPE",
        "Launch App",
        "macro:gone",
        None,
    ],
)
def test_resolve_unsendable(binding):
    assert resolve(binding) is None


def test_resolve_macro():
    macro = {
        "repeat": "toggle",
        "steps": [
            {"key": "KEY_A", "down": True},
            {"delay": 50},
            {"key": "KEY_A", "down": False},
            {"key": "KEY_NOPE", "down": True},
        ],
    }
    out = resolve("macro:m1", {"m1": macro})
    assert out.macro.repeat == "toggle"
    assert out.macro.steps == [(e.KEY_A, 1), (None, 0.05), (e.KEY_A, 0)]
    assert out.key_codes() == {e.KEY_A}


def test_axis_layout():
    xpad = axis_layout({e.ABS_X, e.ABS_Y, e.ABS_RX, e.ABS_RY, e.ABS_Z, e.ABS_RZ})
    assert xpad["ABS_RX"] == e.ABS_RX and xpad["ABS_Z"] == e.ABS_Z
    # Over Bluetooth, xpad-style controllers move the right stick and the triggers.
    bluetooth = axis_layout({e.ABS_X, e.ABS_Y, e.ABS_Z, e.ABS_RZ, e.ABS_GAS, e.ABS_BRAKE})
    assert bluetooth["ABS_RX"] == e.ABS_Z and bluetooth["ABS_RY"] == e.ABS_RZ
    assert bluetooth["ABS_Z"] == e.ABS_BRAKE and bluetooth["ABS_RZ"] == e.ABS_GAS


class Macros:
    def snapshot(self):
        steps = [{"key": "KEY_A", "down": True}, {"key": "KEY_A", "down": False}]
        return {"m1": {"repeat": "once", "steps": steps}}


def test_manager_saves_bindings_and_reports_what_it_cant_send(tmp_path, monkeypatch):
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    path = tmp_path / "remaps.json"
    manager = remapper.RemapManager(path=path, macros=Macros())
    state = manager.update(
        "1234:9999",
        True,
        {
            "KEY_A": "key:KEY_B",
            "KEY_B": "Passthrough",
            "KEY_NOPE": "key:KEY_A",
            "KEY_C": "Launch App",
            "KEY_D": "macro:gone",
            "KEY_E": "macro:m1",
        },
    )
    assert state["enabled"] and not state["active"]
    assert state["error"] == "Device is not connected"
    assert "KEY_B" not in state["bindings"]  # unbound controls aren't stored
    assert state["not_applied"] == {
        "KEY_NOPE": "Unknown control",
        "KEY_C": "This action can't be sent from Linux yet",
        "KEY_D": "This macro was deleted",
    }

    saved = json.loads(path.read_text())
    assert saved["version"] == 1 and saved["devices"]["1234:9999"]["enabled"] is True
    reloaded = remapper.RemapManager(path=path, macros=Macros()).state("1234:9999")
    assert reloaded["bindings"] == state["bindings"] and reloaded["enabled"]


def test_manager_rejects_bad_keys_and_ignores_broken_files(tmp_path):
    path = tmp_path / "remaps.json"
    path.write_text("{not json")
    manager = remapper.RemapManager(path=path)
    assert manager.state("1234:9999")["bindings"] == {}
    with pytest.raises(ValueError):
        manager.update("not a device", True, {})


# ---- Razer devices: one remap per model, whichever way it is connected -------------------------

BASILISK = "razer:basilisk-v3-pro"
WIRED, DONGLE = "1532:00aa", "1532:00ab"


@pytest.mark.parametrize(
    "name, key",
    [
        ("Razer Basilisk V3 Pro (Wired)", BASILISK),
        ("Razer Basilisk V3 Pro (Wireless)", BASILISK),
        ("Razer Orochi V2 (Receiver)", "razer:orochi-v2"),
        ("Razer Orochi V2 (Bluetooth)", "razer:orochi-v2"),
        ("Razer Tartarus V2", "razer:tartarus-v2"),
        ("Razer DeathAdder Essential (White Edition)", "razer:deathadder-essential-white-edition"),
        ("", None),
    ],
)
def test_razer_key(name, key):
    assert input_devices.razer_key(name) == key


def test_razer_keys_are_checked():
    input_devices.check_key(BASILISK)
    for bad in ("razer:", "razer:Basilisk V3", "razer:-x", "razer:" + "a" * 61):
        with pytest.raises(ValueError):
            input_devices.check_key(bad)


def fake_groups(monkeypatch, *usb_ids):
    """Pretend these USB IDs are connected, each with one event node named after it."""
    groups = {
        input_devices.parse_vid_pid(i): {"paths": [f"/dev/input/{i}"], "bustype": 3, "pad": False}
        for i in usb_ids
    }
    monkeypatch.setattr(input_devices, "_groups", lambda: groups)


def test_a_razer_model_covers_the_ids_it_was_seen_with(monkeypatch):
    fake_groups(monkeypatch, WIRED, DONGLE, "1532:022b")
    assert input_devices.node_paths(BASILISK, [DONGLE]) == [f"/dev/input/{DONGLE}"]
    assert input_devices.node_paths(BASILISK, [WIRED, DONGLE]) == [
        f"/dev/input/{WIRED}",
        f"/dev/input/{DONGLE}",
    ]
    assert input_devices.node_paths(BASILISK) == []


def test_learning_moves_a_remap_saved_under_the_usb_id(tmp_path, monkeypatch):
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    path = tmp_path / "remaps.json"
    old = {"enabled": True, "bindings": {"BTN_SIDE": "key:KEY_F13"}}
    path.write_text(json.dumps({"version": 1, "devices": {WIRED: old}}))
    manager = remapper.RemapManager(path=path)

    assert manager.learn(BASILISK, WIRED)
    assert not manager.learn(BASILISK, WIRED)  # nothing new
    assert manager.learn(BASILISK, DONGLE.upper())
    assert not manager.learn("1532:00aa", WIRED) and not manager.learn(BASILISK, "nope")
    saved = json.loads(path.read_text())
    assert saved["devices"] == {BASILISK: old}
    assert saved["ids"] == {BASILISK: [WIRED, DONGLE]}

    reloaded = remapper.RemapManager(path=path)
    assert reloaded.ids == {BASILISK: {WIRED, DONGLE}}
    assert reloaded.state(BASILISK)["bindings"] == old["bindings"]


def test_learning_keeps_the_models_own_remap(tmp_path, monkeypatch):
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    path = tmp_path / "remaps.json"
    mine = {"enabled": True, "bindings": {"BTN_EXTRA": "key:KEY_F14"}}
    old = {"enabled": True, "bindings": {"BTN_SIDE": "key:KEY_F13"}}
    path.write_text(json.dumps({"version": 1, "devices": {BASILISK: mine, WIRED: old}}))
    manager = remapper.RemapManager(path=path)
    manager.learn(BASILISK, WIRED)
    assert manager.configs == {BASILISK: mine}


class FakeSession:
    started = []

    def __init__(self, key, bindings, macros, on_panic, ids=()):
        self.key, self.ids, self.error, self.missing = key, set(ids), None, {}
        self.bindings, self.macros, self.active = bindings, macros, True
        self.ready = threading.Event()
        self.ready.set()

    def start(self):
        FakeSession.started.append(self)

    def is_alive(self):
        return True

    def stop(self, wait=True):
        pass


def test_a_remap_follows_its_device_to_another_connection(tmp_path, monkeypatch):
    """Bound over the cable, then the mouse is used over its dongle with the app closed."""
    monkeypatch.setattr(remapper, "Session", FakeSession)
    FakeSession.started = []
    asked = []

    def discover():
        asked.append(1)
        return [(BASILISK, DONGLE), ("razer:tartarus-v2", "1532:022b")]

    manager = remapper.RemapManager(path=tmp_path / "remaps.json", discover=discover)
    fake_groups(monkeypatch, WIRED)
    manager.learn(BASILISK, WIRED)
    manager.update(BASILISK, True, {"BTN_SIDE": "key:KEY_F13"})
    assert FakeSession.started[-1].ids == {WIRED}

    manager.sessions.clear()  # unplugged: the session ended
    fake_groups(monkeypatch, DONGLE)
    manager._reconcile(BASILISK)
    assert len(asked) == 1
    assert FakeSession.started[-1].key == BASILISK and FakeSession.started[-1].ids == {
        WIRED,
        DONGLE,
    }
    assert manager.ids["razer:tartarus-v2"] == {"1532:022b"}

    # Only asked again for a Razer device it hasn't seen, and not more often than every 5 s.
    manager.sessions.clear()
    fake_groups(monkeypatch)
    manager._reconcile(BASILISK)
    fake_groups(monkeypatch, "1532:0fff")
    manager._reconcile(BASILISK)
    assert len(asked) == 1
    manager.discover_at = 0
    manager._reconcile(BASILISK)
    assert len(asked) == 2
    manager.discover_at = 0
    manager._reconcile(BASILISK)
    assert len(asked) == 2  # OpenRazer didn't know it 5 s ago
    assert manager.state(BASILISK)["error"] == "Device is not connected"

    # It may have been plugged in just now, so it's asked about again soon, a few times, then
    # once a minute (a Razer device OpenRazer doesn't handle).
    waits = []
    for _ in range(4):
        misses, at = manager.unresolved["1532:0fff"]
        waits.append(round(at - remapper.time.monotonic()))
        manager.unresolved["1532:0fff"] = (misses, 0)
        manager.discover_at = 0
        manager._reconcile(BASILISK)
    assert waits == [5, 5, 60, 60] and len(asked) == 6


def test_old_usb_id_remap_moves_when_discovered(tmp_path, monkeypatch):
    monkeypatch.setattr(remapper, "Session", FakeSession)
    FakeSession.started = []
    path = tmp_path / "remaps.json"
    old = {"enabled": True, "bindings": {"BTN_SIDE": "key:KEY_F13"}}
    path.write_text(json.dumps({"version": 1, "devices": {WIRED: old}}))
    manager = remapper.RemapManager(path=path, discover=lambda: [(BASILISK, WIRED)])
    fake_groups(monkeypatch)  # nothing connected yet
    manager._reconcile(WIRED)
    fake_groups(monkeypatch, WIRED)
    manager.refresh()  # the old key still finds its device; nothing to discover
    assert FakeSession.started[-1].key == WIRED
    manager.learn(BASILISK, WIRED)  # the app lists the device
    manager.refresh()
    assert WIRED not in manager.sessions and manager.sessions[BASILISK].ids == {WIRED}


# ---- what a control really sends -------------------------------------------------------------


class FakeNode:
    """An event node's path and capabilities, for _Presses.watch_axes."""

    def __init__(self, path, caps):
        self.path, self.caps = path, caps

    def capabilities(self, absinfo=True):
        return self.caps


def _ev(ev_type, code, value):
    return InputEvent(0, 0, ev_type, code, value)


def presses(*events, axes=None):
    """Feed events to a detector, one every 0.01 s; returns it."""
    watch = remapper._Presses()
    if axes is not None:
        watch.watch_axes(axes)
    for i, (ev_type, code, value) in enumerate(events):
        watch.feed(getattr(axes, "path", "/dev/input/event99"), _ev(ev_type, code, value), i / 100)
    return watch


def test_detect_names_keys_and_buttons_as_the_catalog_does():
    watch = presses((e.EV_KEY, e.BTN_SOUTH, 1), (e.EV_KEY, e.BTN_SOUTH, 0))
    assert watch.result() == {"code": "BTN_A", "presses": ["BTN_A"]}
    watch = presses((e.EV_KEY, e.KEY_MUTE, 1), (e.EV_KEY, e.KEY_MUTE, 2), (e.EV_KEY, e.KEY_MUTE, 0))
    assert watch.result() == {"code": "KEY_MUTE", "presses": ["KEY_MUTE"]}  # repeats don't count


def test_detect_ignores_left_click_and_movement():
    watch = presses(
        (e.EV_KEY, e.BTN_LEFT, 1),
        (e.EV_REL, e.REL_X, 5),
        (e.EV_KEY, e.BTN_LEFT, 0),
        (e.EV_KEY, e.BTN_SIDE, 1),
    )
    assert watch.result() == {"code": "BTN_SIDE", "presses": ["BTN_SIDE"]}


def test_detect_wheels_and_tilts():
    watch = presses(
        (e.EV_REL, e.REL_HWHEEL_HI_RES, -120),
        (e.EV_REL, e.REL_HWHEEL, -1),
        (e.EV_REL, e.REL_HWHEEL, -1),  # a held tilt repeats
        (e.EV_REL, e.REL_WHEEL, 1),
    )
    assert watch.result() == {"code": "REL_HWHEEL-", "presses": ["REL_HWHEEL-", "REL_WHEEL+"]}


def test_detect_combos_and_macros_stored_on_the_device():
    ctrl_v = presses(
        (e.EV_KEY, e.KEY_LEFTCTRL, 1),
        (e.EV_KEY, e.KEY_V, 1),
        (e.EV_KEY, e.KEY_V, 0),
        (e.EV_KEY, e.KEY_LEFTCTRL, 0),
    )
    assert ctrl_v.result() == {"code": "KEY_V", "presses": ["KEY_LEFTCTRL", "KEY_V"]}
    shift = presses((e.EV_KEY, e.KEY_LEFTSHIFT, 1), (e.EV_KEY, e.KEY_LEFTSHIFT, 0))
    assert shift.result()["code"] == "KEY_LEFTSHIFT"
    typed = [(e.EV_KEY, k, v) for k in (e.KEY_H, e.KEY_I, e.KEY_I) for v in (1, 0)]
    assert presses(*typed).result() == {"code": "KEY_H", "presses": ["KEY_H", "KEY_I", "KEY_I"]}


def test_detect_controller_axes_by_their_xpad_names():
    stick, trigger, hat = (
        AbsInfo(0, -32768, 32767, 16, 128, 0),
        AbsInfo(0, 0, 1023, 0, 0, 0),
        AbsInfo(0, -1, 1, 0, 0, 0),
    )
    # Bluetooth layout: the right trigger is ABS_GAS.
    pad = FakeNode(
        "/dev/input/event98",
        {
            e.EV_KEY: [e.BTN_A, e.BTN_B],
            e.EV_ABS: [
                (e.ABS_X, stick),
                (e.ABS_Y, stick),
                (e.ABS_Z, stick),
                (e.ABS_RZ, stick),
                (e.ABS_GAS, trigger),
                (e.ABS_BRAKE, trigger),
                (e.ABS_HAT0X, hat),
                (e.ABS_HAT0Y, hat),
            ],
        },
    )
    watch = presses(
        (e.EV_ABS, e.ABS_X, -9000),  # a light touch isn't a press
        (e.EV_ABS, e.ABS_GAS, 1000),
        (e.EV_ABS, e.ABS_GAS, 0),
        (e.EV_ABS, e.ABS_HAT0Y, -1),
        (e.EV_ABS, e.ABS_HAT0Y, 0),
        (e.EV_ABS, e.ABS_X, -30000),
        axes=pad,
    )
    assert watch.result() == {"code": "ABS_RZ+", "presses": ["ABS_RZ+", "ABS_HAT0Y-", "ABS_X-"]}
    # A keyboard's or mouse's axes (if it has any) are left alone.
    mouse = FakeNode("/dev/input/event97", {e.EV_KEY: [e.BTN_LEFT], e.EV_ABS: [(e.ABS_X, stick)]})
    assert presses((e.EV_ABS, e.ABS_X, -30000), axes=mouse).result()["code"] is None


def test_detect_listens_until_the_control_is_let_go():
    watch = remapper._Presses()
    assert watch.ends_at(5.0) == 5.0  # nothing pressed: until the deadline
    watch.feed("/dev/input/event99", _ev(e.EV_KEY, e.KEY_LEFTCTRL, 1), 1.0)
    held = 1.0 + remapper.DETECT_FOLLOW_SECONDS
    assert watch.ends_at(5.0) == held  # held: a while longer, for the rest of a combo
    watch.feed("/dev/input/event99", _ev(e.EV_KEY, e.KEY_LEFTCTRL, 0), 1.1)
    assert watch.ends_at(5.0) == pytest.approx(1.1 + remapper.DETECT_QUIET_SECONDS)


def test_sends_are_checked_saved_and_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    path = tmp_path / "remaps.json"
    manager = remapper.RemapManager(path=path)
    sends = {"side-btn-2": "KEY_V", "scroll-tilt-left": "KEY_1", "g2": "REL_WHEEL+"}
    state = manager.update("1234:9999", True, {"KEY_V": "key:KEY_B"}, sends)
    assert state["sends"] == sends
    assert json.loads(path.read_text())["devices"]["1234:9999"]["sends"] == sends
    assert remapper.RemapManager(path=path).state("1234:9999")["sends"] == sends

    # Saving bindings alone keeps them; an empty map resets every control to its usual code.
    assert manager.update("1234:9999", True, {})["sends"] == sends
    assert manager.update("1234:9999", True, {}, {})["sends"] == {}
    assert "sends" not in json.loads(path.read_text())["devices"]["1234:9999"]
    assert manager.state("4321:9999")["sends"] == {}


@pytest.mark.parametrize(
    "sends",
    [
        {"Side Btn 2": "KEY_V"},
        {"side-btn-2": "KEY_NOPE"},
        {"side-btn-2": "STICK_LEFT"},
        {"side-btn-2": "REL_X+"},
        {"side-btn-2": 5},
        {f"b{i}": "KEY_A" for i in range(remapper.MAX_SENDS + 1)},
        ["KEY_V"],
    ],
)
def test_bad_sends_are_refused(tmp_path, monkeypatch, sends):
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    manager = remapper.RemapManager(path=tmp_path / "remaps.json")
    manager.update("1234:9999", False, {}, {"side-btn-2": "KEY_V"})
    with pytest.raises(ValueError):
        manager.update("1234:9999", True, {"KEY_A": "key:KEY_B"}, sends)
    assert manager.state("1234:9999")["sends"] == {"side-btn-2": "KEY_V"}  # nothing changed


def test_broken_sends_in_the_file_are_dropped(tmp_path):
    path = tmp_path / "remaps.json"
    sends = {"side-btn-2": "KEY_V", "Bad Id": "KEY_A", "g1": "KEY_NOPE", "g2": "STICK_LEFT"}
    config = {"enabled": False, "bindings": {}, "sends": sends}
    path.write_text(json.dumps({"version": 1, "devices": {"1234:9999": config}}))
    assert remapper.RemapManager(path=path).state("1234:9999")["sends"] == {"side-btn-2": "KEY_V"}


def test_detect_needs_the_device_connected(tmp_path, monkeypatch):
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    manager = remapper.RemapManager(path=tmp_path / "remaps.json")
    with pytest.raises(LookupError):
        manager.detect("1234:9999", 0.1)
    with pytest.raises(ValueError):
        manager.detect("not a device", 0.1)
