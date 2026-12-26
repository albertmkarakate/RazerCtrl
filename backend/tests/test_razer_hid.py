"""The Ctrl app's own Razer driver, against a made-up mouse and keypad. No real device is asked."""

import fcntl
from itertools import product as combinations

import pytest

from backend.src.engine.drivers import razer_hid
from backend.src.engine.drivers import razer_protocol as razer
from backend.src.engine.drivers.razer_hid import MODELS, RULE_COMMAND, RazerHid

MOUSE, KEYPAD = 0x00AA, 0x022B
SERIALS = {MOUSE: "PM0000H00000001", KEYPAD: "PM0000F00000002"}

# The report descriptors of a Basilisk V3 Pro's three interfaces: the mouse with the control
# report, then two keyboards.
CONTROL = bytes.fromhex(
    "05010902a1010901a100050919012905150025017501950581027501950b8103050c0a38021581257f75089501"
    "8106050109381581257f7508950181060930093116008026ff7f751095028106c00600ff090215002501750895"
    "5ab101c0"
)
PLAIN_KEYBOARD = bytes.fromhex(
    "05010906a101050719e029e715002501750195088102810119002aff00150026ff007508950681000508190129"
    "031500250175019503910295059101c0"
)
NUMBERED = bytes.fromhex(
    "05010906a1018501050719e029e71500250175019508810219002aff00150026ff007508950e8100c0050c0901"
    "a101850219002a3c021500263c029501751081007508950d8101c0"
)


def stages(profile, current, table, first=1):
    rows = [
        [i, x >> 8, x & 0xFF, y >> 8, y & 0xFF, 0, 0] for i, (x, y) in enumerate(table, start=first)
    ]
    return bytes([profile, current, len(rows)] + [b for row in rows for b in row])


class FakeRazer:
    """Answers like a device: {(command, first arguments): the reply's arguments}."""

    def __init__(self, product):
        self.product = product
        self.asked = []
        self.closed = 0
        self.before = []  # replies given before the right one
        self.writes = False  # whether it was opened for changes
        self.changes = []  # the changes it was sent
        self.stubborn = set()  # the changes it says yes to and doesn't make
        self.answers = {
            (razer.SERIAL, b""): SERIALS[product].encode().ljust(22, b"\0"),
            (razer.FIRMWARE, b""): bytes([1, 1]),
        }

    def send(self, report):
        assert razer.allowed(report, self.writes), bytes(report).hex(" ")
        self.report = report
        command, data = tuple(report[6:8]), bytes(report[8 : 8 + report[5]])
        self.asked.append((command, data))
        if command in razer.WRITES:
            self.changes.append((command, data))
            if command not in self.stubborn:
                self.keep(command, data)

    def keep(self, command, data):
        """Make a change as a device does: in the profile named, and if that's the one in use,
        in what it does now."""
        read = (command[0], command[1] | 0x80)
        in_use = self.answers[(razer.ONBOARD_PROFILE, b"")]
        if command == razer.SET_FRAME_ROW:
            return
        if command in (razer.SET_LOW_BATTERY, razer.SET_IDLE_TIME):
            self.answers[(read, b"")] = data
        elif data == bytes([0, 0, 8, 0, 0, 0]):  # per-key colours, on every light
            for known, start in list(self.answers):
                if known == razer.EFFECT and start[:1] == b"\0":
                    self.answers[(known, start)] = start + b"\x08"
        else:
            light = data[1:2] if command[0] == 0x0F else b""
            self.answers[(read, data[:1] + light)] = data
            if data[:1] == in_use:
                self.answers[(read, b"\0" + light)] = b"\0" + data[1:]
            if command == razer.SET_DPI_STAGES and data[:1] == in_use:
                row = data[3 + 7 * (data[1] - 1) :][1:7]
                self.answers[(razer.DPI, b"\0")] = b"\0" + row

    def reply(self, status=razer.DONE, data=b"", report=None):
        report = report or self.report
        reply = bytearray(razer.SIZE)
        reply[0] = status
        reply[1] = report[1]
        reply[5] = len(data)
        reply[6:8] = report[6:8]
        reply[8 : 8 + len(data)] = data
        reply[88] = razer.checksum(reply)
        return bytes(reply)

    def receive(self):
        if self.before:
            return self.before.pop(0)(self)
        command, arguments = self.asked[-1]
        if command in razer.WRITES:
            return self.reply(data=arguments)
        for (known, start), data in self.answers.items():
            if known == command and arguments.startswith(start):
                return self.reply(data=data)
        return self.reply(status=razer.NO_COMMAND)

    def close(self):
        self.closed += 1


