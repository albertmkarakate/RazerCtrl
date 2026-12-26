"""The HTTP API in mock mode: devices, the request guard, profiles and audio."""

import pytest

from backend.src import main
from backend.tests.client import api_client


@pytest.fixture(scope="module")
def client():
    return api_client()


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


def test_sound_effects_in_mock_mode(client):
    import base64

    from backend.tests.test_sound_effects import AUTOEQ, wav

    state = client.get("/api/audio/effects").json()
    assert state["mock"] and state["available"] and len(state["bands"]) == 10
    on = client.put(
        "/api/audio/effects",
        json={"output": "mock.headset", "eq": {"enabled": True, "preset": "voice"}},
    ).json()
    assert on["eq"]["enabled"] and on["eq"]["preset"] == "voice" and on["running"]
    assert on["output"] == "mock.headset"
    # Only what's sent changes.
    again = client.put("/api/audio/effects", json={"crossfeed": {"strength": "light"}}).json()
    assert again["eq"]["enabled"] and again["crossfeed"] == {"enabled": False, "strength": "light"}
    bad = client.put("/api/audio/effects", json={"eq": {"gains": [40] * 10}})
    assert bad.status_code == 400
    assert client.put("/api/audio/effects", json={"eq": {"preset": "x"}}).status_code == 404

    saved = client.post("/api/audio/effects/presets", json={"name": "API preset"}).json()
    assert saved["eq"]["preset"] == "API preset"
    assert client.delete("/api/audio/effects/presets/API preset").status_code == 200
    assert client.delete("/api/audio/effects/presets/API preset").status_code == 404

    # Not taken for an output named "effects" by the audio route.
    corrected = client.put(
        "/api/audio/effects/correction", json={"name": "Cans", "text": AUTOEQ}
    ).json()
    assert corrected["correction"]["name"] == "Cans"
    bad = client.put("/api/audio/effects/correction", json={"text": "GraphicEQ: 20 -1"})
    assert bad.status_code == 400
    assert client.delete("/api/audio/effects/correction").json()["correction"] is None

    data = base64.b64encode(wav(14)).decode()
    assert (
        client.post("/api/audio/effects/hrir", json={"name": "a.wav", "data": data}).status_code
        == 200
    )
    assert (
        client.post("/api/audio/effects/hrir", json={"name": "a.wav", "data": "%%%"}).status_code
        == 400
    )
    assert client.post("/api/audio/effects/others/pipewire.service/off").status_code == 404

    quality = client.get("/api/audio/quality").json()
    assert quality["outputs"][0]["music_rates"] == [44100, 48000, 96000]
    assert (
        client.put("/api/audio/quality", json={"match": True, "rates": [48000]}).status_code == 400
    )
    assert client.put("/api/audio/quality", json={"match": True, "rates": [44100, 48000]}).json()[
        "match"
    ]
    assert not client.put("/api/audio/quality", json={"match": False}).json()["match"]
    client.put("/api/audio/effects", json={"eq": {"enabled": False}})


def test_battery_rules_in_mock_mode(client):
    mouse = main.razer._state["viper-mock-001"]
    before = dict(mouse)
    try:
        assert client.get("/api/battery-rules/viper-mock-001").json()["status"] == {"active": False}
        assert client.get("/api/battery-rules/blackwidow-mock-001").status_code == 400
        assert client.get("/api/battery-rules/nope").status_code == 404
        bad = {"enabled": True, "low": 30, "high": 35, "saver": {"poll_rate": 125}}
        assert client.put("/api/battery-rules/viper-mock-001", json=bad).status_code == 400

        mouse.update(battery=15, charging=False, poll_rate=1000, brightness=70)
        rule = {
            "enabled": True,
            "low": 20,
            "high": 40,
            "saver": {"poll_rate": 125, "brightness": 0},
        }
        result = client.put("/api/battery-rules/viper-mock-001", json=rule).json()
        assert result["status"]["active"] and result["status"]["level"] == 15
        assert mouse["poll_rate"] == 125 and mouse["brightness"] == 0
        # Turned off, it puts back what it changed.
        result = client.put(
            "/api/battery-rules/viper-mock-001", json={**rule, "enabled": False}
        ).json()
        assert not result["status"]["active"]
        assert mouse["poll_rate"] == 1000 and mouse["brightness"] == 70
    finally:
        mouse.clear()
        mouse.update(before)
        main.battery_rules.rules.clear()
        main.battery_rules.status.clear()


