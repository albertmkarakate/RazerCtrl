"""The case lighting RazerCtrl sets on Alienware desktops (alienware_lighting.py), with a fake
lighting controller in place of the real one, and its API routes. Nothing reaches a real PC."""

import json

import pytest

from backend.src import alienware_lighting as aw
from backend.tests.client import api_client

AURORA = "alienware:aurora-r10"
HEAD, RING, LETTERING = 0x00, 0x01, 0x03


class FakeController:
    """An AW-ELC: answers like the Aurora R10's (firmware 1.1.7, platform 0x0809, 4 zones), and
    records every report sent to it."""

    def __init__(self):
        self.node = "/dev/hidraw11"
        self.platform = 0x0809
        self.root_only = False
        self.broken = False
        self.wrong = False
        self.sent = []
        self.opened = self.closed = 0

    def find(self):
        return self.node

    def open(self, node):
        if self.root_only:
            raise PermissionError(13, "Permission denied")
        self.opened += 1
        return FakeLink(self)

    def looks(self, reports=None):
        """{zone: [(mode, ms, tempo, (r, g, b)), ...]} of the last look sent."""
        reports = self.sent if reports is None else reports
        start = max(i for i, r in enumerate(reports) if r == aw.NEW_LOOK)
        assert reports[-1] == aw.PLAY_LOOK
        looks, zone = {}, None
        for report in reports[start + 1 : -1]:
            if report[1] == aw.SELECT:
                assert report[2:5] == bytes([0x01, 0x00, 0x01])  # one zone, looping
                zone = report[5]
                looks[zone] = []
            else:
                assert report[1] == aw.ACTIONS and (len(report) - 2) % 8 == 0
                body = report[2:]
                assert len(body) <= 8 * aw.MAX_ACTIONS
                for i in range(0, len(body), 8):
                    a = body[i : i + 8]
                    looks[zone].append((a[0], (a[1] << 8) | a[2], (a[3] << 8) | a[4], tuple(a[5:])))
        return looks


class FakeLink:
    def __init__(self, controller):
        self.controller = controller

    def ask(self, report):
        c = self.controller
        if c.broken:
            raise OSError(19, "No such device")
        assert aw.allowed(report), bytes(report).hex(" ")
        c.sent.append(bytes(report))
        if c.wrong:
            return bytes([0x03, 0x99, 0x01]).ljust(aw.REPORT_SIZE, b"\x00")
        if bytes(report[:3]) == aw.ASK_FIRMWARE:
            return bytes([0x03, 0x20, 0x00, 1, 1, 7]).ljust(aw.REPORT_SIZE, b"\x00")
        if bytes(report[:3]) == aw.ASK_CONFIG:
            p = c.platform
            return bytes([0x03, 0x20, 0x02, p >> 8, p & 0xFF, 4]).ljust(aw.REPORT_SIZE, b"\x00")
        return bytes(report[:2]).ljust(aw.REPORT_SIZE, b"\x00")

    def close(self):
        self.controller.closed += 1


class Quiet:
    def __init__(self):
        self.on = False

    def active(self):
        return self.on


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def aurora(tmp_path):
    controller = FakeController()
    clock = Clock()
    lighting = aw.AlienwareLighting(
        path=tmp_path / "alienware.json",
        open_link=controller.open,
        find=controller.find,
        model_name=lambda: "Alienware Aurora Ryzen Edition",
        clock=clock,
    )
    lighting.screensaver = Quiet()
    return lighting, controller, clock


def connected(aurora):
    lighting, controller, _ = aurora
    lighting.tick(0.0)
    controller.sent.clear()
    return lighting, controller


# ---- the controller ------------------------------------------------------------------------


def test_it_asks_the_controller_and_lists_the_pc(aurora):
    lighting, controller, _ = aurora
    lighting.tick(0.0)
    assert controller.sent == [aw.ASK_FIRMWARE, aw.ASK_CONFIG]  # the stored look is left showing
    [device] = lighting.devices()
    assert device["id"] == AURORA and device["type"] == "pc"
    assert device["name"] == "Alienware Aurora Ryzen Edition"
    assert device["firmware"] == "1.1.7" and device["catalog_id"] == "alienware-aurora-r10"
    caps = device["capabilities"]
    assert caps["has_lighting"] and caps["has_brightness"] and not caps["has_remap"]
    assert caps["zones"] == ["matrix", "head", "ring", "lettering"]
    assert (
        "onboard" in caps["zone_effects"]["matrix"]
        and "onboard" not in caps["zone_effects"]["ring"]
    )
    assert lighting.get_lighting(AURORA)["matrix"]["effect"] == "onboard"
    state = lighting.device_state(AURORA)
    assert state["brightness"] == 100 and state["lights_off_with_screensaver"] is False


