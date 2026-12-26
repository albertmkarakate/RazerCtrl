"""Puts a remapped controller's copy ahead of the real one, so games listen to the copy.

While a controller is remapped the real one is grabbed, so it's silent to every other program, and
games are to use its virtual copy. Steam and games number controllers in the order they appear
though, and many use only the first: the real one, which was there before its copy. So the real
one steps aside for a moment (its driver lets go of it), the copy appears, and the real one comes
back after it. When the remap ends and the copy is gone, it steps aside once more, or it would go
on being counted as the second one.

Nothing stays hidden: if this process dies, the real controller works as normal (killed while the
controller is aside, it needs plugging in again).

It works for wired controllers and dongles that use the kernel's xpad driver (Xbox pads and the
many that copy them), and needs write access to the controller's USB node, which a udev rule
gives (system_check.controller_order_check). Without it the copy still works, second in line.
"""

import fcntl
import os
import struct
import time
from pathlib import Path

SYS = Path("/sys")
DEV = Path("/dev")
DRIVER = "xpad"
# <linux/usbdevice_fs.h>: USBDEVFS_IOCTL passes a request on to one interface of the device.
USBDEVFS_IOCTL = (3 << 30) | (struct.calcsize("iiP") << 16) | (ord("U") << 8) | 18
USBDEVFS_DISCONNECT = (ord("U") << 8) | 22
USBDEVFS_CONNECT = (ord("U") << 8) | 23
RETURN_SECONDS = 5.0  # how long the real controller may take to come back
POLL_SECONDS = 0.05


def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


class UsbPad:
    """The USB interface a controller's input comes from."""

    def __init__(self, interface):
        self.interface = Path(interface)  # its folder in /sys, "1-7:1.0"
        device = self.interface.parent
        self.number = int(_read(self.interface / "bInterfaceNumber"), 16)
        self.ids = (_read(device / "idVendor").lower(), _read(device / "idProduct").lower())
        # The kernel's name for it, as the app shows it; its own can be a lookalike's.
        names = [_read(path) for path in sorted(self.interface.glob("input/input*/name"))]
        self.name = next(filter(None, names), "") or _read(device / "product") or "controller"
        bus, address = int(_read(device / "busnum")), int(_read(device / "devnum"))
        self.node = DEV / "bus" / "usb" / f"{bus:03d}" / f"{address:03d}"

    @property
    def driver(self):
        try:
            return os.path.basename(os.readlink(self.interface / "driver"))
        except OSError:
            return None

    def movable(self):
        """Whether this process may have it step aside."""
        return self.driver == DRIVER and os.access(self.node, os.R_OK | os.W_OK)

    def _request(self, code):
        fd = os.open(self.node, os.O_RDWR | os.O_CLOEXEC)
        try:
            fcntl.ioctl(fd, USBDEVFS_IOCTL, struct.pack("iiP", self.number, code, 0))
        finally:
            os.close(fd)

    def leave(self):
        """Take the controller's driver off it, so no program sees it. OSError: it stays."""
        self._request(USBDEVFS_DISCONNECT)

    def come_back(self):
        self._request(USBDEVFS_CONNECT)

    def event_path(self):
        """Its event node, or None while it has none."""
        for found in sorted(self.interface.glob("input/input*/event*")):
            return str(DEV / "input" / found.name)
        return None

    def wait_back(self, open_node, seconds=None):
        """open_node(path) of its event node once it's back and may be opened: udev sets the
        node's permissions a moment after it appears. LookupError if it doesn't come back."""
        deadline = time.monotonic() + (RETURN_SECONDS if seconds is None else seconds)
        while True:
            path = self.event_path()
            if path is not None:
                try:
                    return open_node(path)
                except OSError:
                    pass
            if time.monotonic() >= deadline:
                raise LookupError("The controller didn't come back: unplug it and plug it in")
            time.sleep(POLL_SECONDS)


def usb_pad(event_path):
    """The USB interface behind an event node, or None (Bluetooth, a virtual device)."""
    folder = Path(os.path.realpath(SYS / "class" / "input" / Path(event_path).name / "device"))
    for parent in (folder, *folder.parents):
        if (parent / "bInterfaceNumber").exists():
            try:
                return UsbPad(parent)
            except ValueError:
                return None
    return None


def connected():
    """The connected controllers that could step aside, whether or not this process may ask."""
    pads = []
    for interface in sorted((SYS / "bus" / "usb" / "drivers" / DRIVER).glob("*:*")):
        try:
            pads.append(UsbPad(os.path.realpath(interface)))
        except (OSError, ValueError):
            continue
    return pads
