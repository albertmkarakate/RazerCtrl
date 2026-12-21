"""Battery rules, with a fake mouse whose battery the test sets, and setters that only note what
they're asked."""

import json

import pytest

from backend.src.battery_rules import BatteryRules, check_rule, default_rule

MOUSE = {
    "id": "PM123",
    "name": "Razer Basilisk V3 Pro",
    "remap_id": "razer:basilisk-v3-pro",
    "capabilities": {"has_battery": True},
}
KEYBOARD = {"id": "KB1", "name": "Keyboard", "capabilities": {"has_battery": False}}


class Mouse:
    def __init__(self):
        self.devices = [dict(MOUSE), KEYBOARD]
        self.state = {
            "battery": 80,
            "charging": False,
            "poll_rate": 1000,
            "brightness": 80,
            "idle_time": 600,
        }
        self.calls = []
        self.profiles = {"Saver": True, "Full": True}

    def device_state(self, device_id):
        assert device_id in {d["id"] for d in self.devices}
        return dict(self.state)

    def setter(self, name):
        def set_value(device_id, value):
            self.calls.append((name, device_id, value))
            self.state[name] = value

        return set_value

    def apply_profile(self, name):
        self.calls.append(("profile", name))
        if name not in self.profiles:
            raise LookupError("Profile not found")
        return {"name": name, "applied": self.profiles[name], "results": []}


@pytest.fixture
def setup(tmp_path):
    mouse = Mouse()

    def make():
        return BatteryRules(
            lambda: mouse.devices,
            mouse.device_state,
            set_poll_rate=mouse.setter("poll_rate"),
            set_brightness=mouse.setter("brightness"),
            set_idle_time=mouse.setter("idle_time"),
            apply_profile=mouse.apply_profile,
            path=tmp_path / "battery_rules.json",
        )

    return mouse, make


SAVER = {"poll_rate": 125, "brightness": 0, "idle_time": 120}


def rule(**changes):
    r = {"enabled": True, "low": 20, "high": 40, "saver": dict(SAVER)}
    r.update(changes)
    return r


def test_rules_are_checked():
    assert check_rule({}) == default_rule()
    full = check_rule(rule(back_profile="Full"))
    assert full["saver"] == {**SAVER, "profile": None} and full["back_profile"] == "Full"
    for bad, why in (
        (rule(low=30, high=35), "at least 10 points"),
        (rule(low=2), "5 to 80"),
        (rule(high=99), "15 to 95"),
        (rule(saver={"poll_rate": 300}), "polling rate"),
        (rule(saver={"brightness": 120}), "0 to 100"),
        (rule(saver={"idle_time": 30}), "sleep timer"),
        (rule(saver={"profile": "../x"}), "profile name"),
        (rule(saver={}), "at least one thing"),
        (rule(low="20"), "whole number"),
    ):
        with pytest.raises(ValueError, match=why):
            check_rule(bad)
    # Off, a rule needn't do anything yet.
    assert check_rule({"enabled": False, "saver": {}})["enabled"] is False


def test_the_saver_starts_when_low_and_ends_when_charged(setup):
    mouse, make = setup
    rules = make()
    assert rules.get("PM123") == {"rule": default_rule(), "status": {"active": False}}
    result = rules.put("PM123", rule())
    assert result["status"]["active"] is False and result["status"]["battery"] == 80
    assert mouse.calls == []

    mouse.state["battery"] = 21
    rules.check()
    assert mouse.calls == []
    mouse.state["battery"] = 20
    rules.check()
    assert mouse.calls == [
        ("poll_rate", "PM123", 125),
        ("brightness", "PM123", 0),
        ("idle_time", "PM123", 120),
    ]
    status = rules.get("PM123")["status"]
    assert status["active"] and status["level"] == 20
    assert status["saved"] == {"poll_rate": 1000, "brightness": 80, "idle_time": 600}
    assert status["done"] == ["polling 125 Hz", "lights off", "sleep after 2 min"]

    # Hovering between the levels changes nothing.
    mouse.calls.clear()
    for level in (25, 38, 40, 19):
        mouse.state["battery"] = level
        rules.check()
    assert mouse.calls == []
    # Above the high level, what it changed goes back.
    mouse.state["battery"] = 41
    rules.check()
    assert sorted(mouse.calls) == [
        ("brightness", "PM123", 80),
        ("idle_time", "PM123", 600),
        ("poll_rate", "PM123", 1000),
    ]
    status = rules.get("PM123")["status"]
    assert not status["active"] and status["reason"] == "back to 41%"


def test_charging_ends_it_and_keeps_it_off(setup):
    mouse, make = setup
    rules = make()
    mouse.state["battery"] = 10
    rules.put("PM123", rule())
    assert rules.get("PM123")["status"]["active"]
    mouse.state["charging"] = True
    rules.check()
    assert rules.get("PM123")["status"]["reason"] == "charging"
    mouse.calls.clear()
    rules.check()  # still low, but charging
    assert mouse.calls == [] and not rules.get("PM123")["status"]["active"]


