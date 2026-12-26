"""The GameSir T4 Kaleid's lighting (gamesir_lighting.py), with a fake controller that answers the
way the real one does, and its API routes. Nothing reaches a real controller."""

import json

import pytest

from backend.src.engine.drivers import gamesir_lighting as gs
from backend.tests.client import api_client, use_driver

PAD = gs.DEVICE_ID
SLOT0 = gs.LIGHT_START + 1


def original_section():
    """Lighting like a real controller's: slot 0 plays a 5-keyframe look, slot 1 a rainbow."""
    section = bytearray(gs.LIGHT_LENGTH)
    for slot, (frames, speed) in enumerate([(5, 17), (8, 2), (2, 15), (1, 10)]):
        at = 1 + slot * gs.SLOT_LENGTH
        section[at : at + 4] = bytes([frames, 5, 20 - speed, 100])
        for i in range(frames * 15):
            section[at + 4 + i] = (37 * (slot + 1) + 11 * i) % 256
    return bytes(section)


class FakeController:
    """A T4 Kaleid: in XInput mode it has event nodes that rumble; rumbling "T4KAPP" puts it in
    app mode, where it answers reads and writes of profile 1 as the real one does."""

    def __init__(self):
        self.profile = bytearray((i * 7) % 256 for i in range(gs.PROFILE_LENGTH))
        self.profile[gs.LIGHT_START : gs.LIGHT_END] = original_section()
        self.plugged = True
        self.app = False
        self.stubborn = 0  # rumbles it ignores before switching
        self.root_only = False
        self.mirror = False  # the remapper's mirror of it is there too
        self.rumbled = []
        self.sent = []  # every command, in order
        self.links = 0
        self.during_send = None  # called on the first write

    def pads(self):
        if not self.plugged or self.app:
            return []
        return ["/dev/input/event7"] + (["/dev/input/event263"] if self.mirror else [])

    def find_app(self):
        return "/dev/hidraw12" if self.plugged and self.app else None

    def rumble(self, path):
        assert path in self.pads()
        self.rumbled.append(path)
        if self.stubborn:
            self.stubborn -= 1
        else:
            self.app = True

    def open(self, node):
        assert node == "/dev/hidraw12" and self.app
        if self.root_only:
            raise PermissionError(13, "Permission denied")
        self.links += 1
        return FakeLink(self)

    def writes(self):
        return [c for c in self.sent if c[4:5] == bytes([gs.WRITE]) and c[:4] == gs.COMMAND]

    def written_bytes(self):
        return sum(c[8] for c in self.writes())

    def lighting(self):
        return bytes(self.profile[gs.LIGHT_START : gs.LIGHT_END])

    def slot(self, n):
        at = gs.LIGHT_START + 1 + n * gs.SLOT_LENGTH
        return bytes(self.profile[at : at + gs.SLOT_LENGTH])


class FakeLink:
    def __init__(self, controller):
        self.c = controller
        self.answers = []
        self.open = True

    def send(self, command):
        c = self.c
        assert self.open and c.app
        assert gs.allowed(command), bytes(command).hex(" ")
        command = bytes(command)
        c.sent.append(command)
        if command == gs.EXIT_APP_MODE:
            c.app = False
            self.open = False
            return
        if command == gs.HEARTBEAT:
            return
        offset, n = (command[6] << 8) | command[7], command[8]
        head = bytes([gs.ANSWER_REPORT, 0, 0, 0x3C])
        if command[4] == gs.READ:
            data = bytes(c.profile[offset : offset + n])
            answer = head + bytes([gs.READ_ANSWER, 1, command[6], command[7], n]) + data
        else:
            if c.during_send:
                hook, c.during_send = c.during_send, None
                hook()
            c.profile[offset : offset + n] = command[9 : 9 + n]
            answer = head + bytes([gs.WRITE_ANSWER])
        self.answers.append(answer.ljust(gs.REPORT_SIZE, b"\x00"))

    def receive(self, timeout):
        return self.answers.pop(0) if self.answers else None

    def close(self):
        self.open = False


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def t4k(tmp_path):
    controller = FakeController()
    clock = Clock()
    rule = {"there": True}
    lighting = gs.GameSirLighting(
        path=tmp_path / "gamesir.json",
        find_app=controller.find_app,
        find_pads=controller.pads,
        rumble=controller.rumble,
        open_link=controller.open,
        has_rule=lambda: rule["there"],
        accessible=lambda node: True,
        clock=clock,
        sleep=clock.sleep,
    )
    return lighting, controller, clock, rule


def settle(t4k):
    """Let the quiet time after a change pass, and send it."""
    lighting, _, clock, _ = t4k
    clock.now += gs.QUIET_SECONDS
    return lighting.tick(clock.now)