def test_a_look_for_all_zones(aurora):
    lighting, controller = connected(aurora)
    lighting.set_lighting(AURORA, "matrix", "static", "#FF0000", 2)
    lighting.tick(1.0)
    red = [(aw.COLOUR, 1, 2, (255, 0, 0))]
    assert controller.looks() == {HEAD: red, RING: red, LETTERING: red}  # zone 2 lights nothing
    assert controller.sent[0] == bytes([0x03, 0x21, 0x00, 0x01, 0xFF, 0xFF, 0x00, 0x00])
    assert controller.sent[1:3] == [
        bytes([0x03, 0x23, 0x01, 0x00, 0x01, 0x00]),
        bytes([0x03, 0x24, 0x00, 0x00, 0x01, 0x00, 0x02, 0xFF, 0x00, 0x00]),
    ]
    assert controller.sent[-1] == bytes([0x03, 0x21, 0x00, 0x03, 0xFF, 0xFF, 0x00, 0x00])
    lighting.tick(3.0)
    assert len(controller.sent) == 8  # nothing new to show: nothing sent again
    lighting.set_lighting(AURORA, "all", "off", "#ff0000", 2)
    lighting.tick(4.0)
    assert set(map(tuple, controller.looks().values())) == {((aw.COLOUR, 1, 2, (0, 0, 0)),)}


def test_one_zone_keeps_the_others(aurora):
    lighting, controller = connected(aurora)
    lighting.set_lighting(AURORA, "head", "static", "#ff0000", 2)
    lighting.tick(1.0)
    looks = controller.looks()
    assert looks[HEAD] == [(aw.COLOUR, 1, 2, (255, 0, 0))]
    assert looks[RING] == looks[LETTERING] == [(aw.COLOUR, 1, 2, (0x00, 0xFF, 0x41))]  # default
    lighting.set_lighting(AURORA, "ring", "static", "#0000ff", 2)
    lighting.tick(2.0)
    assert controller.looks()[HEAD] == [(aw.COLOUR, 1, 2, (255, 0, 0))]
    lighting_now = lighting.get_lighting(AURORA)
    assert "matrix" not in lighting_now  # the zones differ: All shows no one look
    assert lighting_now["ring"]["colour_hex"] == "#0000ff"
    lighting.set_lighting(AURORA, None, "static", "#ffffff", 2)
    assert lighting.get_lighting(AURORA)["matrix"]["colour_hex"] == "#ffffff"


def test_effects_the_controller_plays(aurora):
    lighting, controller = connected(aurora)
    lighting.set_lighting(AURORA, "head", "breathing", "#00ff00", 3)
    lighting.set_lighting(AURORA, "ring", "spectrum", "#00ff00", 1)
    lighting.tick(1.0)
    looks = controller.looks()
    assert looks[HEAD] == [(aw.MORPH, 900, 64, (0, 255, 0)), (aw.MORPH, 900, 64, (0, 0, 0))]
    assert [a[3] for a in looks[RING]] == [aw.to_rgb(c) for c in aw.SPECTRUM]
    assert {a[:3] for a in looks[RING]} == {(aw.MORPH, 2500, 64)}
    # Seven actions go in reports of three.
    sizes = [len(r) for r in controller.sent if r[1] == aw.ACTIONS]
    assert sizes == [2 + 16, 2 + 24, 2 + 24, 2 + 8, 2 + 8]


def test_brightness_dims_the_colours(aurora):
    lighting, controller = connected(aurora)
    lighting.set_lighting(AURORA, "matrix", "static", "#ff8000", 2)
    lighting.set_brightness(AURORA, 50)
    lighting.tick(1.0)
    assert controller.looks()[RING] == [(aw.COLOUR, 1, 2, (128, 64, 0))]
    assert lighting.device_state(AURORA)["brightness"] == 50
    assert not any(r[1] == 0x26 for r in controller.sent)  # not the controller's own dimming


