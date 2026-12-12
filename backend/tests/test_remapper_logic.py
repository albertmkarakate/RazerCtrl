"""Bindings, controls and saved remaps, without any device."""

import json

import pytest

pytest.importorskip("evdev")

from evdev import ecodes as e  # noqa: E402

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
    monkeypatch.setattr(input_devices, "node_paths", lambda key: [])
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