# ---- the lighting bytes ----------------------------------------------------------------------


def frames(slot):
    """[[(r, g, b) for each light 0-4] for each keyframe played] of a slot's bytes."""
    out = []
    for f in range(slot[0]):
        at = 4 + f * 15
        out.append([tuple(slot[at + 3 * i : at + 3 * i + 3]) for i in range(5)])
    return out


def looks(**zones):
    base = {z: {"effect": "static", "colour_hex": "#000000"} for z in gs.ZONES}
    base.update(zones)
    return base


def test_a_still_look_is_one_keyframe():
    slot = gs.slot_bytes(
        looks(
            left={"effect": "static", "colour_hex": "#ff0000"},
            right={"effect": "static", "colour_hex": "#0000ff"},
            logo={"effect": "none", "colour_hex": "#ffffff"},
        ),
        speed=2,
        brightness=60,
        direction="right",
    )
    assert len(slot) == gs.SLOT_LENGTH
    assert slot[:4] == bytes([1, 5, 20 - gs.SPEEDS[2], 60])
    # Lights 0 and 2 are the left side, 1 and 4 the right, 3 the logo.
    red, blue, off = (255, 0, 0), (0, 0, 255), (0, 0, 0)
    assert frames(slot) == [[red, blue, red, off, blue]]
    assert set(slot[4 + 15 :]) == {0}  # the keyframes not played are cleared


def test_breathing_alternates_with_dark():
    slot = gs.slot_bytes(
        looks(**{z: {"effect": "breath", "colour_hex": "#00ff00"} for z in gs.ZONES}),
        3,
        100,
        "right",
    )
    assert slot[0] == 2 and slot[2] == 20 - gs.SPEEDS[3]
    assert frames(slot) == [[(0, 255, 0)] * 5, [(0, 0, 0)] * 5]


def test_spectrum_and_wave_cycle_through_eight_colours():
    spectrum = gs.slot_bytes(
        looks(**{z: {"effect": "spectrum"} for z in gs.ZONES}), 1, 100, "right"
    )
    assert spectrum[0] == 8
    cycle = frames(spectrum)
    assert [f[0] for f in cycle][:3] == [(255, 0, 0), (255, 191, 0), (128, 255, 0)]
    assert all(len(set(f)) == 1 for f in cycle)  # every light the same colour
    assert len({f[0] for f in cycle}) == 8

    wave = frames(
        gs.slot_bytes(looks(**{z: {"effect": "wave"} for z in gs.ZONES}), 1, 100, "right")
    )
    left, right, logo = 0, 1, 3
    for f in range(8):
        # Moving right: the right side shows what the left showed half a cycle before.
        assert wave[f][right] == wave[(f - 4) % 8][left]
        assert wave[f][logo] == wave[(f - 2) % 8][left]
        assert wave[f][2] == wave[f][left] and wave[f][4] == wave[f][right]
    back = frames(gs.slot_bytes(looks(**{z: {"effect": "wave"} for z in gs.ZONES}), 1, 100, "left"))
    assert back[0][logo] == back[2][left]


def test_a_mixed_look_shares_the_keyframes():
    slot = gs.slot_bytes(
        looks(
            left={"effect": "static", "colour_hex": "#ff0000"},
            right={"effect": "breath", "colour_hex": "#0000ff"},
            logo={"effect": "spectrum"},
        ),
        2,
        100,
        "right",
    )
    cycle = frames(slot)
    assert len(cycle) == 8
    assert {f[0] for f in cycle} == {(255, 0, 0)}
    assert [f[1] for f in cycle[:2]] == [(0, 0, 255), (0, 0, 0)]
    assert len({f[3] for f in cycle}) == 8


