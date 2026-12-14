"""The HTTP API in mock mode: devices, the request guard, profiles and audio."""

import pytest

pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from backend.src import main  # noqa: E402


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app, base_url="http://localhost:8000")


def test_health_and_devices(client):
    assert client.get("/api/health").json()["mode"] == "mock"
    ids = [d["id"] for d in client.get("/api/devices").json()]
    assert "viper-mock-001" in ids


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Host": "evil.example"},
        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"},
    ],
)
def test_other_websites_are_refused(client, headers):
    assert client.get("/api/devices", headers=headers).status_code == 403
    response = client.put("/api/audio/output/mock.speakers", json={"muted": True}, headers=headers)
    assert response.status_code == 403


def test_the_app_itself_is_allowed(client):
    assert (
        client.get("/api/devices", headers={"Origin": "http://localhost:5173"}).status_code == 200
    )


def test_current_lighting(client):
    viper = client.get("/api/lighting/viper-mock-001").json()
    assert viper["matrix"]["effect"] == "static" and viper["matrix"]["colour_hex"] == "#44d62c"
    assert client.get("/api/lighting/blackwidow-mock-001").json()["matrix"]["effect"] == "spectrum"
    assert client.get("/api/lighting/nope").status_code == 404
    assert client.get("/api/lighting/input:3554:fa08").status_code == 404
    cross_site = client.get(
        "/api/lighting/viper-mock-001", headers={"Origin": "https://evil.example"}
    )
    assert cross_site.status_code == 403


def test_the_profile_lights_are_listed(client):
    state = client.get("/api/device/tartarus-mock-001").json()
    assert state["profile_leds"] == {"red": False, "green": False, "blue": True}
    assert "profile_leds" not in client.get("/api/device/viper-mock-001").json()


def test_per_key_colours(client):
    sizes = {d["id"]: d["capabilities"]["matrix"] for d in client.get("/api/devices").json()}
    assert sizes["tartarus-mock-001"] == [4, 6] and sizes["viper-mock-001"] is None

    frame = [["#FF0000"] + ["#44d62c"] * 5 for _ in range(4)]
    url = "/api/lighting/tartarus-mock-001/frame"
    assert client.put(url, json={"frame": frame}).status_code == 200
    shown = client.get("/api/lighting/tartarus-mock-001").json()["matrix"]
    assert shown == {"effect": "custom", "frame": [[c.lower() for c in row] for row in frame]}

    too_small = client.put(url, json={"frame": frame[:3]})
    assert too_small.status_code == 400 and "4 rows of 6 colours" in too_small.json()["detail"]
    no_leds = client.put("/api/lighting/viper-mock-001/frame", json={"frame": [["#ffffff"]]})
    assert no_leds.status_code == 400 and "no per-key lighting" in no_leds.json()["detail"]
    assert client.put("/api/lighting/nope/frame", json={"frame": frame}).status_code == 404
    cross_site = client.put(url, json={"frame": frame}, headers={"Origin": "https://evil.example"})
    assert cross_site.status_code == 403

    # An effect on the main LEDs replaces the per-key colours.
    body = {"serial": "tartarus-mock-001", "effect": "spectrum"}
    assert client.post("/api/lighting", json=body).status_code == 200
    assert client.get("/api/lighting/tartarus-mock-001").json()["matrix"]["effect"] == "spectrum"


def test_editing_dpi_stages(client):
    def state():
        return client.get("/api/device/viper-mock-001").json()

    def post(**body):
        return client.post("/api/performance", json={"serial": "viper-mock-001", **body})

    before = state()["dpi_stages"]
    assert before["active"] == 2
    try:
        # Edited stages keep the active stage, and the mouse moves to its new DPI.
        edited = [[400, 400], [1800, 1800], [3200, 3200]]
        assert post(dpi_stages=edited).status_code == 200
        assert state()["dpi_stages"] == {"active": 2, "stages": edited}
        assert state()["dpi"] == [1800, 1800]
        # Removing the active (last) stage moves to the new last one, unless one is chosen.
        assert post(dpi_stages=edited[:1]).status_code == 200
        assert state()["dpi_stages"]["active"] == 1
        assert post(dpi_stages=edited, dpi_stage=3).status_code == 200
        assert state()["dpi"] == [3200, 3200]

        for bad in ([], [[800, 800]] * 6, [[50, 50]], [[800, 25000]], [[800]], [["a", "b"]]):
            response = post(dpi_stages=bad)
            assert response.status_code in (400, 422), bad
        assert post(dpi_stages=edited, dpi_stage=4).json()["detail"] == (
            "DPI stage must be between 1 and 3"
        )
        assert "between 100 and 20000" in post(dpi_stages=[[50, 50]]).json()["detail"]
        assert state()["dpi_stages"] == {"active": 3, "stages": edited}  # unchanged
        keyboard = client.post(
            "/api/performance", json={"serial": "blackwidow-mock-001", "dpi_stages": edited}
        )
        assert keyboard.status_code == 400
    finally:
        post(dpi_stages=before["stages"], dpi_stage=before["active"])