def test_built_in_plays_the_stored_look(aurora):
    lighting, controller = connected(aurora)
    lighting.set_lighting(AURORA, "matrix", "static", "#ff0000", 2)
    lighting.tick(1.0)
    lighting.set_lighting(AURORA, "matrix", "onboard", "#ff0000", 2)
    lighting.tick(2.0)
    assert controller.sent[-1] == bytes([0x03, 0x21, 0x00, 0x05, 0x00, 0x61, 0x00, 0x00])
    with pytest.raises(ValueError, match="every zone"):
        lighting.set_lighting(AURORA, "head", "onboard", "#ff0000", 2)
    with pytest.raises(ValueError, match="ripple"):
        lighting.set_lighting(AURORA, "matrix", "ripple", "#ff0000", 2)
    with pytest.raises(ValueError, match="zone"):
        lighting.set_lighting(AURORA, "logo", "static", "#ff0000", 2)
    with pytest.raises(ValueError, match="colour"):
        lighting.set_lighting(AURORA, "head", "static", "red", 2)
    with pytest.raises(ValueError, match="per-key"):
        lighting.set_frame(AURORA, [["#ff0000"]])


def test_only_volatile_commands_are_allowed():
    assert aw.allowed(aw.NEW_LOOK) and aw.allowed(aw.PLAY_LOOK) and aw.allowed(aw.PLAY_STORED)
    refused = [
        bytes([0x03, 0xFF]),  # erase the flash
        bytes([0x03, 0x21, 0x00, 0x02, 0x00, 0x61, 0x00, 0x00]),  # save as the default look
        bytes([0x03, 0x21, 0x00, 0x06, 0x00, 0x61, 0x00, 0x00]),  # make it the default
        bytes([0x03, 0x21, 0x00, 0x07, 0x00, 0x61, 0x00, 0x00]),  # play it at power-on
        bytes([0x03, 0x21, 0x00, 0x01, 0x00, 0x61, 0x00, 0x00]),  # a new look in the stored slot
        bytes([0x03, 0x21, 0x04, 0x00, 0x61, 0x00, 0x00, 0x00]),  # remove the stored look
        bytes([0x03, 0x22, 0x00]),  # power animations
        bytes([0x03, 0x25, 0x00]),
        bytes([0x03, 0x26, 0x00, 0x00, 0x01, 0x00]),  # the controller's dimming
        bytes([0x03, 0x27, 0xFF, 0x00, 0x00]),
        bytes([0x03, 0x28]),  # reset
        bytes([0x02, 0x23, 0x01]),
    ]
    assert not any(aw.allowed(r) for r in refused)


def test_the_link_refuses_other_commands(tmp_path):
    path = tmp_path / "node"
    path.write_bytes(b"")
    link = aw.HidrawLink(path)
    try:
        with pytest.raises(ValueError, match="Refusing"):
            link.ask(bytes([0x03, 0xFF]))
        assert path.read_bytes() == b""  # nothing written
    finally:
        link.close()


# ---- other controllers and failures ----------------------------------------------------------


def test_an_unknown_platform_is_left_alone(aurora):
    lighting, controller, _ = aurora
    controller.platform = 0x0811  # another Aurora, with 70 segments
    lighting.tick(0.0)
    assert controller.sent == [aw.ASK_FIRMWARE, aw.ASK_CONFIG]
    [device] = lighting.devices()
    assert not device["capabilities"]["has_lighting"]
    assert "doesn't know" in device["capabilities"]["lighting_note"]
    with pytest.raises(ValueError, match="doesn't know"):
        lighting.set_lighting(device["id"], "matrix", "static", "#ff0000", 2)
    lighting.tick(10.0)
    assert len(controller.sent) == 2 and controller.closed == 1  # not asked again


def test_a_root_only_controller(aurora):
    lighting, controller, _ = aurora
    controller.root_only = True
    lighting.tick(0.0)
    [device] = lighting.devices()
    assert "System page" in device["capabilities"]["lighting_note"]
    assert lighting.get_lighting(device["id"]) == {}
    controller.root_only = False  # the rule was added
    lighting.tick(10.0)
    assert lighting.devices()[0]["capabilities"]["has_lighting"]


def test_no_controller(aurora):
    lighting, controller, _ = aurora
    controller.node = None
    lighting.tick(0.0)
    assert lighting.devices() == [] and lighting.device_state(AURORA) is None
    with pytest.raises(LookupError):
        lighting.get_lighting(AURORA)


