"""Bindings, controls and saved remaps, without any device."""

import json
import threading
import time
from pathlib import Path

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


def test_resolve_device_actions():
    # DPI, lighting and profile actions are done on a device, not sent as input.
    for name in ("DPI Up", "Sensitivity Stage 3", "Profile 5", "Toggle Lighting On/Off"):
        out = resolve(name)
        assert out.call == name and out.key_codes() == set() and not out.pad


def test_resolve_type_text():
    out = resolve("text:Hi!")
    shift = e.KEY_LEFTSHIFT
    assert out.macro.repeat == "once"
    assert [step for step in out.macro.steps if step[0] is not None] == [
        (shift, 1),
        (e.KEY_H, 1),
        (e.KEY_H, 0),
        (shift, 0),
        (e.KEY_I, 1),
        (e.KEY_I, 0),
        (shift, 1),
        (e.KEY_1, 1),
        (e.KEY_1, 0),
        (shift, 0),
    ]
    assert out.key_codes() == {shift, e.KEY_H, e.KEY_I, e.KEY_1}


def test_every_character_of_a_us_keyboard_can_be_typed():
    assert resolve("text:" + "".join(chr(c) for c in range(32, 127)) + "\n\t") is not None


@pytest.mark.parametrize("text", ["", "café", "x" * 501, "\u2014"])
def test_type_text_only_types_a_us_keyboard(text):
    assert resolve("text:" + text) is None
    assert remapper.why_unsent("text:" + text) == remapper.TEXT_PROBLEM


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    """desktop(name, shells): the desktop named in the environment (None: not named) and the
    programs running."""

    def set_desktop(name=None, shells=()):
        if name is None:
            monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)
        else:
            monkeypatch.setenv("XDG_CURRENT_DESKTOP", name)
        proc = tmp_path / "proc"
        proc.mkdir(exist_ok=True)
        for pid, comm in enumerate(shells, 100):
            (proc / str(pid)).mkdir()
            (proc / str(pid) / "comm").write_text(comm + "\n")
        monkeypatch.setattr(remapper, "PROC", proc)
        monkeypatch.setattr(remapper, "_desktop", None)
        monkeypatch.setattr(remapper, "_desktop_checked", float("-inf"))

    return set_desktop


def test_desktop_actions_send_the_desktops_shortcut(desktop):
    desktop("KDE")
    assert resolve("Virtual Desktop Left").hold == [e.KEY_LEFTCTRL, e.KEY_LEFTMETA, e.KEY_LEFT]
    assert resolve("Task View / Mission Control").hold == [e.KEY_LEFTMETA, e.KEY_W]
    desktop("ubuntu:GNOME")
    assert resolve("Virtual Desktop Right").hold == [e.KEY_LEFTMETA, e.KEY_PAGEDOWN]


def test_the_desktop_is_found_by_its_shell(desktop):
    # The service can start before the desktop has told systemd its name.
    desktop(None, ["bash", "plasmashell"])
    assert remapper.current_desktop() == "KDE"
    assert resolve("Virtual Desktop Left") is not None


def test_the_shell_is_looked_for_now_and_then(desktop, monkeypatch):
    desktop(None)
    assert remapper.current_desktop() is None
    (remapper.PROC / "200").mkdir()
    (remapper.PROC / "200" / "comm").write_text("gnome-shell\n")
    assert remapper.current_desktop() is None  # looked for a moment ago
    monkeypatch.setattr(remapper, "_desktop_checked", float("-inf"))
    assert remapper.current_desktop() == "GNOME"


def test_shutdown_drops_the_actions_still_waiting(tmp_path):
    entered, release, done = threading.Event(), threading.Event(), []

    def actions(key, name):
        entered.set()
        release.wait(5)
        done.append(name)

    manager = remapper.RemapManager(path=tmp_path / "remaps.json", actions=actions)
    manager.run_action("k", "A0")
    assert entered.wait(2)
    for n in range(1, remapper.ACTION_QUEUE + 1):
        manager.run_action("k", f"A{n}")  # the queue is full
    thread = manager.action_thread
    manager.shutdown()  # doesn't wait for room in the queue
    release.set()
    thread.join(2)
    assert not thread.is_alive() and done == ["A0"]


def test_desktop_actions_on_another_desktop(desktop):
    desktop("XFCE", ["xfwm4"])
    assert resolve("Virtual Desktop Left") is None
    assert remapper.why_unsent("Virtual Desktop Left") == (
        "The Ctrl app knows this shortcut on KDE Plasma and GNOME only"
    )