def mouse():
    device = FakeRazer(MOUSE)
    device.answers.update(
        {
            (razer.ONBOARD_PROFILE, b""): bytes([3]),
            (razer.DPI, b"\0"): bytes([0, 0x39, 0x08, 0x39, 0x08, 0, 0]),
            (razer.DPI, b"\3"): bytes([3, 0x39, 0x08, 0x39, 0x08, 0, 0]),
            (razer.DPI_STAGES, b"\3"): stages(3, 2, [(400, 400), (14600, 14600), (800, 900)]),
            (razer.POLL_RATE, b"\3"): bytes([3, 1]),
            (razer.SMART_REEL, b"\3"): bytes([3, 1]),
            (razer.BATTERY, b""): bytes([0, 204]),
            (razer.CHARGING, b""): bytes([0, 1]),
            (razer.LOW_BATTERY, b""): bytes([39]),
            (razer.IDLE_TIME, b""): bytes([0x01, 0x2C]),
            (razer.LIGHTS, b""): bytes([1, 25, 3, 1, 1, 4, 25, 3, 1, 1, 10, 25, 3, 1, 11]),
            (razer.EFFECT, b"\0\x0a"): bytes([0, 10, 1, 0, 0, 1, 255, 0, 0]),
            (razer.EFFECT, b"\0\4"): bytes([0, 4, 3, 0, 0, 0]),
            (razer.EFFECT, b"\0\1"): bytes([0, 1, 4, 2, 40, 0]),
        }
    )
    for zone in (1, 4, 10):
        listed = bytes([zone, 1, 3, 4, 8]).ljust(80, b"\0")
        device.answers[(razer.EFFECT_LIST, bytes([zone]))] = listed
        # A mouse names the live lighting even when it's asked for the profile's.
        live = device.answers[(razer.EFFECT, bytes([0, zone]))]
        device.answers[(razer.EFFECT, bytes([3, zone]))] = live
        for store in (0, 3):
            device.answers[(razer.BRIGHTNESS, bytes([store, zone]))] = bytes([store, zone, 255])
    return device


def keypad():
    device = FakeRazer(KEYPAD)
    device.answers.update(
        {
            (razer.ONBOARD_PROFILE, b""): bytes([1]),
            (razer.LIGHTS, b""): bytes([5, 25, 3, 4, 6]),
            (razer.EFFECT_LIST, b"\5"): bytes([5, 1, 2, 3, 4, 5, 7, 8]).ljust(80, b"\0"),
            (razer.EFFECT, b"\0\5"): bytes([0, 5, 8]),  # as a real one answers
            (razer.EFFECT, b"\1\5"): bytes([1, 5, 1, 0, 0, 1, 255, 0, 0]),
            (razer.BRIGHTNESS, b"\0\5"): bytes([0, 5, 128]),
            (razer.BRIGHTNESS, b"\1\5"): bytes([1, 5, 128]),
            (razer.LED_STATE, bytes([1, 0x0C])): bytes([1, 0x0C, 0]),
            (razer.LED_STATE, bytes([1, 0x0D])): bytes([1, 0x0D, 0]),
            (razer.LED_STATE, bytes([1, 0x0E])): bytes([1, 0x0E, 1]),
        }
    )
    return device


class Desk:
    """The devices plugged in."""

    def __init__(self, *devices):
        self.devices = {f"/dev/hidraw{i}": device for i, device in enumerate(devices)}
        self.plugged = 0
        self.root_only = False

    def find(self, products):
        return [
            (d.product, f"0003:1532:{d.product:04X}.{self.plugged:04X}", node)
            for node, d in self.devices.items()
            if d.product in products
        ]

    def open(self, node, writes=False):
        if self.root_only:
            raise PermissionError(13, "Permission denied")
        self.devices[node].writes = writes
        return self.devices[node]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(razer, "POLL_SECONDS", 0)
    monkeypatch.setattr(razer_hid, "SETTLE_SECONDS", (0, 0, 0, 0))


def driver(*devices, writes=False):
    desk = Desk(*devices)
    return RazerHid(find=desk.find, connect=desk.open, writes=writes), desk


# ---- what it may send -----------------------------------------------------------------------


def test_without_leave_every_command_it_may_send_only_reads():
    assert razer.READS
    assert all(command >= 0x80 for _, command in razer.READS)
    may_send = {
        (kind, command)
        for kind in range(256)
        for command in range(256)
        if razer.allowed(razer.request(0x1F, (kind, command), 0))
    }
    assert may_send == razer.READS
    assert not razer.allowed(razer.request(0x1F, razer.DPI, 7)[:-1])