def test_only_these_commands_are_allowed():
    allowed = [
        gs.HEARTBEAT,
        gs.EXIT_APP_MODE,
        gs.read_command(0, 55),
        gs.read_command(870, 55),
        gs.write_command(gs.LIGHT_START, b"\x01"),
        gs.write_command(gs.LIGHT_END - 55, bytes(55)),
        gs.write_command(33, bytes([2, 60, 60])),  # report rate and motors
        gs.write_command(57, bytes([5])),  # the lights' sleep timer
    ]
    refused = [
        bytes([0x0F, 0x00, 0x00, 0x3C, 0xFC]),  # firmware update mode
        bytes([0x0F, 0x00, 0x00, 0x3C, 0xFD, 0x01]),  # calibration
        bytes([0x0F, 0x00, 0x00, 0x3C, 0x03, 0x01, 0x03, 0x9E, 0x06]) + bytes(6),  # device ID
        bytes([0x0F, 0x00, 0x00, 0x3C, 0x01]),  # enter profile config
        bytes([0x0F, 0x00, 0x00, 0x3C, 0x02, 0x01]),  # leave, saving
        bytes([0x0F, 0x00, 0x00, 0x3C, 0xE0, 0x01, 0x00]),  # light preview
        bytes([0x0F, 0x00, 0x00, 0x3C, 0x0C, 0x01, 0x01, 0xAA, 0x10]),  # refresh
        gs.write_command(gs.LIGHT_START - 1, b"\x01"),  # before the lighting
        gs.write_command(gs.LIGHT_END - 1, b"\x01\x02"),  # past it
        gs.write_command(0, b"name"),
        gs.write_command(32, bytes([0, 2])),  # wake on lift
        gs.write_command(33, bytes([2, 60, 60, 0])),  # into the audio settings
        gs.write_command(51, bytes(7)),  # stick and trigger settings
        gs.write_command(56, bytes([1, 5])),  # the ABXY switch
        gs.read_command(900, 30),  # past the profile
        gs.read_command(0, 56),
        gs.read_command(0, 0),
        bytes([0x0F, 0x00, 0x00, 0x3C, 0x04, 0x02, 0x00, 0x00, 0x10]),  # profile 2
        gs.write_command(gs.LIGHT_START, b"\x01") + b"\x00",  # longer than it says
        bytes([0x05, 0x01, 0x00, 0x00, 0x10, 0x10]),  # vibration
    ]
    assert all(gs.allowed(c) for c in allowed)
    assert not any(gs.allowed(c) for c in refused), [c.hex() for c in refused if gs.allowed(c)]


def test_the_link_refuses_other_commands(tmp_path):
    node = tmp_path / "hidraw"
    node.write_bytes(b"")
    link = gs.AppModeLink(node)
    with pytest.raises(ValueError):
        link.send(bytes([0x0F, 0x00, 0x00, 0x3C, 0xFC]))
    link.send(gs.HEARTBEAT)
    link.close()
    assert node.read_bytes() == gs.HEARTBEAT.ljust(gs.REPORT_SIZE, b"\x00")


# ---- the controller --------------------------------------------------------------------------


def test_the_controller_gets_lighting_controls(t4k):
    lighting = t4k[0]
    caps = lighting.capabilities()
    assert caps["has_lighting"] and caps["has_brightness"]
    assert caps["zones"] == ["matrix", "left", "right", "logo"]
    assert "onboard" in caps["zone_effects"]["matrix"]
    assert "onboard" not in caps["zone_effects"]["left"]
    assert caps["lighting_note"] == gs.NOTES["ok"]
    assert "has_screensaver_off" not in caps
    assert lighting.get_lighting(PAD)["matrix"]["effect"] == "onboard"
    assert lighting.state(PAD)["brightness"] == 100
    assert lighting.state(PAD)["controller"]["known"] is False
    assert not lighting.handles("input:3537:1005")


def test_nothing_is_sent_until_the_lighting_is_changed(t4k):
    lighting, controller, clock, _ = t4k
    lighting.resume()
    assert lighting.tick(clock.now) is None
    clock.now += 60
    assert lighting.tick(clock.now) is None
    assert controller.rumbled == [] and controller.sent == []


def test_a_change_is_saved_a_moment_later(t4k):
    lighting, controller, clock, _ = t4k
    before = bytes(controller.profile)
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    assert lighting.tick(clock.now) == pytest.approx(gs.QUIET_SECONDS)
    assert controller.rumbled == []
    assert settle(t4k) is None
    assert controller.rumbled == ["/dev/input/event7"]
    assert controller.sent[0] == gs.HEARTBEAT and controller.sent[-1] == gs.EXIT_APP_MODE
    assert not controller.app  # back in XInput mode
    assert frames(controller.slot(0)) == [[(255, 0, 0)] * 5]
    assert controller.slot(0)[:4] == bytes([1, 5, 20 - gs.SPEEDS[2], 100])
    # Only slot 0's bytes changed, and only the changed ones were written.
    changed = [i for i, (a, b) in enumerate(zip(before, controller.profile)) if a != b]
    assert changed and min(changed) >= SLOT0 and max(changed) < SLOT0 + gs.SLOT_LENGTH
    first, last = min(changed), max(changed)
    assert controller.written_bytes() == last - first + 1
    assert all(len(c) <= 9 + gs.CHUNK for c in controller.writes())
    saved = json.loads(lighting.path.read_text())
    assert saved["pending"] is False and saved["mode"] == "app"
    assert bytes.fromhex(saved["original"]) == original_section()


