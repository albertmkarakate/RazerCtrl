"""Bindings that change a device (device_actions.py), on the mock devices and the fake
OpenRazer daemon: nothing reaches a real device."""

import pytest

from backend.src.device_actions import DeviceActions
from backend.src.engine.drivers.openrazer_stub import OpenRazerService
from backend.src.profiles import ProfileManager, ProfileStore

MOUSE, KEYBOARD = "viper-mock-001", "blackwidow-mock-001"
ON_MOUSE, ON_KEYBOARD = f"razer:{MOUSE}", f"razer:{KEYBOARD}"


class Profiles:
    """Stands in for the ProfileManager: the saved profiles' names, the active one, and the
    ones applied."""

    def __init__(self, names, active=None, connected=True):
        self.names, self.active_name, self.connected = names, active, connected
        self.applied = []
        self.store = self

    def list(self):
        return [{"name": n} for n in self.names]

    def active(self):
        return {"name": self.active_name} if self.active_name else None

    def apply(self, name):
        self.applied.append(name)
        if self.connected:
            self.active_name = name
        return {"name": name, "applied": self.connected, "results": []}


@pytest.fixture
def mock():
    return OpenRazerService()


def make(service, profiles=None, devices=None):
    """Device actions on the service's devices, each with a remap key of razer:<its id>."""

    class Engine:
        def __getattr__(self, name):
            return getattr(service, name)

        def get_devices(self):
            found = service.get_devices() if devices is None else devices
            return [dict(d, remap_id=f"razer:{d['id']}") for d in found]

    return DeviceActions(Engine(), profiles or Profiles([]))


def stage(mock):
    return mock.get_device_state(MOUSE)["dpi_stages"]["active"]


# ---- DPI -------------------------------------------------------------------------------------


def test_dpi_steps_through_the_mouses_stages(mock):
    actions = make(mock)
    assert stage(mock) == 2
    assert actions(ON_MOUSE, "DPI Up") == "Razer Viper Ultimate: DPI stage 3 of 5 (3200 DPI)"
    for _ in range(3):
        actions(ON_MOUSE, "DPI Down")
    assert stage(mock) == 1  # it stops at the first stage
    actions(ON_MOUSE, "Sensitivity Stage 5")
    assert stage(mock) == 5
    actions(ON_MOUSE, "DPI Up")
    assert stage(mock) == 5  # and at the last
    actions(ON_MOUSE, "DPI Cycle")
    assert stage(mock) == 1  # cycling goes round
    assert mock.get_device_state(MOUSE)["dpi"] == [800, 800]


def test_dpi_on_a_keyboard_changes_the_mouse(mock):
    make(mock)(ON_KEYBOARD, "DPI Up")
    assert stage(mock) == 3


def test_dpi_needs_a_mouse_with_stages(mock):
    keyboards = [d for d in mock.get_devices() if d["id"] == KEYBOARD]
    with pytest.raises(LookupError, match="No connected mouse has DPI stages"):
        make(mock, devices=keyboards)(ON_KEYBOARD, "DPI Up")


def test_a_stage_the_mouse_doesnt_have(mock):
    mock.set_performance(MOUSE, None, None, None, dpi_stage=1, dpi_stages=[[400, 400], [800, 800]])
    with pytest.raises(ValueError, match="has 2 DPI stages"):
        make(mock)(ON_MOUSE, "Sensitivity Stage 3")
    assert stage(mock) == 1


# ---- Smart Reel, through the OpenRazer service -----------------------------------------------


def test_smart_reel_toggles_on_the_mouse(razer):
    service, daemon = razer
    mouse = next(d for d in daemon.devices if d.type == "mouse")
    assert service.get_devices()[1]["capabilities"]["has_smart_reel"]
    actions = make(service)
    assert actions("razer:PAD", "Smart Reel Toggle") == "Razer Viper: Smart Reel on"
    assert mouse.scroll_smart_reel is True
    assert service.get_device_state("MOUSE")["smart_reel"] is True
    assert actions("razer:MOUSE", "Smart Reel Toggle") == "Razer Viper: Smart Reel off"
    assert mouse.scroll_smart_reel is False


def test_smart_reel_needs_a_mouse_with_it(mock):
    with pytest.raises(LookupError, match="No connected mouse has Smart Reel"):
        make(mock)(ON_MOUSE, "Smart Reel Toggle")


# ---- lighting --------------------------------------------------------------------------------


def brightness(mock, serial=KEYBOARD):
    return mock.get_device_state(serial)["brightness"]


def test_brightness_steps_and_stays_in_range(mock):
    actions = make(mock)
    assert actions(ON_KEYBOARD, "Brightness Up (Device)") == (
        "Razer BlackWidow V3 Pro: brightness 85%"
    )
    for _ in range(2):
        actions(ON_KEYBOARD, "Brightness Up (Device)")
    assert brightness(mock) == 100
    for _ in range(11):
        actions(ON_KEYBOARD, "Brightness Down (Device)")
    assert brightness(mock) == 0