def test_power_mode_in_mock_mode(client):
    try:
        state = client.get("/api/power-mode").json()
        assert state["available"] and state["profile"] == "balanced"
        assert state["holdable"] == ["performance", "power-saver"]
        assert client.put("/api/power-mode", json={"profile": "performance"}).json()["profile"] == (
            "performance"
        )
        assert client.put("/api/power-mode", json={"profile": "turbo"}).status_code == 400
    finally:
        client.put("/api/power-mode", json={"profile": "balanced"})


def test_gpu_in_mock_mode(client):
    try:
        state = client.get("/api/gpu").json()
        assert state["available"] and state["name"] == "AMD Radeon RX 6700 XT (mock)"
        change = {"changes": {"power_cap": 180}}
        assert client.post("/api/gpu/settings", json=change).json() == {"revert_in": 5}
        # LACT takes one change at a time, until it's kept or undone.
        assert client.post("/api/gpu/settings", json=change).status_code == 409
        kept = client.post("/api/gpu/confirm", json={"keep": True}).json()
        assert kept["power_cap"]["set"] == 180.0 and kept["pending_seconds"] == 0
        change = {"changes": {"core_clock": 2600, "voltage_offset": -50}}
        assert client.post("/api/gpu/settings", json=change).json() == {"revert_in": 5}
        undone = client.post("/api/gpu/confirm", json={"keep": False}).json()
        assert undone["clocks"]["core_clock"]["set"] is None
        bad = {"changes": {"voltage_offset": 25}}
        assert client.post("/api/gpu/settings", json=bad).status_code == 400
        bad = {"changes": {"performance_level": "turbo"}}
        assert client.post("/api/gpu/settings", json=bad).status_code == 400
        assert client.post("/api/gpu/confirm", json={"keep": True}).status_code == 409

        state = client.post("/api/gpu/profiles", json={"name": "Gaming"}).json()
        assert state["profiles"]["current"] == "Gaming"
        assert (
            client.put("/api/gpu/profile", json={"name": None}).json()["profiles"]["current"]
            is None
        )
        assert client.delete("/api/gpu/profiles/Gaming").json()["profiles"]["names"] == []
    finally:
        main.gpu.link = main.MockLactLink()


def test_thermal_mode_in_mock_mode(client):
    try:
        state = client.get("/api/thermal-mode").json()
        assert state["available"] and state["profile"] == "balanced-performance"
        quiet = client.put("/api/thermal-mode", json={"profile": "quiet"}).json()
        assert quiet["profile"] == "quiet" and quiet["remembered"] == "quiet"
        assert client.put("/api/thermal-mode", json={"profile": "custom"}).status_code == 400
    finally:
        main.thermal_modes.profile = "balanced-performance"
        main.thermal_modes.kept = None


def test_app_rules_in_mock_mode(client):
    rule = {"when": {"kind": "program", "name": "ctrl-test-nothing"}, "game_mode": True}
    try:
        assert client.get("/api/app-rules").json() == {"rules": [], "status": {"active": False}}
        state = client.put("/api/app-rules", json={"rules": [rule]}).json()
        assert state["rules"][0]["when"] == rule["when"] and state["rules"][0]["enabled"]
        assert state["status"] == {"active": False}
        bad = {"rules": [{"when": {"kind": "program", "name": "x"}}]}
        assert client.put("/api/app-rules", json=bad).status_code == 400
        apps = client.get("/api/app-rules/apps").json()
        assert isinstance(apps["running"], list) and isinstance(apps["steam"], list)
    finally:
        client.put("/api/app-rules", json={"rules": []})