def test_quick_changes_are_saved_once(t4k):
    lighting, controller, clock, _ = t4k
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    clock.now += 1
    lighting.set_lighting(PAD, "left", "static", "#0000ff", 2)
    clock.now += 1
    lighting.set_brightness(PAD, 40)
    assert lighting.tick(clock.now) == pytest.approx(gs.QUIET_SECONDS)
    settle(t4k)
    assert len(controller.rumbled) == 1 and controller.links == 1
    assert controller.slot(0)[3] == 40
    assert frames(controller.slot(0))[0][0] == (0, 0, 255)
    assert frames(controller.slot(0))[0][1] == (255, 0, 0)
    assert lighting.get_lighting(PAD)["left"] == {
        "effect": "static",
        "colour_hex": "#0000ff",
        "speed": 2,
        "direction": "right",
    }
    assert "matrix" not in lighting.get_lighting(PAD)  # the zones differ


def test_the_same_look_again_writes_nothing(t4k):
    lighting, controller, _, _ = t4k
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    settle(t4k)
    controller.sent.clear()
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    settle(t4k)
    assert controller.writes() == [] and controller.sent[-1] == gs.EXIT_APP_MODE


def test_the_look_goes_into_the_slot_that_plays(t4k):
    lighting, controller, _, _ = t4k
    controller.profile[gs.LIGHT_START] = 2
    slot0 = controller.slot(0)
    lighting.set_lighting(PAD, "matrix", "breath", "#00ff00", 1)
    settle(t4k)
    assert controller.slot(0) == slot0
    assert frames(controller.slot(2)) == [[(0, 255, 0)] * 5, [(0, 0, 0)] * 5]
    assert controller.profile[gs.LIGHT_START] == 2


def test_built_in_puts_back_the_lighting_it_had(t4k):
    lighting, controller, _, _ = t4k
    lighting.set_lighting(PAD, "matrix", "spectrum", "#ffffff", 3)
    settle(t4k)
    lighting.set_lighting(PAD, "logo", "static", "#ffffff", 3)
    settle(t4k)
    assert controller.lighting() != original_section()
    with pytest.raises(ValueError, match="pick All"):
        lighting.set_lighting(PAD, "left", "onboard", "#ffffff", 2)
    lighting.set_lighting(PAD, "matrix", "onboard", "#ffffff", 2)
    settle(t4k)
    assert controller.lighting() == original_section()
    assert json.loads(lighting.path.read_text())["original"] is None
    assert lighting.get_lighting(PAD)["matrix"]["effect"] == "onboard"

    # Built-in again, with nothing to put back: the controller isn't touched.
    controller.sent.clear()
    lighting.set_lighting(PAD, "matrix", "onboard", "#ffffff", 2)
    assert settle(t4k) is None
    assert controller.sent == [] and len(controller.rumbled) == 3
    assert json.loads(lighting.path.read_text())["pending"] is False


def test_it_tries_the_rumble_again(t4k):
    lighting, controller, _, _ = t4k
    controller.stubborn = 2
    controller.mirror = True
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    settle(t4k)
    # The controller's own node first, then the remapper's mirror of it.
    assert controller.rumbled == ["/dev/input/event7", "/dev/input/event263", "/dev/input/event7"]
    assert frames(controller.slot(0)) == [[(255, 0, 0)] * 5]


def test_it_gives_up_and_says_so(t4k):
    lighting, controller, clock, _ = t4k
    controller.stubborn = 1000
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    assert settle(t4k) == gs.RETRY_SECONDS
    for _ in range(gs.RETRIES - 1):
        clock.now += gs.RETRY_SECONDS
        assert lighting.tick(clock.now) == gs.RETRY_SECONDS
    clock.now += gs.RETRY_SECONDS
    assert lighting.tick(clock.now) is None
    assert len(controller.rumbled) == gs.ENTER_ATTEMPTS * (gs.RETRIES + 1)
    assert lighting.capabilities()["lighting_note"] == gs.NOTES["error"]
    assert lighting.tick(clock.now + 600) is None  # no more tries on its own

    controller.stubborn = 0
    lighting.set_brightness(PAD, 50)  # another change tries again
    settle(t4k)
    assert controller.slot(0)[3] == 50
    assert lighting.capabilities()["lighting_note"] == gs.NOTES["ok"]


def test_a_change_made_while_saving_is_saved_next(t4k):
    lighting, controller, clock, _ = t4k
    controller.during_send = lambda: lighting.set_lighting(PAD, "matrix", "static", "#0000ff", 2)
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    assert settle(t4k) == pytest.approx(gs.QUIET_SECONDS)
    assert frames(controller.slot(0))[0][0] == (255, 0, 0)
    assert json.loads(lighting.path.read_text())["pending"] is True
    settle(t4k)
    assert frames(controller.slot(0))[0][0] == (0, 0, 255)
    assert json.loads(lighting.path.read_text())["pending"] is False


