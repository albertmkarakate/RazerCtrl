"""The lighting RazerCtrl draws itself on the Redragon K587 PRO (keyboard_lighting.py), with a fake
HID link in place of the keyboard, and its API routes. Nothing reaches a real keyboard."""

import pytest

from backend.src import keyboard_lighting as kl

K587 = "input:redragon-k587-pro"
GREEN = (0x00, 0xFF, 0x41)


class FakeLink:
    def __init__(self, keyboard):
        self.keyboard = keyboard
        keyboard.opened += 1

    def ask_model(self):
        self.keyboard.asked += 1
        return self.keyboard.model

    def send(self, report):
        if self.keyboard.broken:
            raise OSError(19, "No such device")
        assert len(report) == kl.REPORT_SIZE
        self.keyboard.sent.append(report)

    def close(self):
        self.keyboard.closed += 1


class FakeKeyboard:
    """What the fake system shows: whether the cable is in, the node's access and the model."""

    def __init__(self):
        self.node, self.device = "/dev/hidraw1", "0003:258A:010C.0002"
        self.model = 0xA0
        self.root_only = False
        self.broken = False
        self.opened = self.asked = self.closed = 0
        self.sent = []

    def find(self, vendor, product):
        assert (vendor, product) == (0x258A, 0x010C)
        return (self.node, self.device) if self.node else (None, None)

    def open(self, node):
        if self.root_only:
            raise PermissionError(13, "Permission denied")
        return FakeLink(self)

    def slots(self, report=None):
        """The (r, g, b) of each slot in the last report sent."""
        report = report if report is not None else self.sent[-1]
        assert report[:8] == kl.COLOURS_HEADER
        return [tuple(report[8 + i * 3 : 11 + i * 3]) for i in range(kl.SLOTS)]


class Quiet:
    def __init__(self):
        self.on = False

    def active(self):
        return self.on


@pytest.fixture
def k587(tmp_path):
    keyboard = FakeKeyboard()
    lighting = kl.KeyboardLighting(
        path=tmp_path / "keyboard_lighting.json", open_link=keyboard.open, find=keyboard.find
    )
    lighting.screensaver = Quiet()
    lighting.tick(0.0)
    return lighting, keyboard


# ---- drawing --------------------------------------------------------------------------------


def look(**changes):
    return dict(kl.DEFAULTS, **changes)


def test_a_colour_fills_every_slot_and_brightness_dims_it():
    assert set(kl.render(look(effect="static", colour_hex="#00ff41"), 0, (6, 21))) == {GREEN}
    half = kl.render(look(effect="static", colour_hex="#ff8000", brightness=50), 0, (6, 21))
    assert set(half) == {(128, 64, 0)}
    assert set(kl.render(look(effect="none"), 0, (6, 21))) == {(0, 0, 0)}


def test_a_frame_puts_each_key_in_its_slot():
    frame = [["#000000"] * 21 for _ in range(6)]
    frame[0][0] = "#ff0000"  # Esc
    frame[1][1] = "#00ff00"  # 1: column 1, row 1 -> slot 7
    frame[5][16] = "#0000ff"  # right arrow -> slot 101
    slots = kl.render(look(effect="custom", frame=frame), 0, (6, 21))
    assert slots[0] == (255, 0, 0) and slots[7] == (0, 255, 0) and slots[101] == (0, 0, 255)
    assert sum(1 for rgb in slots if rgb != (0, 0, 0)) == 3


def test_effects_move_over_time():
    breath = look(effect="breath", colour_hex="#00ff41")
    assert set(kl.render(breath, 0, (6, 21))) == {(0, 0, 0)}
    assert set(kl.render(breath, kl.PERIODS["breath"][2] / 2, (6, 21))) == {GREEN}
    spectrum = look(effect="spectrum")
    assert kl.render(spectrum, 0, (6, 21))[0] != kl.render(spectrum, 2.5, (6, 21))[0]
    wave = kl.render(look(effect="wave"), 0, (6, 21))
    assert wave[0] == wave[5] != wave[6]  # one colour per column
    # On the K587, G1, G4 and G5 (column 17) are the left edge, before Esc's column.
    k587 = kl.render(look(effect="wave"), 0, (6, 21), kl.KEYBOARDS["redragon-k587-pro"]["columns"])
    assert k587[103] == k587[106] == kl._hue(0) and k587[0] == kl._hue(1 / 18)


def test_the_colour_report_starts_with_the_header():
    report = kl.colours_report([(1, 2, 3)] * kl.SLOTS)
    assert len(report) == kl.REPORT_SIZE
    assert report[:11] == kl.COLOURS_HEADER + bytes([1, 2, 3])
    assert report[8 + kl.SLOTS * 3 :] == bytes(kl.REPORT_SIZE - 8 - kl.SLOTS * 3)


