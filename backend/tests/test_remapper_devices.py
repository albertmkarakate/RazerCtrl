"""The remapper against fake keyboards, mice and controllers made with uinput.

Needs read/write access to /dev/uinput (the input group), and is skipped without it. The fake
devices are grabbed before anything is sent to them, and the remapper only sends keys desktops
ignore (KEY_MACRO*), so nothing is typed into the desktop while these run.
"""

import errno
import os
import select
import threading
import time

import pytest

evdev = pytest.importorskip("evdev")

from evdev import ecodes as e, ff  # noqa: E402

from backend.src import input_devices, remapper  # noqa: E402


def _can_make_devices():
    """Whether this machine lets us create input devices and read them back."""
    if not os.access("/dev/uinput", os.R_OK | os.W_OK):
        return False
    try:
        evdev.UInput({e.EV_KEY: [e.KEY_MACRO10]}, name="RazerCtrl Test Probe").close()
    except Exception:
        return False
    return True


if not _can_make_devices():
    pytest.skip(
        "needs /dev/uinput and the input devices it creates (the input group)",
        allow_module_level=True,
    )

KEY = e.EV_KEY
KEY_CAPS = {
    KEY: [e.KEY_A, e.KEY_B, e.KEY_C, e.KEY_LEFTCTRL, e.KEY_LEFTALT, e.KEY_BACKSPACE, e.KEY_MACRO10]
}
STICK = evdev.AbsInfo(0, -32768, 32767, 16, 128, 0)
TRIGGER = evdev.AbsInfo(0, 0, 255, 0, 0, 0)
HAT = evdev.AbsInfo(0, -1, 1, 0, 0, 0)
PAD_CAPS = {
    KEY: [
        e.BTN_A,
        e.BTN_B,
        e.BTN_X,
        e.BTN_Y,
        e.BTN_TL,
        e.BTN_TR,
        e.BTN_SELECT,
        e.BTN_START,
        e.BTN_MODE,
        e.BTN_THUMBL,
        e.BTN_THUMBR,
    ],
    e.EV_ABS: [
        (e.ABS_X, STICK),
        (e.ABS_Y, STICK),
        (e.ABS_RX, STICK),
        (e.ABS_RY, STICK),
        (e.ABS_Z, TRIGGER),
        (e.ABS_RZ, TRIGGER),
        (e.ABS_HAT0X, HAT),
        (e.ABS_HAT0Y, HAT),
    ],
}
RUMBLE = [e.FF_RUMBLE, e.FF_PERIODIC, e.FF_SINE, e.FF_GAIN]


@pytest.fixture
def fake_device(monkeypatch):
    """make(caps, name): a fake device the remapper treats as the one behind 1234:5678."""
    made = []

    def make(caps, name, **kwargs):
        ui = evdev.UInput(
            caps, name=name, vendor=0x1234, product=0x5678, phys="razerctrl-test/hw", **kwargs
        )
        made.append(ui)
        time.sleep(0.2)  # let udev set the node up
        monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): [ui.device.path])
        return ui

    monkeypatch.setattr(remapper, "_release_wait", lambda devices: None)
    yield make
    for ui in made:
        try:
            ui.close()
        except Exception:
            pass


@pytest.fixture
def session():
    """start(bindings, on_panic=None): a running remap of the fake device."""
    started = []

    def start(bindings, on_panic=lambda: None):
        s = remapper.Session("1234:5678", bindings, {}, on_panic)
        s.start()
        assert s.ready.wait(5)
        started.append(s)
        assert s.active and s.error is None, s.error
        return s

    yield start
    for s in started:
        s.stop()


def reader(ui):
    """A new reader of a uinput device's node."""
    return evdev.InputDevice(ui.device.path)


def events(dev, wait=0.3):
    """The key, wheel and axis events a device sends within `wait` seconds."""
    out, end = [], time.monotonic() + wait
    while (left := end - time.monotonic()) > 0:
        if select.select([dev.fd], [], [], left)[0]:
            try:
                out += [
                    (ev.type, ev.code, ev.value)
                    for ev in dev.read()
                    if ev.type in (KEY, e.EV_REL, e.EV_ABS)
                ]
            except BlockingIOError:
                pass
    return out


def send(ui, *events_):
    for ev_type, code, value in events_:
        ui.write(ev_type, code, value)
    ui.syn()


def tap(ui, code):
    send(ui, (KEY, code, 1))
    send(ui, (KEY, code, 0))