def test_already_in_app_mode(t4k):
    lighting, controller, _, _ = t4k
    controller.app = True
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    settle(t4k)
    assert controller.rumbled == []
    assert frames(controller.slot(0)) == [[(255, 0, 0)] * 5]


def test_no_rule_for_its_app_mode(t4k):
    lighting, controller, clock, rule = t4k
    rule["there"] = False
    caps = lighting.capabilities()
    assert caps == {"has_lighting": False, "lighting_note": gs.NOTES["no-access"]}
    with pytest.raises(ValueError, match="System page"):
        lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    rule["there"] = True
    assert lighting.capabilities()["has_lighting"] is False  # the answer is kept a moment
    clock.now += gs.RULE_SECONDS + 1
    assert lighting.capabilities()["has_lighting"] is True


def test_a_root_only_app_mode(t4k):
    lighting, controller, clock, _ = t4k
    controller.root_only = True
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    assert settle(t4k) == gs.DENIED_SECONDS
    assert lighting.capabilities()["lighting_note"] == gs.NOTES["no-access"]
    assert controller.writes() == []
    controller.root_only = False
    controller.app = False  # it went back to XInput mode by itself
    clock.now += gs.DENIED_SECONDS
    assert lighting.capabilities()["has_lighting"] is True
    lighting.tick(clock.now)
    assert frames(controller.slot(0)) == [[(255, 0, 0)] * 5]


def test_unplugged(t4k):
    lighting, controller, clock, _ = t4k
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    controller.plugged = False
    assert settle(t4k) == gs.SCAN_SECONDS
    with pytest.raises(LookupError):
        lighting.get_lighting(PAD)
    with pytest.raises(LookupError):
        lighting.set_brightness(PAD, 10)
    controller.plugged = True
    clock.now += gs.SCAN_SECONDS
    lighting.tick(clock.now)
    assert frames(controller.slot(0)) == [[(255, 0, 0)] * 5]


def test_a_change_left_unsent_is_sent_after_a_restart(t4k, tmp_path):
    lighting, controller, clock, _ = t4k
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    again = gs.GameSirLighting(
        path=lighting.path,
        find_app=controller.find_app,
        find_pads=controller.pads,
        rumble=controller.rumble,
        open_link=controller.open,
        has_rule=lambda: True,
        accessible=lambda node: True,
        clock=clock,
        sleep=clock.sleep,
    )
    assert again.tick(clock.now + 60) is None  # nothing until it resumes
    again.resume()
    assert again.tick(clock.now) == pytest.approx(gs.START_SECONDS)
    clock.now += gs.START_SECONDS
    again.tick(clock.now)
    assert frames(controller.slot(0)) == [[(255, 0, 0)] * 5]


def test_refused_looks(t4k):
    lighting = t4k[0]
    with pytest.raises(ValueError):
        lighting.set_lighting(PAD, "matrix", "ripple", "#ff0000", 2)
    with pytest.raises(ValueError):
        lighting.set_lighting(PAD, "scroll", "static", "#ff0000", 2)
    with pytest.raises(ValueError):
        lighting.set_lighting(PAD, "matrix", "static", "red", 2)
    with pytest.raises(ValueError, match="per-key"):
        lighting.set_frame(PAD, [["#ff0000"]])
    with pytest.raises(LookupError):
        lighting.get_lighting("input:045e:028e")


def test_looks_are_kept(t4k):
    lighting, controller, clock, _ = t4k
    lighting.set_lighting(PAD, "right", "wave", "#123456", 3, "left")
    lighting.set_brightness(PAD, 70)
    again = gs.GameSirLighting(path=lighting.path, find_pads=controller.pads, has_rule=lambda: True)
    assert again.get_lighting(PAD) == lighting.get_lighting(PAD)
    assert again.get_lighting(PAD)["right"]["direction"] == "left"
    assert again.state(PAD)["brightness"] == 70


def test_a_damaged_file_starts_over(tmp_path):
    path = tmp_path / "gamesir.json"
    path.write_text(
        json.dumps(
            {
                "mode": "app",
                "zones": {"left": {"effect": "ripple"}, "logo": {"effect": "static"}, "x": {}},
                "speed": "fast",
                "brightness": 400,
                "original": "abcd",
                "direction": "up",
            }
        )
    )
    s = gs.GameSirLighting(path=path)._settings
    assert s["zones"] == {"logo": {"effect": "static", "colour_hex": "#00ff41"}}
    assert (s["speed"], s["brightness"], s["original"], s["direction"]) == (2, 100, None, "right")
    path.write_text("{not json")
    assert gs.GameSirLighting(path=path)._settings["mode"] == "onboard"


