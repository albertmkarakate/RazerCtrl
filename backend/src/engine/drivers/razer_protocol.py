"""How Razer devices are asked things over raw HID, with no other program in between.

What is known of the protocol (the commands below and how replies are matched) comes from the
UnSynapsed project's own notes and tables (MIT, Copyright (c) 2026 UnSynapsed contributors,
https://github.com/remesis/UnSynapsed). The code here is the Ctrl app's.

A request is a 90-byte feature report sent to the device's control interface; the reply is the
same report read back a few milliseconds later:

    0       status, in a reply: 1 busy, 2 done, 3 failed, 4 no answer (a wireless device that's
            off or asleep), 5 no such command
    1       transaction ID, which the reply repeats: which part of the device is asked
    5       how many bytes of arguments follow
    6, 7    command class and command; a command with its top bit set only reads
    8-87    arguments, or in a reply what was asked for
    88      checksum: bytes 2-87 XORed together

Hidraw.send, the last step before the device, refuses everything but the commands listed here:
READS, which change nothing, and, only when it was opened for changes, WRITES, whose arguments are
checked byte by byte. So nothing else can reach a device by mistake, such as a firmware update.
"""

import fcntl
import os
import time
from pathlib import Path

VENDOR = 0x1532
SIZE = 90
MAX_ARGUMENTS = 80

BUSY, DONE, FAILED, NO_ANSWER, NO_COMMAND = 1, 2, 3, 4, 5

FIRMWARE = (0x00, 0x81)
SERIAL = (0x00, 0x82)
POLL_RATE = (0x00, 0x8E)  # of an onboard profile
SMART_REEL = (0x02, 0x97)
LED_STATE = (0x03, 0x80)  # a single-colour light, such as a keypad's profile lights
DPI = (0x04, 0x85)
DPI_STAGES = (0x04, 0x86)
ONBOARD_PROFILE = (0x05, 0x84)
BATTERY = (0x07, 0x80)
LOW_BATTERY = (0x07, 0x81)
IDLE_TIME = (0x07, 0x83)
CHARGING = (0x07, 0x84)
LIGHTS = (0x0F, 0x80)  # which lights it has
EFFECT_LIST = (0x0F, 0x81)
EFFECT = (0x0F, 0x82)
BRIGHTNESS = (0x0F, 0x84)

READS = frozenset(
    {
        FIRMWARE,
        SERIAL,
        POLL_RATE,
        SMART_REEL,
        LED_STATE,
        DPI,
        DPI_STAGES,
        ONBOARD_PROFILE,
        BATTERY,
        LOW_BATTERY,
        IDLE_TIME,
        CHARGING,
        LIGHTS,
        EFFECT_LIST,
        EFFECT,
        BRIGHTNESS,
    }
)

SET_POLL_RATE = (0x00, 0x0E)
SET_SMART_REEL = (0x02, 0x17)
SET_DPI = (0x04, 0x05)
SET_DPI_STAGES = (0x04, 0x06)
SET_LOW_BATTERY = (0x07, 0x01)
SET_IDLE_TIME = (0x07, 0x03)
SET_EFFECT = (0x0F, 0x02)
SET_FRAME_ROW = (0x0F, 0x03)  # one row of per-key colours, shown once CUSTOM_FRAME is set
SET_BRIGHTNESS = (0x0F, 0x04)

LIVE = 0  # what the device does now, rather than what one of its profiles keeps
PROFILES = range(1, 6)
ALL_LIGHTS = 0x00
LIGHT_NUMBERS = (0x01, 0x04, 0x05, 0x0A)  # wheel, logo, keys, underglow
CUSTOM_FRAME = 0x08

MIN_DPI, MAX_DPI = 100, 30000


def _dpi_ok(data):
    """X and Y in two bytes each, then two zeros."""
    x, y = data[0] << 8 | data[1], data[2] << 8 | data[3]
    return MIN_DPI <= x <= MAX_DPI and MIN_DPI <= y <= MAX_DPI and not any(data[4:6])


def _dpi_stages_ok(a):
    if len(a) < 10 or a[0] not in PROFILES or not 1 <= a[1] <= a[2] <= 5 or len(a) != 3 + 7 * a[2]:
        return False
    rows = [a[3 + 7 * i : 10 + 7 * i] for i in range(a[2])]
    return all(row[0] == i and _dpi_ok(row[1:]) for i, row in enumerate(rows, 1))


