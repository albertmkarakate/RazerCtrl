"""Saving and applying profiles, with the mock devices and a fake remapper."""

import json

import pytest

from backend.src import input_devices
from backend.src.engine import Engine
from backend.src.engine.drivers import keyboard_lighting as kl
from backend.src.engine.drivers.openrazer_stub import OpenRazerService
from backend.src.profiles import ProfileManager, ProfileStore, check_name
from backend.tests.test_keyboard_lighting import FakeKeyboard, Quiet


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
        "idle_time": 300,
        "low_battery_threshold": 10,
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
    razer.set_power("viper-mock-001", 900, 25)
    remaps.configs.clear()

    connected["devices"] = [d for d in razer.get_devices() if d["id"] == "viper-mock-001"]
    report = manager.apply("Work")
    assert report["applied"]
    viper, keyboard = report["results"]
    assert viper["status"] == "applied" and viper["problems"] == []
    assert set(viper["done"]) == {"lighting", "brightness", "performance", "power", "bindings"}
    assert keyboard["status"] == "skipped"
    state = razer.get_device_state("viper-mock-001")
    assert state["dpi"] == [1600, 1600] and state["poll_rate"] == 1000 and state["brightness"] == 75
    assert state["idle_time"] == 300 and state["low_battery_threshold"] == 10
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


def test_power_settings_the_app_cant_set_are_left_out(setup):
    """The driver can report a level outside the range the app sets (it rounds), so saving it
    would make the profile fail to apply. It's named instead."""
    manager, store, razer, *_ = setup
    razer._state["viper-mock-001"]["low_battery_threshold"] = 4
    profile = manager.capture("Low", {"viper-mock-001": {"performance": True}})
    entry = profile["devices"][0]
    assert entry["performance"]["idle_time"] == 300
    assert "low_battery_threshold" not in entry["performance"]
    assert entry["notes"] == [
        "The low-battery warning is at 4%, which the app can't set, so it isn't saved."
    ]


def test_power_settings_a_device_lacks_are_a_problem(setup):
    manager, store, razer, *_ = setup
    manager.capture("Pad", {"tartarus-mock-001": {"lighting": True}})
    profile = store.get("Pad")
    profile["devices"][0]["performance"] = {"idle_time": 300}
    store.write(profile)
    result = manager.apply("Pad")["results"][0]
    assert result["status"] == "partial" and result["done"] == ["lighting", "brightness"]
    assert result["problems"] == ["Power settings: Razer Tartarus V2 has no sleep timer"]


def test_the_mock_k587s_lighting_and_screen_saver_setting(setup):
    manager, store, razer, *_ = setup
    profile = manager.capture("Keys", {"redragon-mock-001": {"lighting": True}})
    entry = profile["devices"][0]
    assert entry["lighting"]["matrix"]["effect"] == "onboard"
    assert entry["brightness"] == 100 and entry["screensaver_off"] is True

    razer.set_lighting("redragon-mock-001", "matrix", "static", "#ff0000", 2, "right")
    razer.set_screensaver_off("redragon-mock-001", False)
    result = manager.apply("Keys")["results"][0]
    assert result["status"] == "applied"
    assert result["done"] == ["lighting", "brightness", "lights off while locked"]
    assert razer.get_lighting("redragon-mock-001")["matrix"]["effect"] == "onboard"
    assert razer.get_device_state("redragon-mock-001")["lights_off_with_screensaver"] is True


@pytest.fixture
def k587(tmp_path, monkeypatch):
    """A profile manager that sees the K587 PRO on its cable, lit by the app's own driver with a
    fake keyboard behind it, as main.py wires it."""
    keyboard = FakeKeyboard()
    lighting = kl.KeyboardLighting(
        path=tmp_path / "keyboard_lighting.json", open_link=keyboard.open, find=keyboard.find
    )
    lighting.screensaver = Quiet()
    lighting.tick(0.0)
    remaps = FakeRemaps()
    K587 = "input:redragon-k587-pro"

    def devices():
        return [
            {
                "id": K587,
                "remap_id": K587,
                "vid_pid": "258a:010c",
                "name": "Redragon K587 PRO",
                "type": "keyboard",
                "capabilities": {"has_remap": False, **lighting.capabilities("redragon-k587-pro")},
            }
        ]

    manager = ProfileManager(
        ProfileStore(tmp_path / "profiles", tmp_path / "state.json"),
        Engine([lighting], OpenRazerService(), remaps),
        remaps,
        devices,
        True,
    )
    monkeypatch.setattr(input_devices, "get_device_state", lambda serial: {"serial": serial})
    return manager, lighting, keyboard, K587


