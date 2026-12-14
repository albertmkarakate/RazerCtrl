"""Saving and applying profiles, with the mock devices and a fake remapper."""

import json

import pytest

from backend.src.openrazer_stub import OpenRazerService
from backend.src.profiles import ProfileManager, ProfileStore, check_name


class FakeRemaps:
    def __init__(self):
        self.configs = {"1532:007c": {"enabled": True, "bindings": {"BTN_SIDE": "key:KEY_F13"}}}
        self.updates = []

    def state(self, key):
        return dict(self.configs.get(key, {"enabled": False, "bindings": {}}))

    def update(self, key, enabled, bindings, sends=None):
        self.updates.append((key, enabled, bindings) + ((sends,) if sends is not None else ()))
        self.configs[key] = {"enabled": enabled, "bindings": bindings}
        if sends:
            self.configs[key]["sends"] = sends
        return self.state(key)


@pytest.fixture
def setup(tmp_path):
    razer = OpenRazerService()
    remaps = FakeRemaps()
    connected = {"devices": None}

    def devices():
        found = connected["devices"] if connected["devices"] is not None else razer.get_devices()
        out = []
        for d in found:
            d = json.loads(json.dumps(d))
            d["remap_id"] = d["vid_pid"]
            d["capabilities"]["has_remap"] = True
            out.append(d)
        return out

    store = ProfileStore(tmp_path / "profiles", tmp_path / "state.json")
    manager = ProfileManager(store, razer, remaps, devices, True)
    return manager, store, razer, remaps, connected


ALL = {"lighting": True, "performance": True, "bindings": True}


def test_names():
    assert check_name("  Night mode ") == "Night mode"
    for bad in ("", ".hidden", "../escape", "a/b", "x" * 65):
        with pytest.raises(ValueError):
            check_name(bad)


def test_capture_saves_what_each_device_has(setup):
    manager, store, *_ = setup
    profile = manager.capture("Work", {"viper-mock-001": ALL, "blackwidow-mock-001": ALL})
    viper, keyboard = profile["devices"]
    assert viper["lighting"]["matrix"]["colour_hex"] == "#44d62c"
    assert viper["brightness"] == 75
    assert viper["performance"] == {
        "dpi": [1600, 1600],
        "dpi_stage": 2,
        "dpi_stages": [[800, 800], [1600, 1600], [3200, 3200], [6400, 6400], [12000, 12000]],
        "poll_rate": 1000,
    }
    assert viper["bindings"] == {"enabled": True, "bindings": {"BTN_SIDE": "key:KEY_F13"}}
    assert "performance" not in keyboard  # it has no DPI or polling rate
    assert store.get("Work")["devices"] == profile["devices"]
    assert [p["name"] for p in store.list()] == ["Work"]


def test_capture_refusals(setup):
    manager, *_ = setup
    manager.capture("Work", {"viper-mock-001": ALL})
    with pytest.raises(FileExistsError):
        manager.capture("Work", {"viper-mock-001": ALL})
    with pytest.raises(ValueError):
        manager.capture("Empty", {"viper-mock-001": {"lighting": False}})
    with pytest.raises(ValueError):
        manager.capture("Gone", {"not-connected": ALL})


def test_replace_keeps_devices_that_are_not_connected(setup):
    manager, store, razer, _, connected = setup
    manager.capture("Work", {"viper-mock-001": ALL, "blackwidow-mock-001": ALL})
    connected["devices"] = [d for d in razer.get_devices() if d["id"] == "viper-mock-001"]
    manager.capture("Work", {"viper-mock-001": {"lighting": True}}, replace=True)
    ids = [d["id"] for d in store.get("Work")["devices"]]
    assert ids == ["viper-mock-001", "blackwidow-mock-001"]


def test_apply_puts_settings_back(setup):
    manager, store, razer, remaps, connected = setup
    manager.capture("Work", {"viper-mock-001": ALL, "blackwidow-mock-001": ALL})
    razer.set_lighting("viper-mock-001", "matrix", "spectrum", "#000000", 1, "left")
    razer.set_brightness("viper-mock-001", 10)
    razer.set_performance("viper-mock-001", 400, 400, 125, dpi_stage=1, dpi_stages=[[400, 400]])
    remaps.configs.clear()

    connected["devices"] = [d for d in razer.get_devices() if d["id"] == "viper-mock-001"]
    report = manager.apply("Work")
    assert report["applied"]
    viper, keyboard = report["results"]
    assert viper["status"] == "applied" and viper["problems"] == []
    assert set(viper["done"]) == {"lighting", "brightness", "performance", "bindings"}
    assert keyboard["status"] == "skipped"
    state = razer.get_device_state("viper-mock-001")
    assert state["dpi"] == [1600, 1600] and state["poll_rate"] == 1000 and state["brightness"] == 75
    assert state["dpi_stages"] == {
        "active": 2,
        "stages": [[800, 800], [1600, 1600], [3200, 3200], [6400, 6400], [12000, 12000]],
    }
    assert razer.get_lighting("viper-mock-001")["matrix"]["effect"] == "static"
    assert remaps.updates == [("1532:007c", True, {"BTN_SIDE": "key:KEY_F13"})]
    assert store.active()["name"] == "Work"