def test_the_last_step_refuses_a_change(tmp_path, monkeypatch):
    node = tmp_path / "hidraw0"
    node.write_bytes(b"")
    sent = []
    monkeypatch.setattr(fcntl, "ioctl", lambda fd, nr, data, *_: sent.append((nr, bytes(data))))
    io = razer.Hidraw(node)
    set_dpi = razer.request(0x1F, (0x04, 0x05), 7, [0, 3, 32, 3, 32])
    with pytest.raises(ValueError, match="isn't allowed"):
        io.send(set_dpi)
    assert sent == []
    io.send(razer.request(0x1F, razer.DPI, 7, [0]))
    [(number, data)] = sent
    assert number == razer.HIDIOCSFEATURE == 0xC05B4806
    assert len(data) == 91 and data[0] == 0
    io.receive()
    assert sent[-1][0] == razer.HIDIOCGFEATURE == 0xC05B4807
    io.close()

    io = razer.Hidraw(node, writes=True)
    io.send(set_dpi)
    assert sent[-1] == (razer.HIDIOCSFEATURE, b"\0" + set_dpi)
    before = len(sent)
    for command in ((0x00, 0x04), (0x05, 0x02), (0x06, 0x03), (0x02, 0x0C), (0x00, 0x33)):
        with pytest.raises(ValueError, match="isn't allowed"):
            io.send(razer.request(0x1F, command, 2, [0, 0]))
    assert len(sent) == before
    io.close()


STAGE = [1, 3, 32, 3, 32, 0, 0]  # 800 DPI, as stage 1


def test_only_the_listed_changes_get_through():
    may_change = {
        (kind, command)
        for kind, command in combinations(range(256), range(128))
        for length in range(0, 12)
        if razer.allowed(razer.request(0x1F, (kind, command), length), writes=True)
    }
    # Zeros make sense only as a row of one black light. Everything else needs proper values.
    assert may_change == {razer.SET_FRAME_ROW}
    assert not any(command >= 0x80 for _, command in razer.WRITES)


@pytest.mark.parametrize(
    "command, good, bad",
    [
        (razer.SET_POLL_RATE, [[1, 1], [5, 8]], [[0, 1], [6, 1], [1, 0], [1, 3], [1], [1, 1, 0]]),
        (razer.SET_SMART_REEL, [[1, 0], [1, 1]], [[0, 1], [1, 2], [1]]),
        (
            razer.SET_DPI,
            [[0, 0, 100, 0x75, 0x30, 0, 0], [3, 3, 32, 3, 32, 0, 0]],
            [[0, 0, 99, 3, 32, 0, 0], [0, 3, 32, 0x75, 0x31, 0, 0], [6, 3, 32, 3, 32, 0, 0]]
            + [[0, 3, 32, 3, 32, 1, 0], [0, 3, 32, 3, 32]],
        ),
        (
            razer.SET_DPI_STAGES,
            [[1, 1, 1, *STAGE], [1, 2, 2, *STAGE, 2, 6, 64, 6, 64, 0, 0]],
            [[0, 1, 1, *STAGE], [1, 2, 1, *STAGE], [1, 1, 2, *STAGE], [1, 1, 0]]
            + [[1, 1, 1, 2, *STAGE[1:]], [1, 1, 1, 1, 0, 5, 3, 32, 0, 0]],
        ),
        (razer.SET_LOW_BATTERY, [[13], [64]], [[11], [65], [255], [], [39, 0]]),
        (razer.SET_IDLE_TIME, [[0, 60], [3, 132]], [[0, 59], [3, 133], [60]]),
        (razer.SET_BRIGHTNESS, [[1, 5, 0], [3, 10, 255]], [[0, 5, 9], [1, 0, 9], [1, 5]]),
        (
            razer.SET_FRAME_ROW,
            [[0, 0, 3, 0, 1, 1, 2, 3, 4, 5, 6]],
            [[0, 0, 16, 0, 0, 1, 2, 3], [1, 0, 0, 0, 0, 1, 2, 3], [0, 0, 0, 0, 1, 1, 2, 3]],
        ),
        (
            razer.SET_EFFECT,
            [[1, 5, 1, 0, 0, 1, 9, 9, 9], [1, 4, 0, 0, 0, 0], [1, 1, 4, 2, 40, 0]]
            + [[1, 5, 5, 0, 3, 1, 9, 9, 9], [1, 5, 7, 0, 1, 0], [0, 0, 8, 0, 0, 0]],
            [[0, 5, 1, 0, 0, 1, 9, 9, 9], [1, 0, 3, 0, 0, 0], [1, 5, 1, 0, 0, 1, 9, 9]]
            + [
                [1, 5, 9, 0, 0, 0],
                [1, 5, 8, 0, 0, 0],
                [1, 5, 4, 3, 40, 0],
                [1, 5, 5, 0, 4, 1, 9, 9, 9],
            ]
            + [[1, 5, 2, 2, 0, 2, 9, 9, 9, 9, 9, 9], [1, 99, 3, 0, 0, 0]],
        ),
    ],
)
def test_a_change_needs_values_that_make_sense(command, good, bad):
    for data in good:
        report = razer.request(0x1F, command, len(data), bytes(data))
        assert razer.allowed(report, writes=True), data
        assert not razer.allowed(report)
        for place in (0, 2, 8 + len(data), 89):  # nothing hidden outside the arguments
            odd = bytearray(report)
            odd[place] = 1
            odd[88] = razer.checksum(odd)
            assert not razer.allowed(bytes(odd), writes=True)
    for data in bad:
        report = razer.request(0x1F, command, len(data), bytes(data))
        assert not razer.allowed(report, writes=True), data