def _effect_ok(a):
    if len(a) < 6 or len(a) != 6 + 3 * a[5]:
        return False
    store, light, effect, option, speed, colours = a[:6]
    if effect == CUSTOM_FRAME:
        return bytes(a) == bytes([LIVE, ALL_LIGHTS, CUSTOM_FRAME, 0, 0, 0])
    if store not in PROFILES or light not in LIGHT_NUMBERS:
        return False
    return {
        0x00: (option, speed, colours) == (0, 0, 0),
        0x01: (option, speed, colours) == (0, 0, 1),
        0x02: speed == 0 and option == colours <= 1,
        0x03: (option, speed, colours) == (0, 0, 0),
        0x04: option in (1, 2) and 15 <= speed <= 75 and colours == 0,
        0x05: option == 0 and 1 <= speed <= 3 and colours == 1,
        0x07: 1 <= speed <= 3 and option == colours <= 1,
    }.get(effect, False)


def _frame_row_ok(a):
    return (
        8 <= len(a) <= 80
        and a[0] == a[1] == a[3] == 0
        and a[2] < 16
        and len(a) == 5 + 3 * (a[4] + 1)
    )


# The commands that change something -> whether their arguments are ones the app may send.
WRITES = {
    SET_POLL_RATE: lambda a: len(a) == 2 and a[0] in PROFILES and a[1] in (1, 2, 8),
    SET_SMART_REEL: lambda a: len(a) == 2 and a[0] in PROFILES and a[1] in (0, 1),
    SET_DPI: lambda a: len(a) == 7 and (a[0] == LIVE or a[0] in PROFILES) and _dpi_ok(a[1:]),
    SET_DPI_STAGES: _dpi_stages_ok,
    SET_LOW_BATTERY: lambda a: len(a) == 1 and 12 <= a[0] <= 64,  # 5% to 25%, in 255ths
    SET_IDLE_TIME: lambda a: len(a) == 2 and 60 <= (a[0] << 8 | a[1]) <= 900,
    SET_EFFECT: _effect_ok,
    SET_FRAME_ROW: _frame_row_ok,
    SET_BRIGHTNESS: lambda a: len(a) == 3 and a[0] in PROFILES and a[1] in LIGHT_NUMBERS,
}

# _IOC(READ | WRITE, 'H', nr, len): feature reports through the control endpoint, with a 00
# report-ID byte in front.
HIDIOCSFEATURE = (3 << 30) | ((SIZE + 1) << 16) | (ord("H") << 8) | 0x06
HIDIOCGFEATURE = (3 << 30) | ((SIZE + 1) << 16) | (ord("H") << 8) | 0x07

ASKS = 4  # how often to ask before giving up: reading twice changes nothing
POLLS = 20  # how often to look for the reply to one request
POLL_SECONDS = 0.006


class RazerError(OSError):
    """The device didn't answer, or not with what was asked."""


class NotSupported(RazerError):
    """The device has no such command."""


def checksum(report):
    value = 0
    for byte in report[2:88]:
        value ^= byte
    return value


def request(transaction, command, length, arguments=b""):
    """The 90 bytes that ask for something."""
    if not len(arguments) <= length <= MAX_ARGUMENTS:
        raise ValueError(f"A request can't have {length} bytes of arguments")
    report = bytearray(SIZE)
    report[1] = transaction
    report[5] = length
    report[6:8] = command
    report[8 : 8 + len(arguments)] = arguments
    report[88] = checksum(report)
    return bytes(report)


def allowed(report, writes=False):
    """Whether a report is one this driver may send: a command from READS, which all only read,
    or with `writes` one from WRITES with arguments that pass its check."""
    if len(report) != SIZE:
        return False
    command, length = (report[6], report[7]), report[5]
    if command[1] >= 0x80:
        return command in READS
    check = WRITES.get(command) if writes else None
    if check is None or length > MAX_ARGUMENTS or report[88] != checksum(report):
        return False
    if report[0] or any(report[2:5]) or any(report[8 + length : 88]) or report[89]:
        return False
    return bool(check(bytes(report[8 : 8 + length])))