# ---- keyboards and mice ----------------------------------------------------------------------


def test_keys_combos_and_passthrough(fake_device, session):
    hw = fake_device(KEY_CAPS, "RazerCtrl Test Keyboard")
    s = session(
        {"KEY_A": "key:KEY_MACRO1", "KEY_B": "key:KEY_MACRO2+KEY_MACRO3", "KEY_C": "No Action"}
    )
    out, raw = reader(s.nodes[0][1]), reader(hw)
    for code in (e.KEY_A, e.KEY_B, e.KEY_C, e.KEY_MACRO10):
        tap(hw, code)
    assert events(out) == [
        (KEY, e.KEY_MACRO1, 1),
        (KEY, e.KEY_MACRO1, 0),
        (KEY, e.KEY_MACRO2, 1),
        (KEY, e.KEY_MACRO3, 1),
        (KEY, e.KEY_MACRO3, 0),
        (KEY, e.KEY_MACRO2, 0),
        (KEY, e.KEY_MACRO10, 1),  # unbound: passes straight through
        (KEY, e.KEY_MACRO10, 0),
    ]
    assert events(raw, 0.1) == []  # grabbed: nothing else sees the real keyboard


def test_wheel_directions(fake_device, session):
    caps = {KEY: [e.BTN_LEFT, e.BTN_RIGHT], e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL]}
    hw = fake_device(caps, "RazerCtrl Test Mouse")
    s = session({"REL_WHEEL+": "key:KEY_MACRO1", "REL_WHEEL-": "key:KEY_MACRO2"})
    out = reader(s.nodes[0][1])
    send(hw, (e.EV_REL, e.REL_WHEEL, 1))
    send(hw, (e.EV_REL, e.REL_WHEEL, -2))
    assert events(out) == [
        (KEY, e.KEY_MACRO1, 1),
        (KEY, e.KEY_MACRO1, 0),
        (KEY, e.KEY_MACRO2, 1),
        (KEY, e.KEY_MACRO2, 0),
        (KEY, e.KEY_MACRO2, 1),
        (KEY, e.KEY_MACRO2, 0),
    ]


def test_panic_combo_turns_remapping_off(fake_device, session):
    hw = fake_device(KEY_CAPS, "RazerCtrl Test Keyboard")
    panicked = threading.Event()
    s = session({"KEY_A": "key:KEY_MACRO1"}, on_panic=panicked.set)
    for code in (e.KEY_LEFTCTRL, e.KEY_LEFTALT, e.KEY_BACKSPACE):
        send(hw, (KEY, code, 1))
    assert panicked.wait(2)
    s.join(2)
    assert not s.is_alive() and not s.active
    raw = reader(hw)  # released: other programs see the keyboard again
    tap(hw, e.KEY_MACRO10)
    assert (KEY, e.KEY_MACRO10, 1) in events(raw)


def test_unplugging_ends_the_session(fake_device, session):
    hw = fake_device(KEY_CAPS, "RazerCtrl Test Keyboard")
    s = session({"KEY_A": "key:KEY_MACRO1"})
    hw.close()
    s.join(3)
    assert not s.is_alive() and not s.active
    assert s.error == "Device disconnected"


def test_bindings_follow_a_razer_mouse_from_cable_to_dongle(tmp_path, monkeypatch):
    """A mouse bound over its cable keeps its bindings over its dongle, a different USB ID,
    with nothing but the remapper running. The IDs are made up, so no real device matches."""
    monkeypatch.setattr(remapper, "_release_wait", lambda devices: None)
    model, cable, dongle = "razer:test-mouse", "1532:0ffe", "1532:0fff"
    caps = {KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_SIDE], e.EV_REL: [e.REL_X, e.REL_Y]}

    def mouse(usb_id):
        product = input_devices.parse_vid_pid(usb_id)[1]
        ui = evdev.UInput(
            caps,
            name="RazerCtrl Test Mouse",
            vendor=0x1532,
            product=product,
            phys="razerctrl-test/hw",
        )
        time.sleep(0.2)
        return ui

    manager = remapper.RemapManager(
        path=tmp_path / "remaps.json", discover=lambda: [(model, dongle)]
    )
    wired = mouse(cable)
    try:
        manager.learn(model, cable)  # the app listed it
        assert manager.update(model, True, {"BTN_SIDE": "key:KEY_MACRO1"})["active"]
        out = reader(manager.sessions[model].nodes[0][1])
        tap(wired, e.BTN_SIDE)
        assert events(out) == [(KEY, e.KEY_MACRO1, 1), (KEY, e.KEY_MACRO1, 0)]
    finally:
        wired.close()
    assert wait_for(lambda: not manager.sessions[model].is_alive(), 3)

    wireless = mouse(dongle)
    try:
        manager.refresh()
        state = manager.state(model)
        assert state["active"] and state["error"] is None, state
        assert manager.ids[model] == {cable, dongle}
        out = reader(manager.sessions[model].nodes[0][1])
        tap(wireless, e.BTN_SIDE)
        assert events(out) == [(KEY, e.KEY_MACRO1, 1), (KEY, e.KEY_MACRO1, 0)]
    finally:
        manager.shutdown()
        wireless.close()