def test_its_settings_are_refused_unless_it_may_change_them():
    app, _ = driver(mouse())
    for change in (
        lambda: app.set_brightness(SERIALS[MOUSE], 50),
        lambda: app.set_lighting(SERIALS[MOUSE], "matrix", "static", "#ff0000", 2, "right"),
        lambda: app.set_performance(SERIALS[MOUSE], 800, 800, None),
        lambda: app.set_power(SERIALS[MOUSE], idle_time=300),
    ):
        with pytest.raises(ValueError):
            change()


# ---- finding the right interface ------------------------------------------------------------


def test_only_the_control_interface_is_used(tmp_path):
    assert razer.is_control_interface(CONTROL)
    assert not razer.is_control_interface(PLAIN_KEYBOARD)
    assert not razer.is_control_interface(NUMBERED)
    assert not razer.is_control_interface(b"")
    # The same report under a report ID isn't the one requests go through.
    assert not razer.is_control_interface(b"\x85\x01" + CONTROL)

    def plug(number, name, descriptor):
        hid = tmp_path / "devices" / name
        hid.mkdir(parents=True)
        (hid / "report_descriptor").write_bytes(descriptor)
        entry = tmp_path / "hidraw" / f"hidraw{number}"
        entry.mkdir(parents=True)
        (entry / "device").symlink_to(hid)

    plug(10, "0003:1532:00AA.0004", CONTROL)
    plug(4, "0003:1532:00AA.0005", PLAIN_KEYBOARD)
    plug(5, "0003:1532:00AA.0006", NUMBERED)
    plug(2, "0003:1532:022B.0003", CONTROL)
    plug(6, "0003:1532:0529.0007", CONTROL)  # a Razer sound card, which it doesn't know
    plug(7, "0003:046D:00AA.0008", CONTROL)  # another maker's
    plug(8, "strange", CONTROL)
    found = razer.control_nodes(MODELS, tmp_path / "hidraw")
    assert [(product, hid, str(node)) for product, hid, node in found] == [
        (KEYPAD, "0003:1532:022B.0003", "/dev/hidraw2"),
        (MOUSE, "0003:1532:00AA.0004", "/dev/hidraw10"),
    ]
    assert razer.control_nodes(MODELS, tmp_path / "nothing") == []


# ---- replies --------------------------------------------------------------------------------


def ask(device, command=razer.DPI, length=7, arguments=(0,)):
    return razer.Link(device, sleep=lambda _: None).read(command, length, bytes(arguments))


def test_it_waits_for_the_reply_to_its_own_question():
    device = mouse()
    other = razer.request(0x1F, razer.BATTERY, 2)
    other_id = razer.request(0xFF, razer.DPI, 7)
    device.before = [
        lambda d: bytes(razer.SIZE),  # nothing yet
        lambda d: d.reply(status=razer.BUSY),
        lambda d: d.reply(data=b"\0\xff", report=other),  # OpenRazer's own question
        lambda d: d.reply(data=bytes(7), report=other_id),
    ]
    assert ask(device) == bytes([0, 0x39, 0x08, 0x39, 0x08, 0, 0])
    assert len(device.asked) == 1


def test_a_damaged_or_wrong_reply_is_asked_for_again():
    device = mouse()

    def damaged(d):
        reply = bytearray(d.reply(data=bytes([0, 1, 2, 3, 4, 0, 0])))
        reply[10] ^= 0xFF
        return bytes(reply)

    device.before = [damaged, lambda d: d.reply(data=bytes([1, 9, 9, 9, 9, 0, 0]))]
    assert ask(device)[1:3] == b"\x39\x08"
    assert len(device.asked) == 3