def is_control_interface(descriptor):
    """Whether a HID report descriptor has the 90-byte feature report that requests go through.
    A device has two or three interfaces, and only one of them has it."""
    size = count = report_id = at = 0
    while at < len(descriptor):
        head = descriptor[at]
        length = (0, 1, 2, 4)[head & 0x03]
        value = int.from_bytes(descriptor[at + 1 : at + 1 + length], "little")
        kind = head & 0xFC
        if kind == 0x74:
            size = value
        elif kind == 0x94:
            count = value
        elif kind == 0x84:
            report_id = value
        elif kind == 0xB0 and not report_id and size * count == SIZE * 8:
            return True
        at += 1 + length
    return False


def control_nodes(products, root=Path("/sys/class/hidraw")):
    """(product ID, HID device name, /dev/hidraw* node) of each connected device in `products`.
    The HID device name ("0003:1532:00AA.0004") changes when it's plugged in again."""
    found = []
    try:
        entries = sorted(root.iterdir(), key=lambda e: (len(e.name), e.name))
    except OSError:
        return found
    for entry in entries:
        hid = (entry / "device").resolve()
        parts = hid.name.split(":")
        try:
            vendor, product = int(parts[1], 16), int(parts[2].split(".")[0], 16)
            if vendor != VENDOR or product not in products:
                continue
            if is_control_interface((hid / "report_descriptor").read_bytes()):
                found.append((product, hid.name, Path("/dev") / entry.name))
        except (IndexError, ValueError, OSError):
            continue
    return found


class Hidraw:
    """A device's open control interface, for reading only unless it's opened with `writes`.
    Raises PermissionError when it's root-only."""

    def __init__(self, path, writes=False):
        self.writes = writes
        self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)

    def send(self, report):
        if not allowed(report, self.writes):
            raise ValueError(f"Refusing to send {bytes(report[:20]).hex(' ')}: it isn't allowed")
        fcntl.ioctl(self.fd, HIDIOCSFEATURE, bytearray(b"\x00" + report), True)

    def receive(self):
        answer = bytearray(SIZE + 1)
        fcntl.ioctl(self.fd, HIDIOCGFEATURE, answer, True)
        return bytes(answer[1:])

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class Link:
    """Asks one device things and checks each reply is the one to its question. OpenRazer may be
    talking to the same device: a reply to somebody else's request is passed over, and the
    question asked again."""

    def __init__(self, io, sleep=time.sleep):
        self.io = io
        self.sleep = sleep

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.io.close()

    def read(self, command, length, arguments=b"", transaction=0x1F):
        """What the device answers to one of READS: the reply's arguments."""
        report = request(transaction, command, length, arguments)
        for _ in range(ASKS):
            self.io.send(report)
            reply = self._reply(report)
            if reply is None:
                continue
            if reply[5] <= MAX_ARGUMENTS and reply[88] == checksum(reply):
                answer = reply[8 : 8 + reply[5]]
                if self._answers(command, arguments, answer):
                    return answer
            # Damaged, or the answer to a different question: ask again.
        raise RazerError(f"No answer to {self._name(report)}")

    def write(self, command, arguments, transaction=0x1F):
        """Send one of WRITES, once: sending it again could undo what somebody else changed in
        between. True when the device confirms it, False when no answer came, which doesn't say
        whether it was done: read the setting back either way."""
        report = request(transaction, command, len(arguments), bytes(arguments))
        self.io.send(report)
        return self._reply(report) is not None

    @staticmethod
    def _name(report):
        return f"{report[6]:02X}/{report[7]:02X}"

    def _reply(self, report):
        """The device's reply to a request, or None if none comes."""
        for _ in range(POLLS):
            self.sleep(POLL_SECONDS)
            reply = self.io.receive()
            if len(reply) != SIZE or reply[1] != report[1] or reply[6:8] != report[6:8]:
                continue  # not there yet, or the reply to another program's request
            if reply[0] in (0, BUSY):
                continue
            if reply[0] == NO_COMMAND:
                raise NotSupported(f"The device has no command {self._name(report)}")
            if reply[0] == NO_ANSWER:
                raise RazerError(f"The device is off or asleep ({self._name(report)})")
            if reply[0] != DONE:
                raise RazerError(f"The device refused {self._name(report)} (status {reply[0]})")
            return reply
        return None

    @staticmethod
    def _answers(command, arguments, answer):
        """Whether a reply is about what was asked: it repeats the arguments. For a light's
        effect, some firmware names another profile, so only the light is compared."""
        if command == EFFECT:
            return answer[1:2] == bytes(arguments[1:2])
        return answer[: len(arguments)] == bytes(arguments)