def test_a_device_action_reaches_the_action_handler(fake_device, tmp_path):
    """A key bound to DPI Up asks the action handler (a stand-in here) to do it, on its own
    thread, and sends nothing itself."""
    hw = fake_device(KEY_CAPS, "RazerCtrl Test Keyboard")
    called, calls = threading.Event(), []

    def actions(key, name):
        calls.append((key, name, threading.current_thread().name))
        called.set()

    manager = remapper.RemapManager(path=tmp_path / "remaps.json", actions=actions)
    try:
        state = manager.update("1234:5678", True, {"KEY_A": "DPI Up"})
        assert state["active"] and state["not_applied"] == {}, state
        out = reader(manager.sessions["1234:5678"].nodes[0][1])
        tap(hw, e.KEY_A)
        assert called.wait(2)
        assert calls == [("1234:5678", "DPI Up", "remap-actions")]
        assert events(out, 0.2) == []
    finally:
        manager.shutdown()


# ---- what a control really sends -------------------------------------------------------------

MACRO_KEYS = {KEY: [e.KEY_MACRO1, e.KEY_MACRO2, e.KEY_MACRO3, e.KEY_MACRO4]}


def later(seconds, fn, *args):
    """Run fn(*args) in a moment, while detect is listening."""
    timer = threading.Timer(seconds, fn, args)
    timer.start()
    return timer


def test_detect_hears_a_control_without_grabbing_it(fake_device):
    """A control that sends another code than usual, as a mapping stored on the device makes
    it: detect hears it, and so do other programs (the device isn't grabbed)."""
    hw = fake_device(MACRO_KEYS, "RazerCtrl Test Keyboard")
    raw = reader(hw)
    later(0.3, tap, hw, e.KEY_MACRO2)
    started = time.monotonic()
    found = remapper.detect_press([hw.device.path], 3)
    assert found == {"code": "KEY_MACRO2", "presses": ["KEY_MACRO2"]}
    assert time.monotonic() - started < 1.5  # done once the control was let go
    assert events(raw) == [(KEY, e.KEY_MACRO2, 1), (KEY, e.KEY_MACRO2, 0)]


def test_detect_hears_a_macro_stored_on_the_device(fake_device):
    hw = fake_device(MACRO_KEYS, "RazerCtrl Test Keyboard")

    def play():
        for code in (e.KEY_MACRO3, e.KEY_MACRO1, e.KEY_MACRO3):
            tap(hw, code)
            time.sleep(0.05)

    later(0.2, play)
    assert remapper.detect_press([hw.device.path], 3) == {
        "code": "KEY_MACRO3",
        "presses": ["KEY_MACRO3", "KEY_MACRO1", "KEY_MACRO3"],
    }


def test_detect_gives_up_when_nothing_is_pressed(fake_device):
    hw = fake_device(MACRO_KEYS, "RazerCtrl Test Keyboard")
    assert remapper.detect_press([hw.device.path], 0.3) == {"code": None, "presses": []}


def test_detect_hears_a_remapped_device_through_its_remap(fake_device, session):
    """A remapped device's nodes are grabbed, so detect hears them through the remap: what the
    control sends before it is remapped. The remap carries on meanwhile."""
    caps = {KEY: [e.KEY_MACRO1, e.KEY_MACRO2], e.EV_REL: [e.REL_HWHEEL]}
    hw = fake_device(caps, "RazerCtrl Test Mouse")
    s = session({"KEY_MACRO1": "key:KEY_MACRO3", "REL_HWHEEL-": "key:KEY_MACRO4"})
    out = reader(s.nodes[0][1])
    later(0.2, tap, hw, e.KEY_MACRO1)
    assert remapper.detect_press([hw.device.path], 3, s)["code"] == "KEY_MACRO1"
    later(0.2, send, hw, (e.EV_REL, e.REL_HWHEEL, -1))
    assert remapper.detect_press([hw.device.path], 3, s)["code"] == "REL_HWHEEL-"
    assert not s.taps
    assert events(out) == [
        (KEY, e.KEY_MACRO3, 1),
        (KEY, e.KEY_MACRO3, 0),
        (KEY, e.KEY_MACRO4, 1),
        (KEY, e.KEY_MACRO4, 0),
    ]