def test_errors_say_what_happened():
    device = mouse()
    for status, words in ((razer.NO_ANSWER, "asleep"), (razer.FAILED, "refused")):
        device.before = [lambda d, status=status: d.reply(status=status)]
        with pytest.raises(razer.RazerError, match=words):
            ask(device)
    with pytest.raises(razer.NotSupported):
        ask(device, razer.LED_STATE, 3, [1, 0x0C])
    device.asked.clear()
    device.before = [lambda d: d.reply(status=razer.BUSY)] * razer.ASKS * razer.POLLS
    with pytest.raises(razer.RazerError, match="No answer"):
        ask(device)
    assert len(device.asked) == razer.ASKS


# ---- what it reads --------------------------------------------------------------------------


def test_a_mouse_is_read_on_the_profile_it_uses():
    device = mouse()
    app, _ = driver(device)
    [listed] = app.get_devices()
    assert (listed["id"], listed["name"]) == (SERIALS[MOUSE], "Razer Basilisk V3 Pro (Wired)")
    assert (listed["type"], listed["vid_pid"], listed["firmware"]) == ("mouse", "1532:00aa", "v1.1")
    capabilities = listed["capabilities"]
    assert capabilities["zones"] == ["matrix", "logo", "scroll"]
    assert capabilities["zone_effects"]["logo"] == ["static", "spectrum", "wave", "none"]
    assert capabilities["matrix"] == [1, 13] and capabilities["max_dpi"] == 30000
    assert app.get_device_state(SERIALS[MOUSE]) == {
        "serial": SERIALS[MOUSE],
        "name": "Razer Basilisk V3 Pro (Wired)",
        "type": "mouse",
        "firmware": "v1.1",
        "battery": 80,
        "charging": True,
        "idle_time": 300,
        "low_battery_threshold": 15,
        "onboard_profile": 3,
        "dpi": [14600, 14600],
        "dpi_stages": {"active": 2, "stages": [[400, 400], [14600, 14600], [800, 900]]},
        "poll_rate": 1000,
        "smart_reel": True,
        "brightness": 100,
    }
    assert device.closed == 2  # nothing is left open
    assert device.changes == []


def test_dpi_stages_numbered_from_zero():
    device = mouse()
    table = stages(3, 0, [(400, 400), (800, 800)], first=0)
    device.answers[(razer.DPI_STAGES, b"\3")] = table
    app, _ = driver(device)
    assert app.get_device_state(SERIALS[MOUSE])["dpi_stages"]["active"] == 1


def test_a_keypad_has_only_what_it_has():
    app, _ = driver(keypad())
    state = app.get_device_state(SERIALS[KEYPAD])
    assert state["profile_leds"] == {"red": False, "green": False, "blue": True}
    assert state["brightness"] == 50
    assert state["battery"] is None and "dpi" not in state and "poll_rate" not in state
    [listed] = app.get_devices()
    assert listed["capabilities"]["effects"] == [
        "static",
        "spectrum",
        "wave",
        "breath",
        "breath_random",
        "reactive",
        "starlight",
        "starlight_random",
        "none",
    ]


def test_a_setting_that_cannot_be_read_leaves_the_others():
    device = mouse()
    del device.answers[(razer.BATTERY, b"")]
    device.answers[(razer.POLL_RATE, b"\3")] = bytes([3, 77])
    device.answers[(razer.DPI_STAGES, b"\3")] = bytes([3, 1, 5, 1])
    app, _ = driver(device)
    state = app.get_device_state(SERIALS[MOUSE])
    assert state["battery"] is None and state["poll_rate"] is None and "dpi_stages" not in state
    assert state["dpi"] == [14600, 14600]


def test_lighting_is_what_the_device_shows():
    app, _ = driver(mouse(), keypad())
    lighting = app.get_lighting(SERIALS[MOUSE])
    assert (lighting["matrix"]["effect"], lighting["matrix"]["colour_hex"]) == ("static", "#ff0000")
    assert lighting["logo"]["effect"] == "spectrum"
    assert (lighting["scroll"]["effect"], lighting["scroll"]["direction"]) == ("wave", "left")
    assert app.get_lighting(SERIALS[KEYPAD]) == {"matrix": {"effect": "custom"}}


@pytest.mark.parametrize(
    "answer, look",
    [
        ([0, 5, 0, 0, 0, 0], ("none", "#ffffff", 2)),
        ([0, 5, 2, 1, 0, 1, 1, 2, 3], ("breath", "#010203", 2)),
        ([0, 5, 2, 0, 0, 0], ("breath_random", "#ffffff", 2)),
        ([0, 5, 5, 0, 3, 1, 1, 2, 3], ("reactive", "#010203", 3)),
        ([0, 5, 7, 0, 1, 0], ("starlight_random", "#ffffff", 1)),
        # An old colour left behind by the effect before.
        ([0, 5, 3, 0, 0, 2, 9, 9, 9, 8, 8, 8], ("spectrum", "#ffffff", 2)),
        # Some firmware names the stored profile instead of the live one.
        ([3, 5, 1, 0, 0, 1, 1, 2, 3], ("static", "#010203", 2)),
    ],
)
def test_each_effect(answer, look):
    device = keypad()
    device.answers[(razer.EFFECT, b"\0\5")] = bytes(answer)
    app, _ = driver(device)
    shown = app.get_lighting(SERIALS[KEYPAD])["matrix"]
    assert (shown["effect"], shown["colour_hex"], shown["speed"]) == look