def test_off_in_mock_mode(tmp_path):
    lighting = gs.GameSirLighting(path=tmp_path / "g.json", enabled=False, find_pads=lambda: ["x"])
    assert lighting.capabilities() == {}
    assert lighting.state(PAD) == {}
    with pytest.raises(LookupError):
        lighting.get_lighting(PAD)
    lighting.start()
    assert lighting._thread is None


def test_finding_the_app_mode_node(tmp_path):
    for name, device, descriptor in (
        ("hidraw2", "0003:1532:00AA.0003", b"\x05\x01"),
        ("hidraw11", "0003:3537:9129.0010", b"\x05\x01\x09\x05"),  # its pad interface
        ("hidraw12", "0003:3537:9129.0011", b"\x05\x01\x06\xf0\xff\x09\x01"),
    ):
        (tmp_path / "devices" / device).mkdir(parents=True)
        (tmp_path / "devices" / device / "report_descriptor").write_bytes(descriptor)
        (tmp_path / "class" / name).mkdir(parents=True)
        (tmp_path / "class" / name / "device").symlink_to(tmp_path / "devices" / device)
    assert gs.app_node(tmp_path / "class") == gs.Path("/dev/hidraw12")
    assert gs.app_node(tmp_path / "nothing") is None


def test_finding_the_udev_rule(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "a" / "60-other.rules").write_text('ATTRS{idVendor}=="3537", MODE="0660"\n')
    assert not gs.rule_installed((tmp_path / "a", tmp_path / "b", tmp_path / "missing"))
    (tmp_path / "b" / "99-razerctrl-gamesir.rules").write_text(
        'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3537", ATTRS{idProduct}=="9129", MODE="0660"\n'
    )
    assert gs.rule_installed((tmp_path / "a", tmp_path / "b"))


# ---- profiles and the API --------------------------------------------------------------------


@pytest.fixture
def client():
    return api_client()


def gamesir_entry():
    from backend.src import input_devices

    return input_devices._entry(
        PAD, "GameSir T4 Kaleid", "controller", (0x3537, 0x1004), 3, "xbox-controller", "3537:1004"
    )


def test_the_routes_reach_the_controller(client, t4k, monkeypatch):
    from backend.src import main

    lighting, controller, _, _ = t4k
    use_driver(monkeypatch, lighting, real_inputs=True)
    monkeypatch.setattr(main.input_devices, "list_devices", lambda: [gamesir_entry()])
    monkeypatch.setattr(main.input_devices, "get_device_state", lambda serial: {"name": "x"})
    [pad] = [d for d in client.get("/api/devices").json() if d["id"] == PAD]
    assert pad["capabilities"]["has_lighting"] and pad["capabilities"]["has_remap"]
    assert pad["capabilities"]["zones"] == ["matrix", "left", "right", "logo"]
    assert pad["remap_id"] == "3537:1004"  # bindings stay where they were
    body = {"serial": PAD, "zone": "logo", "effect": "static", "colour_hex": "#0000ff"}
    assert client.post("/api/lighting", json=body).status_code == 200
    assert client.post("/api/brightness", json={"serial": PAD, "brightness": 40}).status_code == 200
    assert client.get(f"/api/device/{PAD}").json()["brightness"] == 40
    assert client.get(f"/api/lighting/{PAD}").json()["logo"]["colour_hex"] == "#0000ff"
    screensaver = client.post("/api/lighting/screensaver", json={"serial": PAD, "enabled": True})
    assert screensaver.status_code == 400
    assert client.post("/api/lighting", json=dict(body, effect="ripple")).status_code == 400
    settle(t4k)
    assert frames(controller.slot(0))[0][3] == (0, 0, 255)  # dimmed by the controller
    assert controller.slot(0)[3] == 40
    assert main.engine.driver_for(PAD) is lighting