def test_a_binding_on_what_a_control_really_sends_fires(fake_device, tmp_path):
    """The whole flow: a control (here "g2") that sends KEY_MACRO2 is detected, saved as sending
    it, and the binding keyed by that code fires."""
    hw = fake_device(MACRO_KEYS, "RazerCtrl Test Keyboard")
    manager = remapper.RemapManager(path=tmp_path / "remaps.json")
    try:
        later(0.2, tap, hw, e.KEY_MACRO2)
        code = manager.detect("1234:5678", 3)["code"]
        assert code == "KEY_MACRO2"
        state = manager.update("1234:5678", True, {code: "key:KEY_MACRO4"}, {"g2": code})
        assert state["active"] and state["sends"] == {"g2": "KEY_MACRO2"}, state
        out = reader(manager.sessions["1234:5678"].nodes[0][1])
        tap(hw, e.KEY_MACRO2)
        assert events(out) == [(KEY, e.KEY_MACRO4, 1), (KEY, e.KEY_MACRO4, 0)]
        # Detecting again while it is remapped still hears the control itself.
        later(0.2, tap, hw, e.KEY_MACRO2)
        assert manager.detect("1234:5678", 3)["code"] == "KEY_MACRO2"
    finally:
        manager.shutdown()


# ---- controllers -----------------------------------------------------------------------------


def test_controller_buttons_and_triggers(fake_device, session):
    hw = fake_device(PAD_CAPS, "RazerCtrl Test Pad")
    s = session(
        {"BTN_A": "key:KEY_MACRO1", "BTN_B": "Gamepad Button X", "ABS_Z+": "key:KEY_MACRO2"}
    )
    pad, keys = reader(s.nodes[0][1]), reader(s.kbm)
    for code in (e.BTN_A, e.BTN_B, e.BTN_Y):
        tap(hw, code)
    send(hw, (e.EV_ABS, e.ABS_Z, 255))
    send(hw, (e.EV_ABS, e.ABS_Z, 0))

    # Keys go to a separate keyboard, so the virtual pad stays a plain gamepad.
    assert events(keys) == [
        (KEY, e.KEY_MACRO1, 1),
        (KEY, e.KEY_MACRO1, 0),
        (KEY, e.KEY_MACRO2, 1),
        (KEY, e.KEY_MACRO2, 0),
    ]
    sent = events(pad)
    assert (KEY, e.BTN_X, 1) in sent and (KEY, e.BTN_X, 0) in sent
    assert (KEY, e.BTN_Y, 1) in sent  # unbound
    assert not [ev for ev in sent if ev[:2] in ((KEY, e.BTN_A), (KEY, e.BTN_B))]
    assert not [ev for ev in sent if ev[:2] == (e.EV_ABS, e.ABS_Z)]  # a bound trigger stays put


def test_controller_panic_combo(fake_device, session):
    hw = fake_device(PAD_CAPS, "RazerCtrl Test Pad")
    panicked = threading.Event()
    session({"BTN_A": "key:KEY_MACRO1"}, on_panic=panicked.set)
    for code in (e.BTN_SELECT, e.BTN_START, e.BTN_MODE):
        send(hw, (KEY, code, 1))
    assert panicked.wait(2)


# ---- rumble ----------------------------------------------------------------------------------