@pytest.mark.parametrize("answer", [[0, 5, 2, 2, 0, 2, 1, 2, 3, 4, 5, 6], [0, 5, 9, 0, 0, 0]])
def test_effects_the_app_cannot_set(answer):
    device = keypad()
    device.answers[(razer.EFFECT, b"\0\5")] = bytes(answer)
    app, _ = driver(device)
    assert "unsupported" in app.get_lighting(SERIALS[KEYPAD])["matrix"]


def test_a_light_the_device_does_not_list_is_left_out():
    device = mouse()
    device.answers[(razer.LIGHTS, b"")] = bytes([1, 25, 3, 1, 1, 10, 25, 3, 1, 11, 0])
    app, _ = driver(device)
    [listed] = app.get_devices()
    assert listed["capabilities"]["zones"] == ["matrix", "scroll"]
    assert set(app.get_lighting(SERIALS[MOUSE])) == {"matrix", "scroll"}


# ---- plugging in and access -----------------------------------------------------------------


def test_what_does_not_change_is_read_once_per_plug():
    device = mouse()
    app, desk = driver(device)
    app.get_devices()
    first = len(device.asked)
    app.get_devices()
    assert len(device.asked) == first
    desk.plugged += 1
    app.get_devices()
    assert len(device.asked) == 2 * first
    assert app.handles(SERIALS[MOUSE])
    desk.devices.clear()
    assert app.get_devices() == []
    assert not app.handles(SERIALS[MOUSE])
    assert app.get_device_state(SERIALS[MOUSE]) is None
    assert app.get_lighting(SERIALS[MOUSE]) is None


def test_a_mouse_that_is_asleep_is_not_listed():
    asleep = mouse()
    asleep.receive = lambda: asleep.reply(status=razer.NO_ANSWER)
    app, _ = driver(asleep, keypad())
    assert [d["id"] for d in app.get_devices()] == [SERIALS[KEYPAD]]


def test_how_it_is_doing():
    app, desk = driver(mouse())
    assert app.status()[0] == "ok"
    desk.root_only = True
    assert app.status()[0] == "problem"
    assert app.get_devices() == []
    desk.devices.clear()
    assert app.status()[0] == "idle"


def test_the_access_rule_covers_the_devices_it_knows():
    assert 'ATTRS{idProduct}=="00aa|00ab|022b"' in RULE_COMMAND
    assert "$" not in RULE_COMMAND  # the same in every shell


def test_a_device_that_stumbles_while_it_is_plugged_in_is_looked_at_again():
    device = mouse()
    app, _ = driver(device)
    lights = device.answers.pop((razer.LIGHTS, b""))
    device.answers[(razer.LIGHTS, b"")] = None
    reply = device.reply
    device.reply = lambda status=razer.DONE, data=b"", report=None: (
        reply(status=razer.FAILED) if data is None else reply(status, data, report)
    )
    assert app.get_devices() == []
    device.answers[(razer.LIGHTS, b"")] = lights
    [listed] = app.get_devices()
    assert listed["capabilities"]["zones"] == ["matrix", "logo", "scroll"]


# ---- what it sets ---------------------------------------------------------------------------


def changing(*devices):
    return driver(*devices, writes=True)[0]


def test_an_effect_goes_to_the_profile_in_use():
    device = mouse()
    app = changing(device)
    assert app.set_lighting(SERIALS[MOUSE], "logo", "static", "#010203", 2, "right")
    assert device.changes == [(razer.SET_EFFECT, bytes([3, 4, 1, 0, 0, 1, 1, 2, 3]))]
    lighting = app.get_lighting(SERIALS[MOUSE])
    assert (lighting["logo"]["effect"], lighting["logo"]["colour_hex"]) == ("static", "#010203")
    assert lighting["matrix"]["colour_hex"] == "#ff0000"


def test_the_main_zone_is_every_light():
    device = mouse()
    app = changing(device)
    app.set_lighting(SERIALS[MOUSE], "matrix", "spectrum", "#ffffff", 2, "right")
    # The logo showed it already, so it isn't sent again.
    assert [data[1] for _, data in device.changes] == [0x0A, 0x01]
    assert {look["effect"] for look in app.get_lighting(SERIALS[MOUSE]).values()} == {"spectrum"}
    device.changes.clear()
    app.set_lighting(SERIALS[MOUSE], "all", "rainbow", None, 2, "right")
    assert device.changes == []


