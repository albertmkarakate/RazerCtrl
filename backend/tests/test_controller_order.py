"""Putting a remapped controller's copy ahead of the real one, with a made-up USB controller: no
device is opened, and no driver is touched."""

import struct
import threading

import pytest

pytest.importorskip("evdev")

from backend.src import controller_order as order, input_devices, remapper  # noqa: E402

PAD = "3537:1004"


@pytest.fixture
def usb(tmp_path, monkeypatch):
    """A controller on USB in a made-up /sys and /dev, and the log of what the kernel is asked."""
    sys_, dev = tmp_path / "sys", tmp_path / "dev"
    interface = sys_ / "devices/pci0000:00/usb1/1-7/1-7:1.0"
    event = interface / "input/input46/event261"
    event.mkdir(parents=True)
    (event.parent / "name").write_text("GameSir T4 Kaleid\n")
    (interface / "bInterfaceNumber").write_text("00\n")
    for name, value in {
        "idVendor": "3537",
        "idProduct": "1004",
        "busnum": "1",
        "devnum": "7",
    }.items():
        (interface.parent / name).write_text(value + "\n")
    driver = sys_ / "bus/usb/drivers/xpad"
    driver.mkdir(parents=True)
    (interface / "driver").symlink_to(driver)
    (driver / "1-7:1.0").symlink_to(interface)
    (sys_ / "class/input/event261").mkdir(parents=True)
    (sys_ / "class/input/event261/device").symlink_to(event.parent)
    node = dev / "bus/usb/001/007"
    node.parent.mkdir(parents=True)
    node.write_text("")
    monkeypatch.setattr(order, "SYS", sys_)
    monkeypatch.setattr(order, "DEV", dev)

    asked = []

    def ioctl(fd, code, data):
        assert code == 0xC0105512  # USBDEVFS_IOCTL, as <linux/usbdevice_fs.h> makes it
        number, request, pointer = struct.unpack("iiP", data)
        assert (number, pointer) == (0, 0)
        asked.append({0x5516: "leave", 0x5517: "come back"}[request])
        if asked[-1] == "leave":
            next(event.parent.glob("event*")).rmdir()
        else:  # it gets the next number
            event.with_name(f"event{261 + asked.count('come back')}").mkdir()

    monkeypatch.setattr(order.fcntl, "ioctl", ioctl)
    ioctl.asked, ioctl.interface, ioctl.node, ioctl.dev = asked, interface, node, dev
    return ioctl


def test_a_controller_is_found_by_its_event_node(usb):
    pad = order.usb_pad("/dev/input/event261")
    assert (pad.ids, pad.name, pad.driver) == (("3537", "1004"), "GameSir T4 Kaleid", "xpad")
    assert pad.node == usb.node and pad.movable()
    assert [p.interface.name for p in order.connected()] == ["1-7:1.0"]
    # A virtual device, or one that isn't there, has no USB interface.
    virtual = order.SYS / "devices/virtual/input/input50"
    virtual.mkdir(parents=True)
    (order.SYS / "class/input/event263").mkdir()
    (order.SYS / "class/input/event263/device").symlink_to(virtual)
    assert order.usb_pad("/dev/input/event263") is None
    assert order.usb_pad("/dev/input/event999") is None


def test_only_a_reachable_xpad_controller_can_step_aside(usb):
    usb.node.chmod(0o444)
    assert not order.usb_pad("/dev/input/event261").movable()
    usb.node.chmod(0o660)
    (usb.interface / "driver").unlink()
    other = order.SYS / "bus/usb/drivers/usbhid"
    other.mkdir()
    (usb.interface / "driver").symlink_to(other)
    assert not order.usb_pad("/dev/input/event261").movable()
    assert usb.asked == []


def test_it_steps_aside_and_comes_back_under_another_node(usb):
    pad = order.usb_pad("/dev/input/event261")
    pad.leave()
    assert pad.event_path() is None
    pad.come_back()
    tries = []

    def open_node(path):
        tries.append(path)
        if len(tries) < 3:  # udev hasn't set its permissions yet
            raise PermissionError(13, "Permission denied")
        return "opened"

    assert pad.wait_back(open_node) == "opened"
    assert tries == [str(usb.dev / "input/event262")] * 3
    with pytest.raises(LookupError, match="plug it in"):
        pad.wait_back(lambda path: open(path), seconds=0.1)


# ---- a remap -------------------------------------------------------------------------------------


class FakeCopy:
    fd = 0

    def __init__(self, log, spec):
        self.log = log
        log.append(f"copy of {spec['name']}")

    def close(self):
        self.log.append("copy closed")