def test_profiles_save_and_put_back_its_lights(t4k, tmp_path, monkeypatch):
    from backend.src import input_devices
    from backend.src.engine import Engine
    from backend.src.engine.drivers.openrazer_stub import OpenRazerService
    from backend.src.profiles import ProfileManager, ProfileStore
    from backend.tests.test_profiles import FakeRemaps

    lighting, controller, _, _ = t4k
    entry = gamesir_entry()
    entry["capabilities"].update(lighting.capabilities())
    remaps = FakeRemaps()
    manager = ProfileManager(
        ProfileStore(tmp_path / "profiles", tmp_path / "state.json"),
        Engine([lighting], OpenRazerService(), remaps),
        remaps,
        lambda: [entry],
        True,
    )
    monkeypatch.setattr(input_devices, "get_device_state", lambda serial: {"name": gs.NAME})
    lighting.set_lighting(PAD, "left", "static", "#ff0000", 3)
    lighting.set_lighting(PAD, "right", "breath", "#0000ff", 3)
    lighting.set_brightness(PAD, 60)
    saved = manager.capture("Couch", {PAD: {"lighting": True}})["devices"][0]
    assert set(saved["lighting"]) == {"left", "right", "logo"}
    assert saved["brightness"] == 60

    lighting.set_lighting(PAD, "matrix", "onboard", "#ffffff", 2)
    lighting.set_brightness(PAD, 100)
    result = manager.apply("Couch")["results"][0]
    assert result["status"] == "applied", result
    assert lighting.get_lighting(PAD) == saved["lighting"]
    settle(t4k)
    assert len(controller.rumbled) == 1  # the whole profile in one visit
    cycle = frames(controller.slot(0))
    assert cycle[0][0] == (255, 0, 0) and cycle[1][1] == (0, 0, 0)
    assert controller.slot(0)[3] == 60


def test_the_mock_gamesir(client):
    [pad] = [d for d in client.get("/api/devices").json() if d["id"] == "gamesir-mock-001"]
    assert pad["type"] == "controller" and pad["capabilities"]["has_lighting"]
    assert pad["capabilities"]["zones"] == ["matrix", "left", "right", "logo"]
    assert pad["remap_id"] == "3537:1004"
    assert client.get("/api/lighting/gamesir-mock-001").json()["matrix"]["effect"] == "onboard"


# ---- the controller's settings ----------------------------------------------------------------


def settings_bytes(controller):
    return bytes(controller.profile[gs.SETTINGS_START : gs.SETTINGS_START + gs.SETTINGS_LENGTH])


def as_shipped(controller):
    """The settings the test controller had: 250 Hz, rumble 60/60, lights asleep after 10 min."""
    controller.profile[32:34] = bytes([1, 0])
    controller.profile[34:36] = bytes([60, 60])
    controller.profile[51:58] = bytes([0, 0, 0, 0, 0, 0, 10])


def test_settings_bytes_read_as_gamesirs_app_reads_them():
    block = bytearray(gs.SETTINGS_LENGTH)
    block[1], block[2], block[3], block[25] = 0b01, 60, 55, 20
    assert gs.read_settings(bytes(block)) == {
        "report_rate": 500,
        "rumble": [60, 60],
        "lights_off": 20,
    }
    block[1] = 0b11  # bit 1 wins, as in GameSir's app
    assert gs.read_settings(bytes(block))["report_rate"] == 1000
    block[1] = 0b11110100  # other bits are kept when the rate is written
    target = gs.settings_target(bytes(block), {"report_rate": 500, "lights_off": 0})
    assert target[1] == 0b11110101 and target[25] == 0
    assert target[:1] + target[2:25] == bytes(block[:1] + block[2:25])


def test_settings_are_checked():
    assert gs.check_settings() == {}
    assert gs.check_settings(1000, [30, 100], 0) == {
        "report_rate": 1000,
        "rumble": [30, 100],
        "lights_off": 0,
    }
    for bad, why in (
        ({"report_rate": 125}, "250, 500, 1000"),
        ({"rumble": [0, 60]}, "30, 40, 60, 80, 100"),  # off isn't offered
        ({"rumble": [60]}, "each side"),
        ({"lights_off": 15}, "1, 5, 10 or 20"),
    ):
        with pytest.raises(ValueError, match=why):
            gs.check_settings(**bad)


def test_the_report_rate_rumble_and_lights_timer_are_written(t4k):
    lighting, controller, clock, _ = t4k
    as_shipped(controller)
    before = bytes(controller.profile)
    shown = lighting.set_controller_settings(PAD, report_rate=1000, rumble=[80, 40], lights_off=0)
    assert shown["report_rate"] == 1000 and shown["pending"] and not shown["known"]
    assert lighting.tick(clock.now) == pytest.approx(gs.QUIET_SECONDS)
    assert settle(t4k) is None
    assert controller.profile[33:36] == bytes([0b10, 80, 40]) and controller.profile[57] == 0
    # Only bytes 33-35 and 57 changed, and the lighting wasn't touched.
    changed = [i for i, (a, b) in enumerate(zip(before, controller.profile)) if a != b]
    assert changed == [33, 34, 35, 57]
    assert [c[6:9] for c in controller.writes()] == [bytes([0, 33, 3]), bytes([0, 57, 1])]
    state = lighting.state(PAD)["controller"]
    assert state["known"] and not state["pending"] and state["read_at"]
    assert (state["report_rate"], state["rumble"], state["lights_off"]) == (1000, [80, 40], 0)
    assert json.loads(lighting.path.read_text())["controller"] == {}  # nothing left to send
    assert lighting.get_lighting(PAD)["matrix"]["effect"] == "onboard"