def test_a_profile_keeps_what_controls_really_send(setup):
    """Bindings of a control that sends another code than usual are keyed by that code, so the
    profile keeps what it sends with them."""
    manager, _, razer, remaps, connected = setup
    sends = {"side-btn-2": "KEY_V"}
    remaps.configs["1532:007c"] = {"enabled": True, "bindings": {"KEY_V": "key:KEY_F13"}}
    remaps.configs["1532:007c"]["sends"] = sends
    profile = manager.capture("Game", {"viper-mock-001": {"bindings": True}})
    saved = {"enabled": True, "bindings": {"KEY_V": "key:KEY_F13"}, "sends": sends}
    assert profile["devices"][0]["bindings"] == saved
    remaps.configs.clear()
    connected["devices"] = [d for d in razer.get_devices() if d["id"] == "viper-mock-001"]
    assert manager.apply("Game")["applied"]
    assert remaps.updates == [("1532:007c", True, {"KEY_V": "key:KEY_F13"}, sends)]


def test_a_profile_keeps_per_key_colours(setup):
    manager, store, razer, *_ = setup
    frame = [["#ff0000"] * 6 for _ in range(4)]
    razer.set_frame("tartarus-mock-001", frame)
    manager.capture("Pad", {"tartarus-mock-001": {"lighting": True}})
    saved = store.get("Pad")["devices"][0]["lighting"]
    assert saved == {"matrix": {"effect": "custom", "frame": frame}}

    razer.set_lighting("tartarus-mock-001", "matrix", "spectrum", "#000000", 2, "right")
    report = manager.apply("Pad")
    assert report["applied"] and report["results"][0]["done"] == ["lighting", "brightness"]
    assert razer.get_lighting("tartarus-mock-001")["matrix"] == {"effect": "custom", "frame": frame}


def test_apply_reports_problems(setup):
    manager, store, *_ = setup
    manager.capture("Work", {"viper-mock-001": {"lighting": True}})
    profile = store.get("Work")
    profile["devices"][0]["lighting"]["matrix"]["effect"] = "ripple"  # the Viper can't do it
    brightness = profile["devices"][0].pop("brightness")
    store.write(profile)
    report = manager.apply("Work")
    assert not report["applied"] and report["results"][0]["status"] == "failed"
    assert "ripple" in report["results"][0]["problems"][0]
    assert store.active() is None  # nothing was applied, so it isn't the active profile

    profile["devices"][0]["brightness"] = brightness
    store.write(profile)
    report = manager.apply("Work")
    assert report["applied"] and report["results"][0]["status"] == "partial"
    assert report["results"][0]["done"] == ["brightness"]
    with pytest.raises(LookupError):
        manager.apply("Nope")


def test_store_ignores_broken_files_and_forgets_deleted_active(setup, tmp_path):
    manager, store, *_ = setup
    manager.capture("Work", {"viper-mock-001": {"lighting": True}})
    (tmp_path / "profiles" / "broken.json").write_text("{nope")
    (tmp_path / "profiles" / ".Work.json.tmp").write_text("{}")
    assert [p["name"] for p in store.list()] == ["Work"]
    store.set_active("Work")
    assert store.delete("Work") and store.active() is None
    assert not store.delete("Work")


def test_a_profile_finds_a_mouse_on_its_other_connection():
    """Saved over the cable, applied with the mouse on its dongle: another USB ID and serial,
    the same model key."""
    entry = {"id": "PM-WIRED", "remap_id": "razer:basilisk-v3-pro", "vid_pid": "1532:00aa"}
    other = {"id": "tartarus", "remap_id": "razer:tartarus-v2", "vid_pid": "1532:022b"}
    dongle = {"id": "PM-DONGLE", "remap_id": "razer:basilisk-v3-pro", "vid_pid": "1532:00ab"}
    assert ProfileManager._match(entry, [other, dongle]) is dongle
    # Saved by an older version, keyed by the cable's USB ID: found over the cable.
    old = {"id": "PM-WIRED", "remap_id": "1532:00aa", "vid_pid": "1532:00aa"}
    wired = dict(dongle, id="PM-2", vid_pid="1532:00aa")
    assert ProfileManager._match(old, [other, wired]) is wired
