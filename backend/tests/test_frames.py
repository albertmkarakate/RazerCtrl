"""Per-key colours: checking frames, remembering them, and the OpenRazer service drawing them
again after a device is plugged in again or the daemon restarts.

The service is loaded with the stand-ins in fake_openrazer.py (the `razer` fixture), so these
tests need neither OpenRazer nor D-Bus, and they never reach a real device.
"""

import pytest

from backend.src.frames import FrameStore, check_frame, to_rgb

GREEN, RED, OFF = "#44d62c", "#ff0000", "#000000"


def frame_of(rows, cols, colour=GREEN):
    return [[colour] * cols for _ in range(rows)]


# ---- checking ------------------------------------------------------------------------------


def test_a_frame_is_checked_and_its_colours_written_the_same_way():
    assert check_frame([["#ABCDEF", "123456"]], 1, 2) == [["#abcdef", "#123456"]]
    assert to_rgb("#44d62c") == (0x44, 0xD6, 0x2C)


@pytest.mark.parametrize(
    "frame, message",
    [
        ([[GREEN, GREEN]], "has 2 rows of 2 colours"),  # a row missing
        ([[GREEN], [GREEN, GREEN]], "has 2 rows of 2 colours"),  # a short row
        ("#44d62c", "has 2 rows of 2 colours"),
        ([[GREEN, "green"], [GREEN, GREEN]], "'green' isn't a colour"),
        ([[GREEN, None], [GREEN, GREEN]], "None isn't a colour"),
    ],
)
def test_a_frame_that_does_not_fit_is_refused(frame, message):
    with pytest.raises(ValueError, match=message):
        check_frame(frame, 2, 2)


# ---- remembering ---------------------------------------------------------------------------

LOOK = ["static", [68, 214, 44], 2, 1]
MARKER = {"daemon": ":1.5", "hid": ["0003:1532:022B.0001"]}


def test_a_remembered_frame_is_showing_until_the_device_changes(tmp_path):
    store = FrameStore(tmp_path / "frames.json")
    assert store.check("pad", LOOK, MARKER) is None
    store.remember("pad", frame_of(1, 2), LOOK, MARKER)
    assert store.check("pad", LOOK, MARKER) == "showing"

    # Plugged in again: the daemon put the old effect back, so the frame is to be drawn again.
    replugged = {"daemon": ":1.5", "hid": ["0003:1532:022B.0004"]}
    assert store.check("pad", LOOK, replugged) == "lost"
    store.moved_on("pad", replugged)
    assert store.check("pad", LOOK, replugged) == "showing"

    # Another app set an effect: the frame is gone for good.
    assert store.check("pad", ["spectrum", [], 2, 1], replugged) is None
    assert store.serials() == []


def test_frames_are_kept_across_restarts(tmp_path):
    path = tmp_path / "frames.json"
    FrameStore(path).remember("pad", frame_of(1, 2), LOOK, MARKER)
    again = FrameStore(path)
    assert again.get("pad")["frame"] == frame_of(1, 2)
    assert again.check("pad", LOOK, MARKER) == "showing"

    path.write_text("{not json")
    assert FrameStore(path).serials() == []


# ---- the OpenRazer service, with stand-ins for the daemon -----------------------------------


def pad(daemon):
    return daemon.devices[0]


def test_the_matrix_size_is_listed(razer):
    svc, _ = razer
    sizes = {d["id"]: d["capabilities"]["matrix"] for d in svc.get_devices()}
    assert sizes == {"PAD": [4, 6], "MOUSE": None}


def test_the_profile_lights_are_read(razer):
    svc, _ = razer
    assert svc.get_device_state("PAD")["profile_leds"] == {
        "red": False,
        "green": False,
        "blue": True,
    }
    assert "profile_leds" not in svc.get_device_state("MOUSE")


def test_a_frame_is_drawn_and_read_back(razer):
    svc, daemon = razer
    frame = frame_of(4, 6)
    frame[0][0] = RED
    assert svc.set_frame("PAD", frame)
    drawn = pad(daemon).fx.advanced.drawn
    assert len(drawn) == 1 and drawn[0][(0, 0)] == (255, 0, 0) and drawn[0][(3, 5)] == (68, 214, 44)
    assert svc.get_lighting("PAD")["matrix"] == {"effect": "custom", "frame": frame}


