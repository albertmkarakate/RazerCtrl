"""A wireless device's power settings: the sleep timer and the low-battery level.

The service tests use the stand-ins in fake_openrazer.py (the `razer` fixture); the API tests use
the mock devices. Neither reaches a real device.
"""

import pytest

from backend.src.power import check_idle_time, check_low_battery


@pytest.fixture(scope="module")
def client():
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from backend.src import main

    return TestClient(main.app, base_url="http://localhost:8000")


# ---- checking ------------------------------------------------------------------------------


def test_the_ranges_the_driver_keeps_are_allowed():
    assert check_idle_time(60) == 60 and check_idle_time(900) == 900
    assert check_low_battery(5) == 5 and check_low_battery(25) == 25


@pytest.mark.parametrize(
    "check, value, message",
    [
        (check_idle_time, 59, "1 to 15 minutes"),
        (check_idle_time, 901, "1 to 15 minutes"),
        (check_idle_time, 90.5, "whole number of seconds"),
        (check_idle_time, True, "whole number of seconds"),
        (check_low_battery, 4, "5% to 25%"),
        (check_low_battery, 26, "5% to 25%"),
        (check_low_battery, "15", "whole percent"),
    ],
)
def test_values_the_driver_would_change_are_refused(check, value, message):
    with pytest.raises(ValueError, match=message):
        check(value)


# ---- the OpenRazer service -----------------------------------------------------------------


def mouse(daemon):
    return daemon.devices[1]


def test_a_wireless_mouse_lists_and_reports_its_power_settings(razer):
    svc, _ = razer
    caps = {d["id"]: d["capabilities"] for d in svc.get_devices()}
    assert caps["MOUSE"]["has_idle_time"] and caps["MOUSE"]["has_low_battery_threshold"]
    assert not caps["PAD"]["has_idle_time"] and not caps["PAD"]["has_low_battery_threshold"]
    state = svc.get_device_state("MOUSE")
    assert (state["idle_time"], state["low_battery_threshold"]) == (120, 15)
    assert "idle_time" not in svc.get_device_state("PAD")


def test_the_power_settings_are_sent_to_the_device(razer):
    svc, daemon = razer
    assert svc.set_power("MOUSE", idle_time=600)
    assert (mouse(daemon).idle_time, mouse(daemon).low_battery_threshold) == (600, 15)
    assert svc.set_power("MOUSE", low_battery_threshold=20)
    assert svc.set_power("MOUSE", idle_time=300, low_battery_threshold=10)
    assert (mouse(daemon).idle_time, mouse(daemon).low_battery_threshold) == (300, 10)


def test_nothing_is_sent_when_either_setting_is_refused(razer):
    svc, daemon = razer
    with pytest.raises(ValueError, match="5% to 25%"):
        svc.set_power("MOUSE", idle_time=600, low_battery_threshold=50)
    assert mouse(daemon).idle_time == 120
    with pytest.raises(ValueError, match="Nothing to change"):
        svc.set_power("MOUSE")
    with pytest.raises(ValueError, match="has no sleep timer"):
        svc.set_power("PAD", idle_time=600)
    with pytest.raises(LookupError):
        svc.set_power("NOPE", idle_time=600)


# ---- the API, with the mock devices --------------------------------------------------------


def test_setting_the_power_settings(client):
    state = lambda: client.get("/api/device/viper-mock-001").json()  # noqa: E731
    before = state()
    assert (before["idle_time"], before["low_battery_threshold"]) == (300, 10)
    caps = {d["id"]: d["capabilities"] for d in client.get("/api/devices").json()}
    assert (
        caps["viper-mock-001"]["has_idle_time"] and not caps["tartarus-mock-001"]["has_idle_time"]
    )

    post = lambda **body: client.post("/api/power", json=body)  # noqa: E731
    try:
        assert (
            post(serial="viper-mock-001", idle_time=900, low_battery_threshold=25).status_code
            == 200
        )
        assert (state()["idle_time"], state()["low_battery_threshold"]) == (900, 25)

        refused = post(serial="viper-mock-001", idle_time=30)
        assert refused.status_code == 400 and "1 to 15 minutes" in refused.json()["detail"]
        assert post(serial="viper-mock-001", low_battery_threshold=30).status_code == 400
        assert post(serial="viper-mock-001").status_code == 400
        no_timer = post(serial="tartarus-mock-001", idle_time=600)
        assert no_timer.status_code == 400 and "has no sleep timer" in no_timer.json()["detail"]
        assert post(serial="nope", idle_time=600).status_code == 404
        assert state()["idle_time"] == 900
    finally:
        post(
            serial="viper-mock-001",
            idle_time=before["idle_time"],
            low_battery_threshold=before["low_battery_threshold"],
        )