@pytest.mark.parametrize(
    "effect, speed, direction, sent",
    [
        ("static", 2, "right", [1, 0, 0, 1, 1, 2, 3]),
        ("spectrum", 2, "right", [3, 0, 0, 0]),
        ("wave", 2, "right", [4, 1, 40, 0]),
        ("wave", 2, "left", [4, 2, 40, 0]),
        ("breath", 2, "right", [2, 1, 0, 1, 1, 2, 3]),
        ("breath_random", 2, "right", [2, 0, 0, 0]),
        ("reactive", 9, "right", [5, 0, 3, 1, 1, 2, 3]),
        ("starlight", 1, "right", [7, 1, 1, 1, 1, 2, 3]),
        ("starlight_random", 3, "right", [7, 0, 3, 0]),
        ("Off", 2, "right", [0, 0, 0, 0]),
    ],
)
def test_each_effect_it_sets(effect, speed, direction, sent):
    device = keypad()
    app = changing(device)
    assert app.set_lighting(SERIALS[KEYPAD], "matrix", effect, "#010203", speed, direction)
    assert device.changes == [(razer.SET_EFFECT, bytes([1, 5, *sent]))]
    shown = app.get_lighting(SERIALS[KEYPAD])["matrix"]
    assert shown["effect"] == {"Off": "none"}.get(effect, effect)
    assert shown["direction"] == direction


def test_brightness_reaches_every_light():
    device = mouse()
    app = changing(device)
    assert app.set_brightness(SERIALS[MOUSE], 40)
    assert device.changes == [(razer.SET_BRIGHTNESS, bytes([3, z, 102])) for z in (10, 4, 1)]
    assert app.get_device_state(SERIALS[MOUSE])["brightness"] == 40
    app.set_brightness(SERIALS[MOUSE], 400)
    assert device.changes[-1] == (razer.SET_BRIGHTNESS, bytes([3, 1, 255]))


def test_every_percent_of_brightness_and_low_battery_reads_back_the_same():
    device = mouse()
    app = changing(device)
    for percent in range(0, 101):
        app.set_brightness(SERIALS[MOUSE], percent)
        assert app.get_device_state(SERIALS[MOUSE])["brightness"] == percent
    for percent in range(5, 26):
        app.set_power(SERIALS[MOUSE], low_battery_threshold=percent)
        assert app.get_device_state(SERIALS[MOUSE])["low_battery_threshold"] == percent


def test_per_key_colours():
    device = keypad()
    device.answers[(razer.EFFECT, b"\0\5")] = bytes([0, 5, 3, 0, 0, 0])
    app = changing(device)
    frame = [["#000000"] * 6 for _ in range(4)]
    frame[2][5] = "#0A0B0C"
    assert app.set_frame(SERIALS[KEYPAD], frame)
    *rows, show = device.changes
    assert [data[:5] for _, data in rows] == [bytes([0, 0, row, 0, 5]) for row in range(4)]
    assert rows[2][1][-3:] == b"\x0a\x0b\x0c" and len(rows[2][1]) == 23
    assert show == (razer.SET_EFFECT, bytes([0, 0, 8, 0, 0, 0]))
    assert app.get_lighting(SERIALS[KEYPAD]) == {"matrix": {"effect": "custom"}}
    # An effect takes their place, even the one its profile still has.
    device.changes.clear()
    app.set_lighting(SERIALS[KEYPAD], "matrix", "static", "#ff0000", 2, "right")
    assert len(device.changes) == 1
    assert app.get_lighting(SERIALS[KEYPAD])["matrix"]["effect"] == "static"


def test_dpi_and_stages():
    device = mouse()
    app = changing(device)
    assert app.set_performance(SERIALS[MOUSE], 800, None, None)
    assert device.changes == [(razer.SET_DPI, bytes([0, 3, 32, 3, 32, 0, 0]))]
    assert app.get_device_state(SERIALS[MOUSE])["dpi"] == [800, 800]

    device.changes.clear()
    app.set_performance(SERIALS[MOUSE], None, None, None, dpi_stage=3)
    table = stages(3, 3, [(400, 400), (14600, 14600), (800, 900)])
    assert device.changes == [
        (razer.SET_DPI_STAGES, table),
        (razer.SET_DPI, bytes([3, 3, 32, 3, 132, 0, 0])),
    ]
    state = app.get_device_state(SERIALS[MOUSE])
    assert (state["dpi"], state["dpi_stages"]["active"]) == ([800, 900], 3)

    # Fewer stages than the one in use: the last one is used.
    app.set_performance(SERIALS[MOUSE], None, None, None, dpi_stages=[[500, 500], [1000, 1000]])
    state = app.get_device_state(SERIALS[MOUSE])
    assert state["dpi_stages"] == {"active": 2, "stages": [[500, 500], [1000, 1000]]}
    assert state["dpi"] == [1000, 1000]