def test_a_wrong_answer_drops_the_link_and_tries_again(aurora):
    lighting, controller = connected(aurora)
    lighting.set_lighting(AURORA, "matrix", "static", "#ff0000", 2)
    controller.wrong = True
    lighting.tick(1.0)
    assert len(controller.sent) == 1 and controller.closed == 1  # stopped at the first answer
    assert "stopped answering" in lighting.devices()[0]["capabilities"]["lighting_note"]
    controller.wrong = False
    controller.sent.clear()
    lighting.tick(10.0)
    assert controller.sent[:2] == [aw.ASK_FIRMWARE, aw.ASK_CONFIG]
    assert controller.looks()[HEAD] == [(aw.COLOUR, 1, 2, (255, 0, 0))]  # shown again


def test_after_sleep_the_look_is_sent_again(aurora):
    lighting, controller, clock = aurora
    lighting.tick(0.0)
    lighting.set_lighting(AURORA, "matrix", "static", "#ff0000", 2)
    lighting.tick(2.0)
    sent = len(controller.sent)
    clock.now += 2.0
    lighting.tick(4.0)
    assert len(controller.sent) == sent  # just time passing
    clock.now += 3600.0  # an hour asleep: the monotonic clock stood still
    lighting.tick(6.0)
    assert len(controller.sent) > sent and controller.sent[-1] == aw.PLAY_LOOK


def test_after_sleep_built_in_sends_nothing(aurora):
    lighting, controller, clock = aurora
    lighting.tick(0.0)
    lighting.tick(2.0)
    clock.now += 3600.0
    lighting.tick(4.0)
    assert controller.sent == [aw.ASK_FIRMWARE, aw.ASK_CONFIG]


def test_lights_off_with_the_screen_saver(aurora):
    lighting, controller = connected(aurora)
    lighting.set_lighting(AURORA, "matrix", "static", "#ff0000", 2)
    lighting.set_screensaver_off(AURORA, True)
    lighting.screensaver.on = True
    lighting.tick(1.0)
    assert set(map(tuple, controller.looks().values())) == {((aw.COLOUR, 1, 2, (0, 0, 0)),)}
    lighting.screensaver.on = False
    lighting.tick(3.0)
    assert controller.looks()[HEAD] == [(aw.COLOUR, 1, 2, (255, 0, 0))]
    lighting.set_screensaver_off(AURORA, False)
    lighting.screensaver.on = True
    sent = len(controller.sent)
    lighting.tick(5.0)
    assert len(controller.sent) == sent  # the setting is off: nothing changes


def test_looks_are_kept(aurora, tmp_path):
    lighting, controller = connected(aurora)
    lighting.set_lighting(AURORA, "ring", "breath", "#123456", 1)
    lighting.set_brightness(AURORA, 30)
    again = aw.AlienwareLighting(
        path=tmp_path / "alienware.json", open_link=controller.open, find=controller.find
    )
    again.tick(0.0)
    assert again.get_lighting(AURORA)["ring"]["effect"] == "breath"
    assert again.device_state(AURORA)["brightness"] == 30
    # It's sent when the app starts: the controller forgets it when the PC is switched off.
    assert controller.looks()[RING][0] == (aw.MORPH, 2500, 64, (5, 16, 26))


def test_a_damaged_file_starts_over(tmp_path):
    path = tmp_path / "alienware.json"
    path.write_text(
        json.dumps({"mode": "party", "zones": {"head": {"effect": "ripple"}}, "brightness": "x"})
    )
    lighting = aw.AlienwareLighting(path=path)
    assert lighting._settings == dict(aw.DEFAULTS, zones={})
    path.write_text("{not json")
    assert aw.AlienwareLighting(path=path)._settings["mode"] == "onboard"


def test_off_in_mock_mode(tmp_path):
    controller = FakeController()
    lighting = aw.AlienwareLighting(
        path=tmp_path / "a.json", enabled=False, open_link=controller.open, find=controller.find
    )
    lighting.start()
    assert lighting._thread is None and lighting.devices() == [] and controller.opened == 0


def test_finding_the_controller(tmp_path):
    for name, device in (("hidraw2", "0003:1532:00AA.0003"), ("hidraw11", "0003:187C:0550.000C")):
        (tmp_path / "devices" / device).mkdir(parents=True)
        (tmp_path / "class" / name).mkdir(parents=True)
        (tmp_path / "class" / name / "device").symlink_to(tmp_path / "devices" / device)
    assert aw.controller_node(tmp_path / "class") == aw.Path("/dev/hidraw11")
    assert aw.controller_node(tmp_path / "nothing") is None


# ---- profiles ---------------------------------------------------------------------------------