def test_the_k587s_own_lighting_is_saved_and_put_back(k587):
    manager, lighting, keyboard, K587 = k587
    lighting.set_lighting(K587, "matrix", "breath", "#FF8800", 3, "left")
    lighting.set_brightness(K587, 40)
    lighting.set_screensaver_off(K587, False)
    profile = manager.capture("Keys", {K587: {"lighting": True}})
    entry = profile["devices"][0]
    assert entry["lighting"] == {
        "matrix": {"effect": "breath", "colour_hex": "#ff8800", "speed": 3, "direction": "left"}
    }
    assert entry["brightness"] == 40 and entry["screensaver_off"] is False

    lighting.set_lighting(K587, "matrix", "onboard", "#ffffff", 2, "right")
    lighting.set_brightness(K587, 100)
    lighting.set_screensaver_off(K587, True)
    result = manager.apply("Keys")["results"][0]
    assert result["status"] == "applied"
    assert result["done"] == ["lighting", "brightness", "lights off while locked"]
    assert lighting.get_lighting(K587) == {"matrix": entry["lighting"]["matrix"]}
    assert lighting.state(K587) == {"brightness": 40, "lights_off_with_screensaver": False}


def test_the_k587s_per_key_colours(k587):
    manager, lighting, keyboard, K587 = k587
    frame = [["#00ff00"] * 21 for _ in range(6)]
    lighting.set_frame(K587, frame)
    manager.capture("Keys", {K587: {"lighting": True}})
    lighting.set_lighting(K587, "matrix", "static", "#ff0000", 2, "right")
    assert manager.apply("Keys")["results"][0]["status"] == "applied"
    assert lighting.get_lighting(K587) == {"matrix": {"effect": "custom", "frame": frame}}


def test_the_k587_off_its_cable_says_why_once(k587):
    manager, lighting, keyboard, K587 = k587
    lighting.set_lighting(K587, "matrix", "static", "#ff0000", 2, "right")
    manager.capture("Keys", {K587: {"lighting": True}})
    keyboard.broken, keyboard.node = True, None  # the cable is out: on Bluetooth or its dongle
    lighting.tick(3.0)
    assert lighting.link_status("redragon-k587-pro") == "unplugged"
    result = manager.apply("Keys")["results"][0]
    assert result["status"] == "failed" and result["done"] == []
    assert result["problems"] == [f"Lighting: {kl.NOTES['unplugged']}"]
    with pytest.raises(ValueError, match="Nothing to save"):
        manager.capture("Bluetooth", {K587: {"lighting": True}})


def test_a_profile_keeps_the_sound_effects(setup, tmp_path):
    from backend.src.sound_effects import SoundEffects

    manager, store, *_ = setup
    effects = SoundEffects(folder=tmp_path / "fx", units=tmp_path / "units", mock=True)
    manager.sound = lambda: effects
    effects.change(eq={"enabled": True, "preset": "bass"}, crossfeed={"enabled": True})
    # Sound alone is enough for a profile.
    profile = manager.capture("Loud", {}, sound=True)
    assert profile["devices"] == [] and profile["sound"]["eq"]["preset"] == "bass"
    assert store.get("Loud")["sound"]["crossfeed"]["enabled"]

    effects.change(eq={"enabled": False, "preset": "flat"}, crossfeed={"enabled": False})
    report = manager.apply("Loud")
    assert report["applied"]
    assert report["results"] == [
        {
            "id": "sound",
            "name": "Sound effects",
            "status": "applied",
            "done": ["equalizer, crossfeed on"],
            "problems": [],
        }
    ]
    assert effects.settings["eq"]["enabled"] and effects.settings["eq"]["preset"] == "bass"

    # Without the effects here, it says so and nothing counts as applied.
    manager.sound = lambda: None
    report = manager.apply("Loud")
    assert not report["applied"] and report["results"][0]["status"] == "failed"
    with pytest.raises(ValueError, match="Nothing to save"):
        manager.capture("Empty", {}, sound=True)