def test_profiles(client):
    body = {"name": "API test", "devices": {"viper-mock-001": {"lighting": True}}}
    assert client.post("/api/profiles", json=body).status_code == 200
    assert client.post("/api/profiles", json=body).status_code == 409
    names = [p["name"] for p in client.get("/api/profiles").json()["profiles"]]
    assert "API test" in names
    report = client.post("/api/profiles/API test/apply").json()
    assert report["applied"]
    assert client.get("/api/profiles").json()["active"]["name"] == "API test"
    assert client.get("/api/profiles/.hidden").status_code == 400
    assert client.delete("/api/profiles/API test").status_code == 200
    assert client.delete("/api/profiles/API test").status_code == 404


def test_audio_in_mock_mode(client):
    state = client.get("/api/audio").json()
    assert state["available"] and "mock" in state["server"]
    changed = client.put("/api/audio/output/mock.speakers", json={"default": True}).json()
    assert next(o for o in changed["outputs"] if o["id"] == "mock.speakers")["default"]
    assert client.put("/api/audio/playback/999", json={"muted": True}).status_code == 404
    assert client.put("/api/audio/output/mock.speakers", json={"volume": 500}).status_code == 400


def test_system_readings(client):
    stats = client.get("/api/system/stats").json()
    assert {"cpu", "gpus", "fans", "drives", "memory", "power"} <= set(stats)
    assert "hostname" in client.get("/api/system/info").json()


def test_remapping_is_off_in_mock_mode(client):
    assert client.get("/api/remap/1234:5678").status_code == 503
    assert client.post("/api/remap/1234:5678/detect", json={}).status_code == 503


@pytest.fixture
def remapping(monkeypatch, tmp_path):
    """Remapping switched on, with a remapper of its own that finds no devices."""
    pytest.importorskip("evdev")
    from backend.src import input_devices, remapper

    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    manager = remapper.RemapManager(path=tmp_path / "remaps.json")
    monkeypatch.setattr(main, "REMAP_ENABLED", True)
    monkeypatch.setattr(main, "remap_manager", manager)
    return manager


def test_detect_what_a_control_sends(client, remapping, monkeypatch):
    calls = []

    def detect(key, seconds):
        calls.append((key, seconds))
        return {"code": "KEY_V", "presses": ["KEY_V"]}

    # Nothing connected: the real detect says so.
    assert client.post("/api/remap/1234:5678/detect", json={}).status_code == 404
    monkeypatch.setattr(remapping, "detect", detect)
    found = client.post("/api/remap/1234:5678/detect", json={"seconds": 2})
    assert found.json() == {"code": "KEY_V", "presses": ["KEY_V"]}
    assert calls == [("1234:5678", 2.0)]
    assert client.post("/api/remap/1234:5678/detect", json={"seconds": 60}).status_code == 422
    assert client.post("/api/remap/not-a-device/detect", json={}).status_code == 400


def test_what_controls_send_is_saved_with_the_remap(client, remapping):
    body = {"enabled": False, "bindings": {"KEY_V": "key:KEY_B"}, "sends": {"side-btn-2": "KEY_V"}}
    assert client.put("/api/remap/1234:5678", json=body).json()["sends"] == {"side-btn-2": "KEY_V"}
    kept = client.put("/api/remap/1234:5678", json={"enabled": False, "bindings": {}})
    assert kept.json()["sends"] == {"side-btn-2": "KEY_V"}
    bad = dict(body, sends={"side-btn-2": "STICK_LEFT"})
    assert client.put("/api/remap/1234:5678", json=bad).status_code == 400
    assert client.get("/api/remap/1234:5678").json()["sends"] == {"side-btn-2": "KEY_V"}