def test_the_lighting_interface_is_found_by_its_report(tmp_path):
    def hidraw(name, device, descriptor):
        dev = tmp_path / "devices" / device
        dev.mkdir(parents=True)
        (dev / "report_descriptor").write_bytes(descriptor)
        entry = tmp_path / "hidraw" / name
        entry.mkdir(parents=True)
        (entry / "device").symlink_to(dev)

    hidraw("hidraw0", "0003:258A:010C.0001", bytes.fromhex("05010906a101"))  # the keys
    hidraw("hidraw3", "0003:1532:00AA.0003", bytes.fromhex("8506960702b102"))  # another vendor
    assert kl.lighting_node(0x258A, 0x010C, tmp_path / "hidraw") == (None, None)
    hidraw(
        "hidraw1", "0003:258A:010C.0002", bytes.fromhex("0600ff0901a1018506150026ff00960702b102c0")
    )
    node, device = kl.lighting_node(0x258A, 0x010C, tmp_path / "hidraw")
    assert (str(node), device) == ("/dev/hidraw1", "0003:258A:010C.0002")
    assert kl.lighting_node(0x258A, 0x010C, tmp_path / "missing") == (None, None)


# ---- the keyboard ---------------------------------------------------------------------------


def test_its_own_effect_is_left_alone_until_a_look_is_picked(k587):
    lighting, keyboard = k587
    assert keyboard.asked == 1 and lighting.status("redragon-k587-pro") == "ok"
    caps = lighting.capabilities("redragon-k587-pro")
    assert caps["has_lighting"] and caps["matrix"] == [6, 21] and "onboard" in caps["effects"]
    assert lighting.get_lighting(K587)["matrix"]["effect"] == "onboard"
    lighting.tick(1.0)
    assert keyboard.sent == []


def test_a_look_is_sent_kept_up_and_remembered(k587, tmp_path):
    lighting, keyboard = k587
    assert lighting.set_lighting(K587, "matrix", "static", "#00FF41", 2, "right")
    assert lighting.tick(1.0) == kl.STILL_SECONDS
    assert set(keyboard.slots()) == {GREEN}
    lighting.tick(1.5)
    assert len(keyboard.sent) == 2  # sent again, or the keyboard goes back to its own effect

    lighting.set_lighting(K587, None, "breathing", "#00ff41", 2, "right")
    assert lighting.tick(2.0) == kl.FRAME_SECONDS  # animated

    again = kl.KeyboardLighting(path=tmp_path / "keyboard_lighting.json", enabled=False)
    assert again.get_lighting(K587)["matrix"]["effect"] == "breath"


def test_per_key_colours_and_brightness(k587):
    lighting, keyboard = k587
    frame = [["#000000"] * 21 for _ in range(6)]
    frame[3][0] = "#FF0000"  # Caps Lock
    lighting.set_frame(K587, frame)
    lighting.set_brightness(K587, 50)
    lighting.tick(1.0)
    assert keyboard.slots()[3] == (128, 0, 0)
    assert lighting.get_lighting(K587) == {
        "matrix": {"effect": "custom", "frame": frame_lower(frame)}
    }
    assert lighting.state(K587) == {"brightness": 50, "lights_off_with_screensaver": True}
    with pytest.raises(ValueError, match="6 rows of 21 colours"):
        lighting.set_frame(K587, [["#000000"] * 6] * 4)


def frame_lower(frame):
    return [[c.lower() for c in row] for row in frame]


def test_refused_looks(k587):
    lighting, _ = k587
    with pytest.raises(ValueError, match="does not support the 'ripple' effect"):
        lighting.set_lighting(K587, "matrix", "ripple", "#00ff41", 2, "right")
    with pytest.raises(ValueError, match="one lighting zone"):
        lighting.set_lighting(K587, "logo", "static", "#00ff41", 2, "right")
    with pytest.raises(ValueError, match="isn't a colour"):
        lighting.set_lighting(K587, "matrix", "static", "green", 2, "right")
    with pytest.raises(LookupError):
        lighting.set_lighting("input:keychron-q1", "matrix", "static", "#00ff41", 2, "right")


def test_the_screen_saver_turns_the_lights_off(k587):
    lighting, keyboard = k587
    lighting.screensaver.on = True
    lighting.tick(5.0)  # even over its own effect
    assert set(keyboard.slots()) == {(0, 0, 0)}
    lighting.set_screensaver_off(K587, False)
    sent = len(keyboard.sent)
    lighting.tick(10.0)
    assert len(keyboard.sent) == sent  # its own effect again, nothing sent