def test_profiles_save_and_put_back_the_case_lights(aurora, tmp_path):
    from backend.src.openrazer_stub import OpenRazerService
    from backend.src.profiles import ProfileManager, ProfileStore
    from backend.tests.test_profiles import FakeRemaps

    lighting, controller = connected(aurora)
    lighting.tick(0.0)
    [device] = lighting.devices()
    razer = OpenRazerService()
    manager = ProfileManager(
        ProfileStore(tmp_path / "profiles", tmp_path / "state.json"),
        razer,
        FakeRemaps(),
        lighting.devices,
        True,
        lighting_for=lambda serial: lighting if lighting.handles(serial) else razer,
        device_state=lighting.device_state,
    )
    lighting.set_lighting(AURORA, "head", "static", "#ff0000", 2)
    lighting.set_lighting(AURORA, "ring", "breath", "#0000ff", 3)
    lighting.set_brightness(AURORA, 60)
    entry = manager.capture("Desk", {AURORA: {"lighting": True}})["devices"][0]
    assert set(entry["lighting"]) == {"head", "ring", "lettering"}  # the zones differ: no "All"
    assert entry["brightness"] == 60 and entry["screensaver_off"] is False

    lighting.set_lighting(AURORA, "matrix", "onboard", "#ffffff", 2)
    lighting.set_brightness(AURORA, 100)
    result = manager.apply("Desk")["results"][0]
    assert result["status"] == "applied", result
    assert result["done"] == ["lighting", "brightness", "lights off while locked"]
    assert lighting.get_lighting(AURORA) == entry["lighting"]
    lighting.tick(1.0)
    assert controller.looks()[HEAD] == [(aw.COLOUR, 1, 2, (153, 0, 0))]

    # Built-in for all of them is saved as "All".
    lighting.set_lighting(AURORA, "matrix", "onboard", "#ffffff", 2)
    built_in = manager.capture("Stored", {AURORA: {"lighting": True}})["devices"][0]
    assert built_in["lighting"] == {
        "matrix": dict(aw.DEFAULT_LOOK, effect="onboard", direction="right")
    }
    lighting.set_lighting(AURORA, "matrix", "static", "#ff0000", 2)
    assert manager.apply("Stored")["results"][0]["status"] == "applied"
    assert lighting.get_lighting(AURORA)["matrix"]["effect"] == "onboard"
    assert device["capabilities"]["has_screensaver_off"]


# ---- the API ----------------------------------------------------------------------------------


@pytest.fixture
def client():
    return api_client()


def test_the_routes_reach_the_controller(client, aurora, monkeypatch):
    from backend.src import main

    lighting, controller = connected(aurora)
    monkeypatch.setattr(main, "alienware_lighting", lighting)
    [pc] = [d for d in client.get("/api/devices").json() if d["id"] == AURORA]
    assert pc["capabilities"]["zones"] == ["matrix", "head", "ring", "lettering"]
    assert client.get(f"/api/device/{AURORA}").json()["connection"] == "Internal USB"
    body = {"serial": AURORA, "zone": "ring", "effect": "static", "colour_hex": "#0000ff"}
    assert client.post("/api/lighting", json=body).status_code == 200
    assert (
        client.post("/api/brightness", json={"serial": AURORA, "brightness": 40}).status_code == 200
    )
    screensaver = client.post("/api/lighting/screensaver", json={"serial": AURORA, "enabled": True})
    assert screensaver.status_code == 200
    assert client.get(f"/api/lighting/{AURORA}").json()["ring"]["colour_hex"] == "#0000ff"
    lighting.tick(1.0)
    assert controller.looks()[RING] == [(aw.COLOUR, 1, 2, (0, 0, 102))]

    assert client.post("/api/lighting", json=dict(body, effect="ripple")).status_code == 400
    frame = client.put(f"/api/lighting/{AURORA}/frame", json={"frame": [["#ff0000"]]})
    assert frame.status_code == 400
    assert client.get("/api/lighting/alienware:other").status_code == 404
    assert main.profile_manager.lighting_for(AURORA) is lighting


def test_the_mock_aurora(client):
    [pc] = [d for d in client.get("/api/devices").json() if d["id"] == "alienware-mock-001"]
    assert pc["type"] == "pc" and not pc["capabilities"]["has_remap"]
    assert pc["capabilities"]["zones"] == ["matrix", "head", "ring", "lettering"]
    assert client.get("/api/lighting/alienware-mock-001").json()["matrix"]["effect"] == "onboard"