def test_every_action_in_the_picker_is_sent_or_marked_unavailable(desktop):
    desktop("KDE")
    path = Path(__file__).parents[2] / "frontend" / "src" / "data" / "functions.json"
    names = {f for c in json.loads(path.read_text())["categories"] for f in c["functions"]}
    # Passthrough isn't a binding and Type Text is bound with its text ("text:..."); the picker
    # shows the rest as unavailable (UNAVAILABLE_ACTIONS in bindings.ts).
    assert {n for n in names if resolve(n) is None} == {
        "Passthrough",
        "Type Text",
        "Open File / URL",
        "Launch Application",
        "Game Mode Toggle",
        "Hyper-Shift",
    }


class RecordingUI:
    """A virtual device that remembers the keys sent to it."""

    def __init__(self):
        self.keys = []

    def write(self, kind, code, value):
        if kind == e.EV_KEY:
            self.keys.append((code, value))

    def syn(self):
        pass


def test_a_device_action_is_handed_over_on_press():
    calls = []
    session = remapper.Session(
        "razer:basilisk", {}, {}, lambda: None, run_action=lambda *call: calls.append(call)
    )
    ui = RecordingUI()
    session._press(ui, e.KEY_A, resolve("DPI Up"))
    session._release(e.KEY_A)
    assert calls == [("razer:basilisk", "DPI Up")] and ui.keys == []


def test_type_text_types_its_text():
    session = remapper.Session("1234:5678", {}, {}, lambda: None)
    ui = RecordingUI()
    session._press(ui, e.KEY_A, resolve("text:aB"))
    deadline = time.monotonic() + 2
    while session.players and time.monotonic() < deadline:
        time.sleep(0.002)
        session._run_macros()
    shift = e.KEY_LEFTSHIFT
    assert ui.keys == [
        (e.KEY_A, 1),
        (e.KEY_A, 0),
        (shift, 1),
        (e.KEY_B, 1),
        (e.KEY_B, 0),
        (shift, 0),
    ]


def wait_for(check, seconds=2):
    deadline = time.monotonic() + seconds
    while not check() and time.monotonic() < deadline:
        time.sleep(0.01)
    return check()


def test_device_actions_are_done_in_turn_off_the_remap_thread(tmp_path):
    entered, release, done = threading.Event(), threading.Event(), []

    def actions(key, name):
        entered.set()
        release.wait(5)
        done.append((key, name, threading.current_thread().name))

    manager = remapper.RemapManager(path=tmp_path / "remaps.json", actions=actions)
    manager.run_action("k", "A0")
    assert entered.wait(2)
    # While one is being done, ACTION_QUEUE more wait their turn; presses beyond that are dropped.
    for n in range(1, remapper.ACTION_QUEUE + 3):
        manager.run_action("k", f"A{n}")
    release.set()
    count = remapper.ACTION_QUEUE + 1
    assert wait_for(lambda: len(done) == count)
    assert done == [("k", f"A{n}", "remap-actions") for n in range(count)]
    manager.shutdown()


def test_a_device_action_that_fails_doesnt_stop_the_next(tmp_path, caplog):
    done = []

    def actions(key, name):
        if name == "DPI Up":
            raise LookupError("No connected mouse has DPI stages")
        if name == "Profile 1":
            raise ZeroDivisionError
        done.append(name)

    manager = remapper.RemapManager(path=tmp_path / "remaps.json", actions=actions)
    for name in ("DPI Up", "Profile 1", "Brightness Up (Device)"):
        manager.run_action("razer:basilisk", name)
    assert wait_for(lambda: done == ["Brightness Up (Device)"])
    assert "DPI Up (razer:basilisk) not done: No connected mouse has DPI stages" in caplog.text
    assert "Profile 1 (razer:basilisk) failed" in caplog.text
    manager.shutdown()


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


def test_manager_says_why_an_action_cant_be_sent(tmp_path, monkeypatch, desktop):
    desktop("XFCE")
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    manager = remapper.RemapManager(path=tmp_path / "remaps.json")
    bindings = {
        "KEY_A": "text:naïve",
        "KEY_B": "Virtual Desktop Left",
        "KEY_C": "Hyper-Shift",
        "KEY_D": "DPI Up",
        "KEY_E": "text:hello",
    }
    assert manager.update("1234:9999", True, bindings)["not_applied"] == {
        "KEY_A": remapper.TEXT_PROBLEM,
        "KEY_B": "The Ctrl app knows this shortcut on KDE Plasma and GNOME only",
        "KEY_C": "This action can't be sent from Linux yet",
    }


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

    def __init__(self, key, bindings, macros, on_panic, ids=(), run_action=None, block=()):
        self.key, self.ids, self.error, self.missing = key, set(ids), None, {}
        self.block, self.in_front = block, None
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


# ---- Game mode ---------------------------------------------------------------------------
# Driven through the session's event handler with stand-in events and a recording output: no
# virtual keyboard is made, so no shortcut can reach the desktop.