def test_frames_that_do_not_fit_are_refused(razer):
    svc, _ = razer
    with pytest.raises(ValueError, match="no per-key lighting"):
        svc.set_frame("MOUSE", [[GREEN]])
    with pytest.raises(ValueError, match="4 rows of 6 colours"):
        svc.set_frame("PAD", frame_of(1, 6))
    with pytest.raises(LookupError):
        svc.set_frame("NOPE", frame_of(4, 6))


def test_an_effect_replaces_the_frame(razer):
    svc, _ = razer
    svc.set_frame("PAD", frame_of(4, 6))
    svc.set_lighting("PAD", "matrix", "spectrum", GREEN, 2, "right")
    assert svc.get_lighting("PAD")["matrix"]["effect"] == "spectrum"
    assert svc.frames.serials() == []


def test_another_app_changing_the_effect_ends_the_frame(razer):
    svc, daemon = razer
    svc.set_frame("PAD", frame_of(4, 6))
    pad(daemon).fx.effect = "wave"  # set by another app
    assert svc.get_lighting("PAD")["matrix"]["effect"] != "custom"
    assert svc.restore_frames() == []
    assert len(pad(daemon).fx.advanced.drawn) == 1


def test_a_frame_is_drawn_again_after_the_device_is_plugged_in_again(razer):
    svc, daemon = razer
    svc.set_frame("PAD", frame_of(4, 6, RED))
    assert svc.restore_frames() == []  # still showing: nothing to do

    daemon.hid[0x022B] = []  # unplugged
    assert svc.restore_frames() == []
    daemon.hid[0x022B] = ["0007", "0008"]  # back, showing the daemon's old effect
    assert svc.get_lighting("PAD")["matrix"]["effect"] == "static"

    assert svc.restore_frames() == ["PAD"]
    assert len(pad(daemon).fx.advanced.drawn) == 2
    assert svc.get_lighting("PAD")["matrix"] == {"effect": "custom", "frame": frame_of(4, 6, RED)}
    assert svc.restore_frames() == []


def test_a_frame_is_drawn_again_after_the_daemon_restarts(razer):
    svc, daemon = razer
    svc.set_frame("PAD", frame_of(4, 6))
    connects = daemon.connects
    daemon.owner = ":1.42"
    assert svc.restore_frames() == ["PAD"]
    assert daemon.connects == connects + 1  # reconnected to the new daemon first


def test_a_frame_is_drawn_again_after_a_restart_that_looks_the_same(razer):
    """The daemon starts at the same point each time the computer does, so it often gets the same
    D-Bus name, and the devices the same HID names. Only the session bus is another one."""
    svc, daemon = razer
    svc.set_frame("PAD", frame_of(4, 6))
    daemon.bus = "bbbb"
    assert svc.get_lighting("PAD")["matrix"]["effect"] != "custom"  # it isn't showing
    assert svc.restore_frames() == ["PAD"]
    assert len(pad(daemon).fx.advanced.drawn) == 2
    assert svc.restore_frames() == []
    assert svc.get_lighting("PAD")["matrix"]["effect"] == "custom"


def test_a_frame_saved_before_the_bus_was_noted_is_drawn_again(razer):
    svc, daemon = razer
    svc.set_frame("PAD", frame_of(4, 6))
    svc.frames.moved_on("PAD", {"daemon": ":1.5", "hid": svc._marker(pad(daemon))["hid"]})
    assert svc.restore_frames() == ["PAD"]
    assert svc.restore_frames() == []


def test_a_frame_is_kept_while_the_daemon_cannot_be_read(razer, monkeypatch):
    svc, daemon = razer
    svc.set_frame("PAD", frame_of(4, 6))
    monkeypatch.setattr(type(svc), "_look", lambda self, device: [None, [], None, None])
    assert "custom" not in str(svc.get_lighting("PAD"))
    assert svc.restore_frames() == []
    assert svc.frames.serials() == ["PAD"]