def test_it_only_lowers_settings(setup):
    mouse, make = setup
    rules = make()
    mouse.state.update(battery=15, poll_rate=125, brightness=0)
    rules.put("PM123", rule())
    assert mouse.calls == [("idle_time", "PM123", 120)]
    assert rules.get("PM123")["status"]["saved"] == {"idle_time": 600}
    mouse.state["battery"] = 90
    rules.check()
    assert mouse.calls[-1] == ("idle_time", "PM123", 600)


def test_profiles_for_saving_and_after(setup):
    mouse, make = setup
    rules = make()
    mouse.state["battery"] = 15
    rules.put("PM123", rule(saver={"profile": "Saver"}, back_profile="Full"))
    assert mouse.calls == [("profile", "Saver")]
    assert rules.get("PM123")["status"]["done"] == ["profile “Saver”"]
    mouse.state["battery"] = 60
    rules.check()
    assert mouse.calls[-1] == ("profile", "Full")
    assert rules.get("PM123")["status"]["restored"] == ["profile “Full”"]


def test_problems_are_reported(setup):
    mouse, make = setup
    rules = make()

    def broken(device_id, value):
        raise ValueError("the mouse didn't answer")

    rules.set_poll_rate = broken
    mouse.state["battery"] = 15
    rules.put("PM123", rule(saver={"poll_rate": 125, "profile": "Gone"}))
    status = rules.get("PM123")["status"]
    assert status["active"]
    assert status["problems"] == [
        "Profile “Gone”: Profile not found",
        "polling 125 Hz: the mouse didn't answer",
    ]


def test_a_sleeping_mouse_is_left_alone(setup):
    mouse, make = setup
    rules = make()
    rules.put("PM123", rule())
    for reading in ({"battery": 0, "charging": False}, {"battery": None, "charging": None}):
        mouse.state.update(reading)
        rules.check()
    assert mouse.calls == []


def test_turning_the_rule_off_puts_things_back(setup):
    mouse, make = setup
    rules = make()
    mouse.state["battery"] = 15
    rules.put("PM123", rule())
    mouse.calls.clear()
    result = rules.put("PM123", rule(enabled=False))
    assert not result["status"]["active"]
    assert result["status"]["reason"] == "the battery saver was turned off"
    assert len(mouse.calls) == 3


def test_it_follows_the_mouse_to_its_other_connection_and_a_restart(setup, tmp_path):
    mouse, make = setup
    rules = make()
    mouse.state["battery"] = 15
    rules.put("PM123", rule())
    # Unplugged from the dongle, then on its cable: another serial, the same model.
    mouse.devices[0] = {**MOUSE, "id": "PM123-WIRED"}
    again = make()  # the app restarted meanwhile
    assert again.get("PM123-WIRED")["status"]["active"]
    mouse.state["charging"] = True
    mouse.calls.clear()
    again.check()
    assert {c[1] for c in mouse.calls} == {"PM123-WIRED"}
    saved = json.loads((tmp_path / "battery_rules.json").read_text())
    assert saved["rules"]["razer:basilisk-v3-pro"]["low"] == 20


def test_refusals_and_a_damaged_file(setup, tmp_path):
    mouse, make = setup
    rules = make()
    with pytest.raises(LookupError):
        rules.get("nope")
    with pytest.raises(ValueError, match="has no battery"):
        rules.put("KB1", rule())
    (tmp_path / "battery_rules.json").write_text("{not json")
    assert make().rules == {}
    (tmp_path / "battery_rules.json").write_text(
        json.dumps({"rules": {"x": {"low": 50, "high": 52}}, "status": {"x": {"active": True}}})
    )
    damaged = make()
    assert damaged.rules == {} and damaged.status == {}


def test_nothing_is_asked_without_a_rule_on(setup):
    mouse, make = setup
    rules = make()
    asked = []
    rules.list_devices = lambda: asked.append(1) or mouse.devices
    rules.check()
    rules.rules["razer:basilisk-v3-pro"] = check_rule(rule(enabled=False))
    rules.check()
    assert asked == []


def test_mock_mode_keeps_rules_in_memory(setup, tmp_path):
    mouse, make = setup
    rules = make()
    rules.persist = False
    rules.put("PM123", rule())
    assert not (tmp_path / "battery_rules.json").exists()


def test_the_loop_checks_every_interval(setup):
    mouse, make = setup
    rules = make()
    rules.interval = 0.01
    mouse.state["battery"] = 15
    rules.rules[BatteryRules.key(MOUSE)] = check_rule(rule())
    rules.start()
    try:
        for _ in range(200):
            if rules.status.get("razer:basilisk-v3-pro", {}).get("active"):
                break
            import time

            time.sleep(0.01)
    finally:
        rules.shutdown()
    assert rules.status["razer:basilisk-v3-pro"]["active"]