def test_polling_power_and_the_wheel():
    device = mouse()
    app = changing(device)
    app.set_performance(SERIALS[MOUSE], None, None, 500)
    app.set_power(SERIALS[MOUSE], idle_time=600, low_battery_threshold=20)
    app.set_smart_reel(SERIALS[MOUSE], False)
    assert device.changes == [
        (razer.SET_POLL_RATE, bytes([3, 2])),
        (razer.SET_IDLE_TIME, bytes([2, 88])),
        (razer.SET_LOW_BATTERY, bytes([51])),
        (razer.SET_SMART_REEL, bytes([3, 0])),
    ]
    state = app.get_device_state(SERIALS[MOUSE])
    assert (state["poll_rate"], state["idle_time"]) == (500, 600)
    assert (state["low_battery_threshold"], state["smart_reel"]) == (20, False)
    # Nothing to do: nothing is sent.
    device.changes.clear()
    app.set_performance(SERIALS[MOUSE], None, None, 500)
    app.set_smart_reel(SERIALS[MOUSE], False)
    assert device.changes == []


@pytest.mark.parametrize(
    "serial, change, words",
    [
        (MOUSE, lambda a, i: a.set_lighting(i, "matrix", "reactive", "#fff000", 2, ""), "support"),
        (MOUSE, lambda a, i: a.set_lighting(i, "left", "static", "#fff000", 2, ""), "zone"),
        (MOUSE, lambda a, i: a.set_lighting(i, "logo", "static", "red", 2, ""), "colour"),
        (KEYPAD, lambda a, i: a.set_frame(i, [["#000000"]]), "4 rows"),
        (KEYPAD, lambda a, i: a.set_performance(i, 800, 800, None), "DPI"),
        (KEYPAD, lambda a, i: a.set_performance(i, None, None, 500), "polling"),
        (KEYPAD, lambda a, i: a.set_power(i, idle_time=300), "battery"),
        (KEYPAD, lambda a, i: a.set_smart_reel(i, True), "Smart Reel"),
        # Everything is checked first, so the part that's right isn't sent either.
        (MOUSE, lambda a, i: a.set_performance(i, 800, 800, 250), "one of"),
        (MOUSE, lambda a, i: a.set_performance(i, 800, 800, None, dpi_stage=4), "between"),
        (MOUSE, lambda a, i: a.set_performance(i, 800, 800, None, dpi_stages=[[50, 50]]), "stage"),
        (MOUSE, lambda a, i: a.set_power(i, idle_time=300, low_battery_threshold=90), "level"),
        (MOUSE, lambda a, i: a.set_power(i), "Nothing"),
    ],
)
def test_wrong_values_are_refused_before_anything_is_sent(serial, change, words):
    devices = {MOUSE: mouse(), KEYPAD: keypad()}
    app = changing(*devices.values())
    with pytest.raises(ValueError, match=words):
        change(app, SERIALS[serial])
    assert all(device.changes == [] for device in devices.values())


def test_a_change_is_sent_once_and_read_back():
    device = mouse()
    app = changing(device)
    app.get_devices()
    # The answer gets lost: the setting itself says whether it was done.
    lost = [lambda d: d.reply(status=razer.BUSY)] * razer.POLLS
    send = device.send

    def send_and_lose(report):
        send(report)
        if tuple(report[6:8]) in razer.WRITES:
            device.before = list(lost)

    device.send = send_and_lose
    assert app.set_smart_reel(SERIALS[MOUSE], False)
    assert len(device.changes) == 1
    # One the device says yes to and doesn't make.
    device.stubborn = {razer.SET_POLL_RATE}
    with pytest.raises(RuntimeError, match="didn't take the polling rate: it still has 1000"):
        app.set_performance(SERIALS[MOUSE], None, None, 500)
    assert len(device.changes) == 2


def test_a_change_to_a_device_that_is_away_or_asleep():
    device = mouse()
    app, desk = driver(device, writes=True)
    app.get_devices()
    device.receive = lambda: device.reply(status=razer.NO_ANSWER)
    with pytest.raises(RuntimeError, match="asleep"):
        app.set_smart_reel(SERIALS[MOUSE], False)
    desk.devices.clear()
    with pytest.raises(LookupError):
        app.set_brightness(SERIALS[MOUSE], 50)
    assert device.changes == []