def test_lighting_changes_the_controls_own_device(mock):
    make(mock)(ON_MOUSE, "Brightness Down (Device)")
    assert brightness(mock, MOUSE) == 65 and brightness(mock) == 75


def test_toggle_lighting_turns_it_off_and_back_on_as_it_was(mock):
    actions = make(mock)
    actions(ON_KEYBOARD, "Toggle Lighting On/Off")
    assert brightness(mock) == 0
    actions(ON_KEYBOARD, "Toggle Lighting On/Off")
    assert brightness(mock) == 75
    # Off before the app knew it: back on at full brightness.
    mock.set_brightness(KEYBOARD, 0)
    actions(ON_KEYBOARD, "Toggle Lighting On/Off")
    assert brightness(mock) == 100


def test_lighting_needs_the_device_and_its_lights(mock):
    with pytest.raises(LookupError, match="isn't connected"):
        make(mock)("razer:gone", "Brightness Up (Device)")
    keyboard = next(d for d in mock.get_devices() if d["id"] == KEYBOARD)
    dark = [dict(keyboard, capabilities=dict(keyboard["capabilities"], has_brightness=False))]
    with pytest.raises(LookupError, match="has no lighting brightness"):
        make(mock, devices=dark)(ON_KEYBOARD, "Toggle Lighting On/Off")


def test_lighting_cycle_steps_through_the_devices_effects(mock):
    mock.set_lighting(KEYBOARD, "matrix", "static", "#ff0000", 2, "right")
    actions = make(mock)
    looks = [actions(ON_KEYBOARD, "Lighting Profile Cycle") for _ in range(7)]
    assert looks == [
        f"Razer BlackWidow V3 Pro: {effect} lighting"
        for effect in ("breath", "spectrum", "wave", "reactive", "starlight", "ripple", "static")
    ]
    # Its colour stays.
    assert mock.get_lighting(KEYBOARD)["matrix"]["colour_hex"] == "#ff0000"


def test_lighting_cycle_starts_over_from_per_key_colours(mock):
    mock.set_frame(KEYBOARD, [["#00ff00"] * 22 for _ in range(6)])
    make(mock)(ON_KEYBOARD, "Lighting Profile Cycle")
    assert mock.get_lighting(KEYBOARD)["matrix"]["effect"] == "static"


# ---- profiles --------------------------------------------------------------------------------


def test_profile_actions_apply_profiles_in_the_pages_order(mock):
    profiles = Profiles(["Desk", "Games", "Work"], active="Games")
    actions = make(mock, profiles)
    assert actions(ON_MOUSE, "Profile Cycle") == "applied profile 'Work'"
    actions(ON_MOUSE, "Profile Cycle")
    actions(ON_MOUSE, "Profile 2")
    assert profiles.applied == ["Work", "Desk", "Games"]
    with pytest.raises(LookupError, match="There's no profile 4: 3 are saved"):
        actions(ON_MOUSE, "Profile 4")


def test_profile_cycle_starts_at_the_first(mock):
    profiles = Profiles(["Desk", "Games"])
    make(mock, profiles)(ON_MOUSE, "Profile Cycle")
    assert profiles.applied == ["Desk"]


def test_profile_actions_need_a_profile_and_its_devices(mock):
    with pytest.raises(LookupError, match="There are no saved profiles"):
        make(mock)(ON_MOUSE, "Profile Cycle")
    with pytest.raises(LookupError, match="None of the devices in profile 'Desk' is connected"):
        make(mock, Profiles(["Desk"], connected=False))(ON_MOUSE, "Profile 1")


def test_profile_actions_with_the_real_profiles(mock, tmp_path):
    # The ProfileManager as the app makes it: Profile 2 is the second on the Profiles page.
    store = ProfileStore(tmp_path / "profiles", tmp_path / "active.json")
    profiles = ProfileManager(store, mock, None, mock.get_devices, False)
    for name, level in (("b-dim", 20), ("a-bright", 90)):
        mock.set_brightness(KEYBOARD, level)
        profiles.capture(name, {KEYBOARD: {"lighting": True}})
    mock.set_brightness(KEYBOARD, 50)
    actions = make(mock, profiles)
    actions(ON_KEYBOARD, "Profile 2")
    assert brightness(mock) == 20 and store.active()["name"] == "b-dim"
    actions(ON_KEYBOARD, "Profile Cycle")
    assert brightness(mock) == 90 and store.active()["name"] == "a-bright"


def test_an_unknown_action(mock):
    with pytest.raises(ValueError, match="Unknown action"):
        make(mock)(ON_MOUSE, "Launch Application")