@pytest.fixture
def remap(usb, monkeypatch):
    """open_(): start remapping the made-up controller, up to where it's grabbed."""
    from evdev import AbsInfo, ecodes as e

    log = usb.asked

    class Dev:
        ff_effects_count = 0
        name = "GameSir T4 Kaleid"
        info = type("Info", (), dict(vendor=0x3537, product=0x1004, version=1, bustype=3))()

        def __init__(self, path):
            self.path, self.fd = str(path), 1

        def capabilities(self, absinfo=True):
            stick = AbsInfo(0, -32768, 32767, 16, 128, 0)
            return {e.EV_KEY: [e.BTN_A, e.BTN_B], e.EV_ABS: [(e.ABS_X, stick)] if absinfo else [0]}

        def grab(self):
            log.append(f"grab {self.path[-8:]}")

        def ungrab(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(input_devices, "node_paths", lambda key, ids=(): ["/dev/input/event261"])
    monkeypatch.setattr(remapper.evdev, "InputDevice", Dev)
    monkeypatch.setattr(remapper.evdev, "UInput", lambda **spec: FakeCopy(log, spec))
    monkeypatch.setattr(remapper.os, "set_blocking", lambda fd, on: None)
    monkeypatch.setattr(remapper, "_release_wait", lambda devices: None)
    monkeypatch.setattr(remapper, "GONE_SECONDS", 0)
    monkeypatch.setattr(remapper, "COPY_SECONDS", 0)
    session = remapper.Session(PAD, {"BTN_A": "Gamepad Button X"}, {}, lambda: None)
    return session


def test_the_copy_comes_before_the_real_controller(usb, remap):
    remap._open()
    assert usb.asked == ["leave", "copy of GameSir T4 Kaleid", "come back", "grab event262"]
    assert remap.in_front is True
    (dev, copy), *more = remap.nodes
    assert dev.path.endswith("event262") and isinstance(copy, FakeCopy) and not more


def test_without_permission_the_copy_comes_second_as_before(usb, remap):
    usb.node.chmod(0o444)
    remap._open()
    assert usb.asked == ["copy of GameSir T4 Kaleid", "grab event261"]
    assert remap.in_front is False


def test_a_controller_that_wont_step_aside_is_remapped_where_it_is(usb, remap, monkeypatch):
    def refuse(fd, code, data):
        raise OSError(16, "Device or resource busy")

    monkeypatch.setattr(order.fcntl, "ioctl", refuse)
    remap._open()
    assert usb.asked == ["copy of GameSir T4 Kaleid", "grab event261"]
    assert remap.in_front is False


def test_the_controller_comes_back_even_if_the_copy_fails(usb, remap, monkeypatch):
    def broken(**spec):
        raise OSError(19, "No such device")

    monkeypatch.setattr(remapper.evdev, "UInput", broken)
    with pytest.raises(OSError):
        remap._open()
    assert usb.asked == ["leave", "come back"]


def test_no_copy_is_left_when_the_controller_doesnt_come_back(usb, remap, monkeypatch):
    monkeypatch.setattr(order, "RETURN_SECONDS", 0.1)
    monkeypatch.setattr(order.UsbPad, "event_path", lambda self: None)
    remap.run()
    assert remap.error == "The controller didn't come back: unplug it and plug it in"
    assert usb.asked == ["leave", "copy of GameSir T4 Kaleid", "come back", "copy closed"]


def test_the_controller_is_first_again_once_its_copy_is_gone(usb, remap, monkeypatch):
    def pressed_panic(*args):
        raise remapper._Panic()

    monkeypatch.setattr(remapper.select, "select", pressed_panic)
    remap.run()
    assert usb.asked == [
        "leave",
        "copy of GameSir T4 Kaleid",
        "come back",
        "grab event262",
        "copy closed",
        "leave",
        "come back",
    ]


def test_an_unplugged_controller_isnt_reconnected(usb, remap, monkeypatch):
    def unplugged(*args):
        usb.node.unlink()
        raise OSError(19, "No such device")

    monkeypatch.setattr(remapper.select, "select", unplugged)
    remap.run()
    assert remap.error == "Device disconnected" and usb.asked[-1] == "copy closed"


def test_a_controller_that_stayed_where_it_is_isnt_reconnected(usb, remap, monkeypatch):
    usb.node.chmod(0o444)
    remap.stop_event.set()
    remap.run()
    assert usb.asked == ["copy of GameSir T4 Kaleid", "grab event261", "copy closed"]


def test_switching_off_doesnt_wait_for_the_copy_to_be_noticed(usb, remap, monkeypatch):
    monkeypatch.setattr(remapper, "COPY_SECONDS", 30)
    monkeypatch.setattr(remapper.select, "select", lambda *a: ([], [], []))
    remap.start()
    threading.Event().wait(0.1)
    remap.stop()
    assert not remap.is_alive()
    assert usb.asked[-3:] == ["copy closed", "leave", "come back"]