def test_game_mode_in_mock_mode(client):
    url = "/api/remap/redragon-k587-pro/game-mode"
    try:
        state = client.put(url, json={"enabled": True, "block": ["meta"]}).json()
        assert state["game_mode"] == {"enabled": True, "block": ["meta"]}
        assert state["active"] and not state["enabled"]
        assert client.put(url, json={"enabled": True, "block": ["nope"]}).status_code == 400
        assert client.put("/api/remap/bad key/game-mode", json={}).status_code == 400
    finally:
        client.put(url, json={"enabled": False})
    assert not client.get("/api/remap/redragon-k587-pro").json()["active"]


def test_system_readings(client):
    stats = client.get("/api/system/stats").json()
    assert {"cpu", "gpus", "fans", "drives", "memory", "power"} <= set(stats)
    assert "hostname" in client.get("/api/system/info").json()


@pytest.fixture
def no_input(monkeypatch):
    """Fails the test if anything looks at this computer's input devices or starts a remap."""
    from backend.src import input_devices, remapper

    def touched(*args, **kwargs):
        raise AssertionError("an input device was used")

    for name in ("node_paths", "present_ids", "list_devices"):
        monkeypatch.setattr(input_devices, name, touched)
    monkeypatch.setattr(remapper, "Session", touched)
    monkeypatch.setattr(remapper, "detect_press", touched)


def _saved_remaps():
    from backend.src import remapper

    path = remapper.CONFIG_PATH
    return path.exists() and (path.stat().st_mtime_ns, path.read_bytes())


def test_mock_devices_are_remapped_in_memory(client, no_input):
    saved = _saved_remaps()
    devices = {d["id"]: d for d in client.get("/api/devices").json()}
    # Every one but the PC, which has only lights.
    remappable = {id_ for id_, d in devices.items() if d["capabilities"]["has_remap"]}
    assert remappable == set(devices) - {"alienware-mock-001"}
    assert devices["viper-mock-001"]["remap_id"] == "razer:viper-ultimate"
    # The real K587 PRO's key, so the UI treats both alike.
    assert devices["redragon-mock-001"]["remap_id"] == "redragon-k587-pro"

    url = "/api/remap/razer:viper-ultimate"
    state = client.get(url).json()
    assert state["mock"] and state["available"] and not state["enabled"]
    bindings = {"BTN_SIDE": "key:KEY_F13", "BTN_EXTRA": "Game Mode", "NOPE": "key:KEY_A"}
    state = client.put(url, json={"enabled": True, "bindings": bindings}).json()
    assert state["enabled"] and state["active"] and state["error"] is None
    assert state["bindings"] == bindings
    # The same reasons as the real remapper.
    assert set(state["not_applied"]) == {"BTN_EXTRA", "NOPE"}
    assert state["not_applied"]["NOPE"] == "Unknown control"
    assert client.get(url).json()["active"]
    state = client.put(url, json={"enabled": False, "bindings": bindings}).json()
    assert not state["active"] and state["bindings"] == bindings
    # Nothing to apply: switched on, but not active.
    assert not client.put(url, json={"enabled": True, "bindings": {}}).json()["active"]
    client.put(url, json={"enabled": False, "bindings": {}})
    assert (
        client.put("/api/remap/not-a-device", json={"enabled": True, "bindings": {}}).status_code
        == 400
    )
    assert _saved_remaps() == saved