@pytest.fixture
def rumble_pad(fake_device):
    """A fake controller with rumble, and the log of what reaches its 'hardware'.

    Effects with a strong magnitude of 0x1111 are refused, as if the device were full.
    """
    hw = fake_device({**PAD_CAPS, e.EV_FF: RUMBLE}, "RazerCtrl Test Pad", max_effects=16)
    log, stop = [], threading.Event()

    def driver():
        while not stop.is_set():
            if not select.select([hw.fd], [], [], 0.05)[0]:
                continue
            try:
                incoming = list(hw.read())
            except (BlockingIOError, OSError):
                continue
            for ev in incoming:
                if ev.type == e.EV_UINPUT and ev.code == e.UI_FF_UPLOAD:
                    request = ff.UInputUpload()
                    request.request_id = ev.value
                    remapper._ff_ioctl(hw.fd, 200, request)
                    strong = request.effect.u.ff_rumble_effect.strong_magnitude
                    request.retval = -errno.ENOSPC if strong == 0x1111 else 0
                    log.append(("upload", request.effect.id, strong))
                    remapper._ff_ioctl(hw.fd, 201, request)
                elif ev.type == e.EV_UINPUT and ev.code == e.UI_FF_ERASE:
                    request = ff.UInputErase()
                    request.request_id = ev.value
                    remapper._ff_ioctl(hw.fd, 202, request)
                    request.retval = 0
                    log.append(("erase", request.effect_id))
                    remapper._ff_ioctl(hw.fd, 203, request)
                elif ev.type == e.EV_FF:
                    log.append(("play", ev.code, ev.value))

    thread = threading.Thread(target=driver, daemon=True)
    thread.start()
    yield log
    stop.set()
    thread.join(1)


def rumble(strong, effect_id=-1):
    return ff.Effect(
        e.FF_RUMBLE,
        effect_id,
        0,
        ff.Trigger(0, 0),
        ff.Replay(1000, 0),
        ff.EffectType(ff_rumble_effect=ff.Rumble(strong_magnitude=strong, weak_magnitude=0x4000)),
    )


def wait_for(condition, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def uploaded(log, strong):
    """The real device's id for the effect uploaded with this magnitude."""
    assert wait_for(lambda: any(x[0] == "upload" and x[2] == strong for x in log)), log
    return next(x[1] for x in log if x[0] == "upload" and x[2] == strong)


def test_rumble_reaches_the_real_controller(rumble_pad, session):
    log = rumble_pad
    s = session({"BTN_A": "key:KEY_MACRO1"})
    virtual = reader(s.nodes[0][1])
    assert sorted(virtual.capabilities()[e.EV_FF]) == sorted(RUMBLE)
    assert virtual.ff_effects_count == 16

    # The game's side, as another process would do it.
    effect_id = remapper._upload_effect(virtual.fd, rumble(0xC000))
    real_id = uploaded(log, 0xC000)
    virtual.write(e.EV_FF, effect_id, 1)
    assert wait_for(lambda: ("play", real_id, 1) in log)
    virtual.write(e.EV_FF, effect_id, 0)
    assert wait_for(lambda: ("play", real_id, 0) in log)

    # Changing an effect changes the same one on the device.
    assert remapper._upload_effect(virtual.fd, rumble(0x2000, effect_id)) == effect_id
    assert wait_for(lambda: ("upload", real_id, 0x2000) in log)

    virtual.write(e.EV_FF, e.FF_GAIN, 0x8000)
    assert wait_for(lambda: ("play", e.FF_GAIN, 0x8000) in log)

    with pytest.raises(OSError) as refused:  # the device's refusal reaches the game
        remapper._upload_effect(virtual.fd, rumble(0x1111))
    assert refused.value.errno == errno.ENOSPC

    remapper._erase_effect(virtual.fd, effect_id)
    assert wait_for(lambda: ("erase", real_id) in log)


def test_rumble_is_cleaned_up(rumble_pad, session):
    log = rumble_pad
    s = session({"BTN_A": "key:KEY_MACRO1"})

    game = reader(s.nodes[0][1])
    remapper._upload_effect(game.fd, rumble(0x3000))
    first = uploaded(log, 0x3000)
    game.close()  # the kernel erases a closing program's effects
    assert wait_for(lambda: ("erase", first) in log)

    game = reader(s.nodes[0][1])
    effect_id = remapper._upload_effect(game.fd, rumble(0x5000))
    second = uploaded(log, 0x5000)
    game.write(e.EV_FF, effect_id, 1)
    assert wait_for(lambda: ("play", second, 1) in log)
    s.stop()  # stopping the remap stops and erases what's left
    assert wait_for(lambda: ("play", second, 0) in log and ("erase", second) in log)


def test_no_rumble_without_rumble(fake_device, session):
    fake_device(KEY_CAPS, "RazerCtrl Test Keyboard")
    s = session({"KEY_A": "key:KEY_MACRO1"})
    assert e.EV_FF not in reader(s.nodes[0][1]).capabilities()