def test_an_unknown_model_is_left_alone(tmp_path):
    keyboard = FakeKeyboard()
    keyboard.model = 0xA4  # an AULA F99: the same chipset, other light numbers
    lighting = kl.KeyboardLighting(
        path=tmp_path / "k.json", open_link=keyboard.open, find=keyboard.find
    )
    lighting.screensaver = Quiet()
    lighting.tick(0.0)
    assert lighting.status("redragon-k587-pro") == "unknown-model" and keyboard.closed == 1
    assert not lighting.capabilities("redragon-k587-pro")["has_lighting"]
    with pytest.raises(ValueError, match="doesn't know"):
        lighting.set_lighting(K587, "matrix", "static", "#00ff41", 2, "right")
    lighting.tick(5.0)
    assert keyboard.asked == 1  # not asked again while it stays plugged in
    keyboard.device, keyboard.model = "0003:258A:010C.0007", 0xA0  # plugged in again
    lighting.tick(10.0)
    assert lighting.status("redragon-k587-pro") == "ok"


def test_no_access_and_unplugging(tmp_path):
    keyboard = FakeKeyboard()
    keyboard.root_only = True
    lighting = kl.KeyboardLighting(
        path=tmp_path / "k.json", open_link=keyboard.open, find=keyboard.find
    )
    lighting.screensaver = Quiet()
    lighting.tick(0.0)
    assert lighting.status("redragon-k587-pro") == "no-access"
    assert "System page" in lighting.capabilities("redragon-k587-pro")["lighting_note"]

    keyboard.root_only = False
    lighting.tick(1.0)  # waits for the next scan
    assert lighting.status("redragon-k587-pro") == "no-access"
    lighting.tick(kl.SCAN_SECONDS)
    assert lighting.status("redragon-k587-pro") == "ok"

    lighting.set_lighting(K587, "matrix", "static", "#00ff41", 2, "right")
    keyboard.broken, keyboard.node = True, None  # cable pulled out
    lighting.tick(3.0)
    assert lighting.status("redragon-k587-pro") == "unplugged" and keyboard.closed == 1
    assert "USB cable" in lighting.capabilities("redragon-k587-pro")["lighting_note"]


def test_off_in_mock_mode(tmp_path):
    lighting = kl.KeyboardLighting(path=tmp_path / "k.json", enabled=False)
    lighting.start()
    assert lighting._thread is None
    assert not lighting.capabilities("redragon-k587-pro")["has_lighting"]


# ---- the API --------------------------------------------------------------------------------


@pytest.fixture
def client():
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from backend.src import main

    return TestClient(main.app, base_url="http://localhost:8000")


def test_the_lighting_routes_reach_the_keyboard(client, k587, monkeypatch):
    from backend.src import main

    lighting, keyboard = k587
    monkeypatch.setattr(main, "keyboard_lighting", lighting)
    body = {"serial": K587, "effect": "static", "colour_hex": "#00ff41"}
    assert client.post("/api/lighting", json=body).status_code == 200
    frame = [["#ff0000"] * 21 for _ in range(6)]
    assert client.put(f"/api/lighting/{K587}/frame", json={"frame": frame}).status_code == 200
    assert (
        client.post("/api/brightness", json={"serial": K587, "brightness": 40}).status_code == 200
    )
    off = client.post("/api/lighting/screensaver", json={"serial": K587, "enabled": False})
    assert off.status_code == 200
    assert lighting.state(K587) == {"brightness": 40, "lights_off_with_screensaver": False}
    lighting.tick(1.0)
    assert set(keyboard.slots()[:108]) == {(102, 0, 0)}

    refused = client.post("/api/lighting", json=dict(body, effect="ripple"))
    assert refused.status_code == 400


def test_profiles_reach_the_keyboard(k587, monkeypatch):
    """Profiles read and set the K587's lighting through the app's own driver, as the lighting
    routes do (test_profiles.py saves and applies it)."""
    from backend.src import main

    lighting, keyboard = k587
    monkeypatch.setattr(main, "keyboard_lighting", lighting)
    assert main.profile_manager.lighting_for(K587) is lighting
    assert main.profile_manager.lighting_for("viper-mock-001") is main.razer_service
    assert main.profile_manager.device_state("viper-mock-001")["idle_time"] == 300


def test_the_mock_k587(client):
    caps = {d["id"]: d["capabilities"] for d in client.get("/api/devices").json()}
    assert caps["redragon-mock-001"]["matrix"] == [6, 21]
    assert "onboard" in caps["redragon-mock-001"]["effects"]
    state = lambda: client.get("/api/device/redragon-mock-001").json()  # noqa: E731
    post = lambda **body: client.post("/api/lighting/screensaver", json=body)  # noqa: E731
    try:
        assert post(serial="redragon-mock-001", enabled=False).status_code == 200
        assert state()["lights_off_with_screensaver"] is False
        assert post(serial="tartarus-mock-001", enabled=False).status_code == 400
    finally:
        post(serial="redragon-mock-001", enabled=True)