class Ev:
    def __init__(self, code, value):
        self.type, self.code, self.value = e.EV_KEY, code, value


def play(session, *steps):
    """Feed (code, value) key events to a session; the keys it sends on."""
    ui = RecordingUI()
    for code, value in steps:
        session._handle(None, ui, Ev(code, value))
    return ui.keys


def test_game_mode_blocks_the_windows_key_alt_tab_and_alt_f4():
    session = remapper.Session(
        "1234:5678", {}, {}, lambda: None, block=("alt_f4", "alt_tab", "meta")
    )
    alt, tab, f4, meta = e.KEY_LEFTALT, e.KEY_TAB, e.KEY_F4, e.KEY_LEFTMETA
    assert (
        play(session, (meta, 1), (meta, 2), (meta, 0), (e.KEY_RIGHTMETA, 1), (e.KEY_RIGHTMETA, 0))
        == []
    )
    # Alt passes; Tab and F4 don't while it's held, even if Alt is let go before them.
    assert play(session, (alt, 1), (tab, 1), (tab, 0), (f4, 1), (alt, 0), (f4, 2), (f4, 0)) == [
        (alt, 1),
        (alt, 0),
    ]
    # Without Alt, Tab and F4 work.
    assert play(session, (tab, 1), (tab, 0), (f4, 1), (f4, 0)) == [
        (tab, 1),
        (tab, 0),
        (f4, 1),
        (f4, 0),
    ]
    # Tab held before Alt keeps working: only a press while Alt is held is blocked.
    assert play(session, (tab, 1), (alt, 1), (tab, 2), (tab, 0), (alt, 0)) == [
        (tab, 1),
        (alt, 1),
        (tab, 2),
        (tab, 0),
        (alt, 0),
    ]
    assert play(session, (e.KEY_RIGHTALT, 1), (tab, 1), (tab, 0), (e.KEY_RIGHTALT, 0)) == [
        (e.KEY_RIGHTALT, 1),
        (e.KEY_RIGHTALT, 0),
    ]


def test_game_mode_blocks_only_what_was_picked():
    session = remapper.Session("1234:5678", {}, {}, lambda: None, block=("meta",))
    alt, tab = e.KEY_LEFTALT, e.KEY_TAB
    assert play(session, (alt, 1), (tab, 1), (tab, 0), (alt, 0), (e.KEY_LEFTMETA, 1)) == [
        (alt, 1),
        (tab, 1),
        (tab, 0),
        (alt, 0),
    ]
    # A session without Game mode blocks nothing, and grabs only for its bindings.
    plain = remapper.Session("1234:5678", {}, {}, lambda: None)
    assert play(plain, (e.KEY_LEFTMETA, 1), (e.KEY_LEFTMETA, 0)) == [
        (e.KEY_LEFTMETA, 1),
        (e.KEY_LEFTMETA, 0),
    ]
    keyboard = {e.EV_KEY: [e.KEY_A, e.KEY_TAB, e.KEY_LEFTMETA]}
    media = {e.EV_KEY: [e.KEY_VOLUMEUP]}
    assert not plain._wanted(keyboard)
    assert session._wanted(keyboard) and not session._wanted(media)


def test_game_mode_is_checked():
    assert remapper.check_game_mode({}) == remapper.game_mode_off()
    assert remapper.check_game_mode({"enabled": True, "block": ["meta", "meta"]}) == {
        "enabled": True,
        "block": ["meta"],
    }
    for bad, why in (
        ([], "an object"),
        ({"block": ["ctrl_alt_del"]}, "can block"),
        ({"block": "meta"}, "can block"),
        ({"enabled": True, "block": []}, "at least one"),
    ):
        with pytest.raises(ValueError, match=why):
            remapper.check_game_mode(bad)


def test_manager_runs_game_mode_apart_from_the_bindings(tmp_path, monkeypatch):
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): ["/dev/input/event99"])
    monkeypatch.setattr(remapper, "Session", FakeSession)
    FakeSession.started = []
    path = tmp_path / "remaps.json"
    manager = remapper.RemapManager(path=path)
    assert manager.state("redragon-k587-pro")["game_mode"] == remapper.game_mode_off()

    state = manager.set_game_mode(
        "redragon-k587-pro", {"enabled": True, "block": ["meta", "alt_tab"]}
    )
    assert state["game_mode"] == {"enabled": True, "block": ["alt_tab", "meta"]}
    assert not state["enabled"]  # remapping stays off; Game mode runs anyway
    assert [s.block for s in FakeSession.started] == [("alt_tab", "meta")]

    # Saving the bindings keeps Game mode, and the session restarts with both.
    manager.update("redragon-k587-pro", True, {"KEY_A": "key:KEY_B"})
    assert manager.state("redragon-k587-pro")["game_mode"]["enabled"]
    assert FakeSession.started[-1].block == ("alt_tab", "meta")
    assert FakeSession.started[-1].bindings == {"KEY_A": "key:KEY_B"}

    saved = json.loads(path.read_text())["devices"]["redragon-k587-pro"]
    assert saved["game_mode"] == {"enabled": True, "block": ["alt_tab", "meta"]}
    assert remapper.RemapManager(path=path).state("redragon-k587-pro")["game_mode"]["enabled"]

    with pytest.raises(ValueError):
        manager.set_game_mode("redragon-k587-pro", {"enabled": True, "block": ["nope"]})