def test_a_mock_device_has_nothing_to_detect(client, no_input):
    found = client.post("/api/remap/razer:tartarus-v2/detect", json={"seconds": 0.5})
    assert found.json() == {"code": None, "presses": []}
    # A device that isn't there, as with the real remapper.
    assert client.post("/api/remap/1234:5678/detect", json={"seconds": 0.5}).status_code == 404
    body = {"enabled": True, "bindings": {"KEY_A": "key:KEY_B"}}
    state = client.put("/api/remap/1234:5678", json=body).json()
    assert state["error"] == "Device is not connected" and not state["active"]
    client.put("/api/remap/1234:5678", json={"enabled": False, "bindings": {}})


def test_profiles_keep_mock_bindings(client, no_input):
    url = "/api/remap/razer:tartarus-v2"
    bindings = {"KEY_1": "key:KEY_W"}
    client.put(url, json={"enabled": True, "bindings": bindings})
    body = {"name": "Mock bindings", "devices": {"tartarus-mock-001": {"bindings": True}}}
    assert client.post("/api/profiles", json=body).status_code == 200
    client.put(url, json={"enabled": False, "bindings": {}})
    report = client.post("/api/profiles/Mock bindings/apply").json()
    assert [(r["status"], r["done"]) for r in report["results"]] == [("applied", ["bindings"])]
    state = client.get(url).json()
    assert state["enabled"] and state["active"] and state["bindings"] == bindings
    client.delete("/api/profiles/Mock bindings")
    client.put(url, json={"enabled": False, "bindings": {}})


def test_the_switch_for_all_remapping(client, no_input):
    url, all_ = "/api/remap/razer:viper-ultimate", "/api/remap"
    assert client.get(all_).json() == {
        "available": True,
        "on": True,
        "remapped": [],
        "active": [],
    }
    body = {"enabled": True, "bindings": {"BTN_SIDE": "key:KEY_F13"}}
    assert client.put(url, json=body).json()["active"]
    state = client.put(all_, json={"on": False}).json()
    assert not state["on"] and state["active"] == []
    assert state["remapped"] == ["razer:viper-ultimate"]
    kept = client.get(url).json()
    assert kept["enabled"] and not kept["active"] and kept["bindings"] == body["bindings"]
    part = next(p for p in client.get("/api/engine").json()["parts"] if p["id"] == "remapper")
    assert part["state"] == "mock" and "Switched off" in part["detail"]
    assert client.put(all_, json={"on": True}).json()["active"] == ["razer:viper-ultimate"]
    assert client.put(all_, json={}).status_code == 422
    client.put(url, json={"enabled": False, "bindings": {}})


def test_a_switch_that_cant_be_saved_says_so(client, monkeypatch):
    def full():
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(main.remap_manager, "_save", full)
    response = client.put("/api/remap", json={"on": False})
    assert response.status_code == 500 and "Remapping is off, but" in response.json()["detail"]
    assert client.get("/api/remap").json()["on"] is False
    monkeypatch.undo()
    assert client.put("/api/remap", json={"on": True}).json()["on"]


def test_no_remapping_without_evdev(client, monkeypatch):
    # Bindings are checked against python-evdev's key names, in mock mode too.
    monkeypatch.setattr(main, "REMAP_ENABLED", False)
    monkeypatch.setattr(main.engine, "remap", False)
    assert not any(d["capabilities"]["has_remap"] for d in client.get("/api/devices").json())
    assert client.get("/api/remap/razer:viper-ultimate").status_code == 503
    assert client.put("/api/remap", json={"on": False}).status_code == 503
    assert client.post("/api/remap/razer:viper-ultimate/detect", json={}).status_code == 503


@pytest.fixture
def remapping(monkeypatch, tmp_path):
    """Remapping switched on, with a remapper of its own that finds no devices."""
    pytest.importorskip("evdev")
    from backend.src import input_devices, remapper

    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [])
    manager = remapper.RemapManager(path=tmp_path / "remaps.json")
    monkeypatch.setattr(main, "REMAP_ENABLED", True)
    monkeypatch.setattr(main, "remap_manager", manager)
    monkeypatch.setattr(main.engine, "remap", True)
    monkeypatch.setattr(main.engine, "remapper", manager)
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