def test_reading_the_settings_writes_nothing(t4k):
    lighting, controller, _, _ = t4k
    as_shipped(controller)
    lighting.read_controller_settings(PAD)
    settle(t4k)
    assert controller.writes() == [] and controller.sent[-1] == gs.EXIT_APP_MODE
    state = lighting.state(PAD)["controller"]
    assert (state["report_rate"], state["rumble"], state["lights_off"]) == (250, [60, 60], 10)
    # A lighting change reads them too.
    controller.profile[33] = 0b01
    lighting.set_lighting(PAD, "matrix", "static", "#ff0000", 2)
    settle(t4k)
    assert lighting.state(PAD)["controller"]["report_rate"] == 500


def test_the_same_settings_again_write_nothing(t4k):
    lighting, controller, _, _ = t4k
    as_shipped(controller)
    lighting.set_controller_settings(PAD, report_rate=250, rumble=[60, 60])
    settle(t4k)
    assert controller.writes() == []


def test_a_setting_that_doesnt_stick_is_reported(t4k):
    lighting, controller, clock, _ = t4k
    as_shipped(controller)
    real_send = FakeLink.send

    def stuck(link, command):
        real_send(link, command)
        if bytes(command[:5]) == gs.COMMAND + bytes([gs.WRITE]) and command[7] == 33:
            controller.profile[33] = 0  # the controller ignores the new rate

    FakeLink.send = stuck
    try:
        lighting.set_controller_settings(PAD, report_rate=500)
        for _ in range(gs.RETRIES + 1):
            clock.now += gs.RETRY_SECONDS
            lighting.tick(clock.now)
    finally:
        FakeLink.send = real_send
    state = lighting.state(PAD)["controller"]
    assert state["status"] == "error" and state["pending"]
    assert state["report_rate"] == 500  # still wanted


def test_settings_left_unsent_survive_a_restart(t4k, tmp_path):
    lighting, controller, clock, _ = t4k
    as_shipped(controller)
    lighting.set_controller_settings(PAD, lights_off=5)
    again = gs.GameSirLighting(
        path=lighting.path,
        find_app=controller.find_app,
        find_pads=controller.pads,
        rumble=controller.rumble,
        open_link=controller.open,
        has_rule=lambda: True,
        accessible=lambda node: True,
        clock=clock,
        sleep=clock.sleep,
    )
    again.resume()
    clock.now += gs.START_SECONDS
    again.tick(clock.now)
    assert controller.profile[57] == 5


def test_the_controller_settings_routes(client, t4k, monkeypatch):
    from backend.src import main

    lighting, controller, _, _ = t4k
    as_shipped(controller)
    use_driver(monkeypatch, lighting, real_inputs=True)
    monkeypatch.setattr(main.input_devices, "list_devices", lambda: [gamesir_entry()])
    monkeypatch.setattr(main.input_devices, "get_device_state", lambda serial: {"name": "x"})
    [pad] = [d for d in client.get("/api/devices").json() if d["id"] == PAD]
    assert pad["capabilities"]["report_rates"] == [250, 500, 1000]
    url = "/api/controller/settings"
    assert client.post(url, json={"serial": PAD, "report_rate": 1000}).status_code == 200
    assert client.post(url, json={"serial": PAD, "report_rate": 125}).status_code == 400
    assert client.post(url, json={"serial": PAD}).status_code == 400
    assert client.post(url, json={"serial": "nope", "report_rate": 500}).status_code == 404
    assert client.get(f"/api/device/{PAD}").json()["controller"]["report_rate"] == 1000
    settle(t4k)
    assert controller.profile[33] == 0b10
    assert client.post(f"{url}/read", json={"serial": PAD}).status_code == 200


def test_the_mock_gamesirs_settings(client):
    url = "/api/controller/settings"
    state = client.get("/api/device/gamesir-mock-001").json()["controller"]
    assert (state["report_rate"], state["rumble"], state["lights_off"]) == (250, [60, 60], 10)
    try:
        body = {"serial": "gamesir-mock-001", "report_rate": 1000, "rumble": [100, 100]}
        assert client.post(url, json=body).status_code == 200
        state = client.get("/api/device/gamesir-mock-001").json()["controller"]
        assert state["report_rate"] == 1000 and state["rumble"] == [100, 100]
        assert client.post(url, json={**body, "lights_off": 3}).status_code == 400
        assert client.post(url, json={**body, "serial": "viper-mock-001"}).status_code == 400
    finally:
        client.post(
            url, json={"serial": "gamesir-mock-001", "report_rate": 250, "rumble": [60, 60]}
        )