# ---- the switch for all remapping ------------------------------------------------------------

PAD = "3537:1004"
KEYBOARD = "redragon-k587-pro"


class StoppableSession(FakeSession):
    """FakeSession, but it ends when it's stopped, as a real one does."""

    def stop(self, wait=True):
        self.active = False

    def is_alive(self):
        return self.active


@pytest.fixture
def remapped(tmp_path, monkeypatch):
    """A manager remapping a controller, with Game mode running on a keyboard."""
    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): ["/dev/input/event99"])
    monkeypatch.setattr(remapper, "Session", StoppableSession)
    FakeSession.started = []
    manager = remapper.RemapManager(path=tmp_path / "remaps.json")
    manager.update(PAD, True, {"BTN_A": "key:KEY_SPACE"})
    manager.set_game_mode(KEYBOARD, {"enabled": True, "block": ["meta"]})
    assert manager.overview() == {
        "available": True,
        "on": True,
        "remapped": [PAD, KEYBOARD],
        "active": [PAD, KEYBOARD],
    }
    return manager


def test_switching_all_remapping_off_lets_every_device_go(remapped, monkeypatch):
    started = list(FakeSession.started)
    state = remapped.set_on(False)
    assert state["on"] is False and state["active"] == [] and remapped.sessions == {}
    assert not any(session.active for session in started)
    assert state["remapped"] == [PAD, KEYBOARD]  # still set up, for when it's back on

    # Nothing takes a device again while it's off, whatever is saved or watched.
    opened = []
    monkeypatch.setattr(input_devices, "node_paths", lambda *a, **kw: opened.append(a) or [])
    remapped.update(PAD, True, {"BTN_A": "key:KEY_ENTER"})
    remapped.set_game_mode(KEYBOARD, {"enabled": True, "block": ["meta", "alt_tab"]})
    remapped.refresh()
    for key in (PAD, KEYBOARD):
        remapped._reconcile(key)
    assert FakeSession.started == started and opened == []
    pad = remapped.state(PAD)
    assert pad["enabled"] and not pad["active"] and pad["error"] is None


def test_switching_it_on_again_brings_back_what_was_set_up(remapped):
    remapped.set_on(False)
    FakeSession.started = []
    state = remapped.set_on(True)
    assert state["on"] and state["active"] == [PAD, KEYBOARD]
    sessions = {session.key: session for session in FakeSession.started}
    assert sessions[PAD].bindings == {"BTN_A": "key:KEY_SPACE"}
    assert sessions[KEYBOARD].block == ("meta",)
    remapped.set_on(True)  # already on: nothing restarts
    assert len(FakeSession.started) == 2


def test_the_switch_is_kept_for_the_next_start(remapped):
    remapped.set_on(False)
    again = remapper.RemapManager(path=remapped.path)
    assert again.overview()["on"] is False
    again._reconcile(PAD)
    assert again.sessions == {}
    # A file from before the switch existed: remapping was always on.
    saved = json.loads(remapped.path.read_text())
    del saved["on"]
    remapped.path.write_text(json.dumps(saved))
    assert remapper.RemapManager(path=remapped.path).overview()["on"] is True


def test_the_panic_combo_turns_the_switch_off_and_keeps_the_settings(remapped):
    remapped._panic()
    assert remapped.overview() == {
        "available": True,
        "on": False,
        "remapped": [PAD, KEYBOARD],
        "active": [],
    }
    assert remapper.RemapManager(path=remapped.path).overview()["on"] is False
    assert remapped.state(KEYBOARD)["game_mode"]["enabled"]
    assert remapped.set_on(True)["active"] == [PAD, KEYBOARD]


def test_devices_are_let_go_even_if_the_switch_cant_be_saved(remapped, monkeypatch):
    def full():
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(remapped, "_save", full)
    with pytest.raises(OSError):
        remapped.set_on(False)
    assert remapped.overview()["active"] == [] and remapped.on is False
    remapped.on = True
    remapped._reconcile(PAD, now=True)
    with pytest.raises(OSError):
        remapped._panic()
    assert remapped.overview()["active"] == []
