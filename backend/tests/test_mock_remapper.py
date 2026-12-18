"""The mock remapper of forced mock mode: it keeps and reports bindings as the real remapper
does, without using an input device or saving a file."""

import threading
import time

import pytest

pytest.importorskip("evdev")

from backend.src import input_devices, remapper  # noqa: E402
from backend.src.macros import MacroStore  # noqa: E402
from backend.src.mock_remapper import MockRemapManager  # noqa: E402

KEY = "razer:tartarus-v2"
MACRO = {"name": "Hi", "repeat": "once", "steps": [{"key": "KEY_H", "down": True}]}


@pytest.fixture(autouse=True)
def no_input(monkeypatch):
    """Fails the test if anything looks at an input device or starts a real remap."""

    def touched(*args, **kwargs):
        raise AssertionError("an input device was used")

    for name in ("node_paths", "present_ids", "list_devices"):
        monkeypatch.setattr(input_devices, name, touched)
    monkeypatch.setattr(remapper, "Session", touched)
    monkeypatch.setattr(remapper, "detect_press", touched)


@pytest.fixture
def macros(tmp_path):
    return MacroStore(tmp_path / "macros.json")


def test_bindings_are_applied_and_kept(tmp_path, macros, monkeypatch):
    monkeypatch.chdir(tmp_path)
    manager = MockRemapManager(macros=macros)
    manager.start()
    assert manager._thread is None
    state = manager.update(KEY, True, {"KEY_1": "key:KEY_W", "KEY_2": "Passthrough"})
    assert state["active"] and state["mock"] and state["enabled"] and state["error"] is None
    assert state["bindings"] == {"KEY_1": "key:KEY_W"}
    session = manager.sessions[KEY]
    # The same bindings again: the remap keeps running.
    manager.update(KEY, True, {"KEY_1": "key:KEY_W"})
    assert manager.sessions[KEY] is session
    state = manager.update(KEY, False, {"KEY_1": "key:KEY_W"})
    assert not state["active"] and KEY not in manager.sessions and not session.active
    assert state["bindings"] == {"KEY_1": "key:KEY_W"}
    # Kept in memory only.
    assert list(tmp_path.iterdir()) == []
    assert MockRemapManager(macros=macros).state(KEY)["bindings"] == {}


def test_what_isnt_applied_and_why(macros):
    manager = MockRemapManager(macros=macros)
    state = manager.update(
        KEY, True, {"KEY_1": "Game Mode", "NOPE": "key:KEY_A", "KEY_2": "macro:gone"}
    )
    assert not state["active"]
    assert state["not_applied"] == {
        "KEY_1": remapper.why_unsent("Game Mode"),
        "NOPE": "Unknown control",
        "KEY_2": remapper.why_unsent("macro:gone"),
    }
    with pytest.raises(ValueError):
        manager.update("not-a-device", True, {})
    with pytest.raises(ValueError):
        manager.update(KEY, True, {}, sends={"key-01": "STICK_LEFT"})


def test_an_edited_macro_restarts_the_remap(macros):
    manager = MockRemapManager(macros=macros)
    macros.listeners.append(manager.refresh)
    macro = macros.create(MACRO)
    state = manager.update(KEY, True, {"KEY_1": f"macro:{macro['id']}"})
    assert state["active"] and state["not_applied"] == {}
    session = manager.sessions[KEY]
    assert session.macros[macro["id"]]["name"] == "Hi"
    macros.update(macro["id"], dict(MACRO, name="Hello"))
    assert manager.sessions[KEY] is not session
    assert manager.sessions[KEY].macros[macro["id"]]["name"] == "Hello"
    macros.delete(macro["id"])
    assert KEY not in manager.sessions
    assert manager.state(KEY)["not_applied"] == {"KEY_1": "This macro was deleted"}


def test_only_connected_devices(macros):
    connected = {KEY}
    manager = MockRemapManager(macros=macros, connected=lambda: connected)
    state = manager.update("razer:viper-ultimate", True, {"BTN_SIDE": "key:KEY_F13"})
    assert not state["active"] and state["error"] == "Device is not connected"
    with pytest.raises(LookupError):
        manager.detect("razer:viper-ultimate", 0.1)
    connected.add("razer:viper-ultimate")
    manager.refresh()
    assert manager.state("razer:viper-ultimate")["active"]
    assert manager.state("razer:viper-ultimate")["error"] is None


def test_detect_waits_and_hears_nothing(macros):
    manager = MockRemapManager(macros=macros)
    start = time.monotonic()
    assert manager.detect(KEY, 0.3) == {"code": None, "presses": []}
    assert time.monotonic() - start >= 0.3
    with pytest.raises(ValueError):
        manager.detect("not-a-device", 0.1)

    # Stopping the backend doesn't wait for a detect still listening.
    results = []
    listening = threading.Thread(target=lambda: results.append(manager.detect(KEY, 10)))
    listening.start()
    time.sleep(0.1)
    start = time.monotonic()
    manager.shutdown()
    listening.join(2)
    assert not listening.is_alive() and time.monotonic() - start < 1
    assert results == [{"code": None, "presses": []}]
