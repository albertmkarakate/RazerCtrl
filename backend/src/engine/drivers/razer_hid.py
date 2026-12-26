"""The Ctrl app's own driver for Razer devices: raw HID, without OpenRazer (razer_protocol.py).

It isn't part of the running engine yet: OpenRazer drives Razer devices until this reads the same
from them (scripts/compare_razer.py) and has set each of their settings. Until then it only reads,
unless it's made with writes=True. It gives the same answers in the same form as
openrazer_service.py, under the same IDs (the serial numbers), so profiles and remaps will carry
over.

Unlike OpenRazer, which remembers the lighting it last set, this asks the device what it shows.
A device with onboard profiles is read and set on the profile it's using, which keeps the settings
when it's unplugged. Each change is sent once, only if it's needed, and then read back: a setter
that returns has seen the device do it.
"""

import logging
import threading
import time
from dataclasses import dataclass, field

from ...dpi import MIN_DPI, check_stages
from ...frames import check_frame, to_rgb
from ...power import check_idle_time, check_low_battery
from ..driver import IDLE, OK, PROBLEM, Driver
from . import razer_protocol as razer
from .razer_protocol import CUSTOM_FRAME, LIVE

logger = logging.getLogger(__name__)

# The device's effect IDs -> the app's effects, in the order the app lists them. Ripple isn't
# one of the device's own: OpenRazer draws it.
EFFECTS = (
    (0x01, ("static",)),
    (0x03, ("spectrum",)),
    (0x04, ("wave",)),
    (0x02, ("breath", "breath_random")),
    (0x05, ("reactive",)),
    (0x07, ("starlight", "starlight_random")),
    (0x00, ("none",)),
)
COLOURED = (0x01, 0x02, 0x05, 0x07)  # the others may still give an old colour
WAVE_RIGHT, WAVE_LEFT = 1, 2
WAVE_SPEED = 40  # the middle one of Razer's three

EFFECT_ALIASES = {"breathing": "breath", "off": "none", "rainbow": "spectrum"}
EVERYWHERE = (None, "", "matrix", "all")  # the app's names for all of a device's lights

# How long to wait before each look at whether a change is there. A wireless mouse takes longer.
SETTLE_SECONDS = (0.015, 0.1, 0.3, 0.7)


@dataclass(frozen=True)
class Model:
    name: str
    type: str
    # Its lights, by the number the device knows them by. "matrix" is the main one: a keypad's
    # keys, a mouse's underglow. (Number 0 is all of them at once: a mouse only takes it to set.)
    zones: dict = field(default_factory=lambda: {"matrix": 0x05})
    matrix: tuple = None  # rows and columns of LEDs that take their own colours
    max_dpi: int = None
    poll_rates: tuple = ()
    battery: bool = False  # with a sleep timer and a low-battery level
    # Which part of the device is told the low-battery level.
    low_battery_transaction: int = 0xFF
    smart_reel: bool = False
    # A keypad's single-colour profile lights.
    profile_leds: dict = field(default_factory=dict)


def _basilisk_v3_pro(connection):
    return Model(
        name=f"Razer Basilisk V3 Pro ({connection})",
        type="mouse",
        zones={"matrix": 0x0A, "logo": 0x04, "scroll": 0x01},
        matrix=(1, 13),
        max_dpi=30000,
        poll_rates=(125, 500, 1000),
        battery=True,
        smart_reel=True,
    )


MODELS = {
    0x00AA: _basilisk_v3_pro("Wired"),
    0x00AB: _basilisk_v3_pro("Wireless"),
    0x022B: Model(
        name="Razer Tartarus V2",
        type="keypad",
        matrix=(4, 6),
        profile_leds={"red": 0x0C, "green": 0x0D, "blue": 0x0E},
    ),
}

# Lets the app reach these devices: their raw HID nodes are root-only unless a rule opens them.
RULE_COMMAND = (
    'echo \'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="1532", ATTRS{idProduct}=="'
    + "|".join(f"{product:04x}" for product in MODELS)
    + '", GROUP="input", MODE="0660"\''
    " | sudo tee /etc/udev/rules.d/99-razerctrl-razer.rules"
    " && sudo udevadm control --reload"
    " && sudo udevadm trigger --action=change --subsystem-match=hidraw"
)


def _word(data, at):
    return data[at] << 8 | data[at + 1]


def _exactly(data, length):
    if len(data) < length:
        raise razer.RazerError(f"The device's answer is too short ({len(data)} bytes)")
    return data


def _two_bytes(*numbers):
    return b"".join(number.to_bytes(2, "big") for number in numbers)


def _look(data):
    """A light's effect, from the device's bytes for it, as openrazer_service.get_lighting has
    it, but for per-key colours: the device says they're showing and doesn't give them back."""
    data = _exactly(data, 3).ljust(6, b"\0")  # it ends early when nothing more belongs to it
    number, option, speed = data[2], data[3], data[4]
    colours = data[5] if number in COLOURED else 0
    if number == CUSTOM_FRAME:
        return {"effect": "custom"}
    names = dict(EFFECTS).get(number)
    if names is None or colours > 1:
        return {"unsupported": f"effect {number} with {colours} colours"}
    # Breathing and starlight without a colour of their own pick random ones.
    name = names[1] if len(names) > 1 and not colours else names[0]
    rgb = bytes(data[6:9]) if colours else b""
    return {
        "effect": name,
        "colour_hex": f"#{rgb.hex()}" if len(rgb) == 3 else "#ffffff",
        "speed": max(1, min(speed, 3)) if name.startswith(("reactive", "starlight")) else 2,
        "direction": "left" if name == "wave" and option == WAVE_LEFT else "right",
    }


def _effect_bytes(effect, rgb, speed, direction):
    """What the device is sent for an effect: its number, an option, the speed and the colours."""
    number = next(number for number, names in EFFECTS if effect in names)
    if effect in ("static", "reactive"):
        return bytes([number, 0, speed if effect == "reactive" else 0, 1, *rgb])
    if effect in ("breath", "starlight"):
        return bytes([number, 1, speed if effect == "starlight" else 0, 1, *rgb])
    if effect == "wave":
        left = direction in ("left", "up")
        return bytes([number, WAVE_LEFT if left else WAVE_RIGHT, WAVE_SPEED, 0])
    return bytes([number, 0, speed if effect == "starlight_random" else 0, 0])


class RazerDevice:
    """Reads and sets one connected device's settings over an open link."""

    def __init__(self, link, model, sleep=time.sleep):
        self.link = link
        self.model = model
        self.sleep = sleep

    def serial(self):
        return self.link.read(razer.SERIAL, 22).split(b"\0")[0].decode("ascii").strip()

    def firmware(self):
        major, minor = _exactly(self.link.read(razer.FIRMWARE, 2), 2)[:2]
        return f"v{major}.{minor}"

    def onboard_profile(self):
        """The stored profile the device is using, from 1."""
        number = _exactly(self.link.read(razer.ONBOARD_PROFILE, 1), 1)[0]
        if not 1 <= number <= 5:
            raise razer.RazerError(f"The device says it's on profile {number}")
        return number

    def dpi(self):
        data = _exactly(self.link.read(razer.DPI, 7, [LIVE]), 5)
        return [_word(data, 1), _word(data, 3)]

    def dpi_stages(self, profile):
        """{"active": which one, from 1, "stages": [[x, y], ...]} of an onboard profile."""
        data = _exactly(self.link.read(razer.DPI_STAGES, 38, [profile]), 3)
        current, count = data[1], data[2]
        _exactly(data, 3 + 7 * count)
        rows = [data[3 + 7 * i : 10 + 7 * i] for i in range(count)]
        numbers = [row[0] for row in rows]
        if current not in numbers:
            raise razer.RazerError(f"The device says it's on DPI stage {current} of {numbers}")
        return {
            "active": numbers.index(current) + 1,
            "stages": [[_word(row, 1), _word(row, 3)] for row in rows],
        }

    def poll_rate(self, profile):
        divisor = _exactly(self.link.read(razer.POLL_RATE, 2, [profile]), 2)[1]
        if divisor not in (1, 2, 4, 8):
            raise razer.RazerError(f"Unknown polling rate {divisor}")
        return 1000 // divisor

    def battery(self):
        level = _exactly(self.link.read(razer.BATTERY, 2), 2)[1]
        return round(level * 100 / 255)

    def charging(self):
        return _exactly(self.link.read(razer.CHARGING, 2), 2)[1] in (1, 4, 5)

    def low_battery(self):
        """The battery percent it warns at. The device keeps it in 255ths."""
        return round(_exactly(self.link.read(razer.LOW_BATTERY, 1), 1)[0] * 100 / 255)

    def idle_time(self):
        """Seconds without use before it sleeps."""
        return _word(_exactly(self.link.read(razer.IDLE_TIME, 2), 2), 0)

    def smart_reel(self, profile):
        return _exactly(self.link.read(razer.SMART_REEL, 2, [profile]), 2)[1] == 1

    def profile_led(self, led):
        return _exactly(self.link.read(razer.LED_STATE, 3, [1, led], transaction=0xFF), 3)[2] == 1

    def zones(self):
        """The model's lights that the device says it has."""
        data = self.link.read(razer.LIGHTS, 80)
        listed = set(data[0 : len(data) - len(data) % 5 : 5])  # five bytes about each
        return [zone for zone, number in self.model.zones.items() if number in listed]

    def brightness_level(self, zone, store=LIVE):
        """0 to 255."""
        return _exactly(self.link.read(razer.BRIGHTNESS, 3, [store, self.model.zones[zone]]), 3)[2]

    def brightness(self, zone):
        return round(self.brightness_level(zone) * 100 / 255)

    def effects(self, zone):
        """The effects the device says a zone can play."""
        ids = self.link.read(razer.EFFECT_LIST, 80, [self.model.zones[zone]])[1:]
        # The list is padded with zeros, and zero is also "off", which every zone has.
        return [name for number, names in EFFECTS if number in ids or not number for name in names]

    def lighting(self, zone, store=LIVE):
        """What a zone shows, or what a profile keeps for it (see _look)."""
        return _look(self.link.read(razer.EFFECT, 12, [store, self.model.zones[zone]]))

    # ---- changes -----------------------------------------------------------------------------

    def _set(self, name, wanted, read, command, arguments, transaction=0x1F):
        """Send a change unless it's already there, then read it back until the device has it.
        False when there was nothing to change."""
        if read() == wanted:
            return False
        self.link.write(command, arguments, transaction)
        self._confirm(name, wanted, read)
        return True

    def _confirm(self, name, wanted, read):
        problem = None
        for seconds in SETTLE_SECONDS:
            self.sleep(seconds)
            try:
                now, problem = read(), None
                if now == wanted:
                    return
            except razer.RazerError as e:
                problem = e
        if problem:
            raise razer.RazerError(f"The {name} was sent, but couldn't be read back: {problem}")
        raise razer.RazerError(f"The device didn't take the {name}: it still has {now}")

    def set_brightness(self, zone, percent):
        store, number = self.onboard_profile(), self.model.zones[zone]
        level = round(percent * 255 / 100)
        return self._set(
            f"{zone} brightness",
            (level, level),
            lambda: (self.brightness_level(zone), self.brightness_level(zone, store)),
            razer.SET_BRIGHTNESS,
            [store, number, level],
        )

    def set_effect(self, zone, effect, rgb=(255, 255, 255), speed=2, direction="right"):
        store, number = self.onboard_profile(), self.model.zones[zone]
        data = bytes([store, number]) + _effect_bytes(effect, rgb, speed, direction)
        look = _look(data)
        return self._set(
            f"{zone} effect",
            (look, look),
            lambda: (self.lighting(zone), self.lighting(zone, store)),
            razer.SET_EFFECT,
            data,
        )

    def draw(self, frame, zones):
        """Show a frame of per-key colours, until another effect or until it's unplugged: the
        device doesn't keep it."""
        for number, row in enumerate(frame):
            colours = b"".join(bytes(to_rgb(colour)) for colour in row)
            self.link.write(razer.SET_FRAME_ROW, bytes([0, 0, number, 0, len(row) - 1]) + colours)
        show = [LIVE, razer.ALL_LIGHTS, CUSTOM_FRAME, 0, 0, 0]
        self.link.write(razer.SET_EFFECT, show)
        custom = {"effect": "custom"}
        self._confirm(
            "per-key colours",
            [custom] * len(zones),
            lambda: [self.lighting(zone) for zone in zones],
        )

    def set_dpi(self, x, y, store=LIVE):
        """The DPI now, and with a profile's number in `store` also the one it keeps."""

        def read():
            data = _exactly(self.link.read(razer.DPI, 7, [store]), 5)
            return self.dpi(), [_word(data, 1), _word(data, 3)]

        data = bytes([store]) + _two_bytes(x, y, 0)
        return self._set("DPI", ([x, y], [x, y]), read, razer.SET_DPI, data)

    def set_dpi_stages(self, profile, active, stages):
        rows = [bytes([i]) + _two_bytes(x, y, 0) for i, (x, y) in enumerate(stages, 1)]
        return self._set(
            "DPI stages",
            {"active": active, "stages": [list(stage) for stage in stages]},
            lambda: self.dpi_stages(profile),
            razer.SET_DPI_STAGES,
            bytes([profile, active, len(rows)]) + b"".join(rows),
        )

    def set_poll_rate(self, profile, hz):
        return self._set(
            "polling rate",
            hz,
            lambda: self.poll_rate(profile),
            razer.SET_POLL_RATE,
            [profile, 1000 // hz],
        )

    def set_smart_reel(self, profile, enabled):
        return self._set(
            "Smart Reel setting",
            enabled,
            lambda: self.smart_reel(profile),
            razer.SET_SMART_REEL,
            [profile, int(enabled)],
        )

    def set_idle_time(self, seconds):
        return self._set(
            "sleep timer", seconds, self.idle_time, razer.SET_IDLE_TIME, _two_bytes(seconds)
        )

    def set_low_battery(self, percent):
        level = -(-percent * 255 // 100)  # rounded up, as Razer's own app does
        return self._set(
            "low-battery level",
            level,
            lambda: _exactly(self.link.read(razer.LOW_BATTERY, 1), 1)[0],
            razer.SET_LOW_BATTERY,
            [level],
            transaction=self.model.low_battery_transaction,
        )


class RazerHid(Driver):
    id = "razer-hid"
    name = "Razer devices"

    def __init__(self, find=razer.control_nodes, connect=razer.Hidraw, writes=False):
        self._find = find
        self._connect = connect
        self._writes = writes
        self._lock = threading.Lock()  # one question at a time
        self._known = {}  # HID device name -> its description, which doesn't change

    # ---- its devices -------------------------------------------------------------------------

    def _open(self, product, node, writes=False):
        return razer.Link(self._connect(node, writes)), MODELS[product]

    @staticmethod
    def _safe(read, *arguments):
        """A setting, or None if the device doesn't give it."""
        try:
            return read(*arguments)
        except (razer.RazerError, OSError, ValueError) as e:
            logger.debug("Razer read failed: %s", e)
            return None

    def _nodes(self):
        """(HID device name, product ID, node, description) of each device that answers."""
        nodes = self._find(MODELS)
        names = {hid for _, hid, _ in nodes}
        self._known = {hid: known for hid, known in self._known.items() if hid in names}
        found = []
        for product, hid, node in nodes:
            if hid not in self._known:
                try:
                    link, model = self._open(product, node)
                    with link:
                        self._known[hid] = self._describe(RazerDevice(link, model), product)
                except (OSError, ValueError) as e:
                    logger.debug("Couldn't read %s: %s", node, e)
                    continue
            found.append((hid, product, node, self._known[hid]))
        return found

    @staticmethod
    def _if_it_can(read, *arguments):
        """What it lists, or nothing if it has no such command. Any other error is passed on:
        the device is then looked at again later, rather than kept without its lights."""
        try:
            return read(*arguments)
        except razer.NotSupported:
            return []

    def _describe(self, device, product):
        model = device.model
        zones = self._if_it_can(device.zones)
        zone_effects = {zone: self._if_it_can(device.effects, zone) for zone in zones}
        return {
            "id": device.serial(),
            "name": model.name,
            "type": model.type,
            "vid_pid": f"{razer.VENDOR:04x}:{product:04x}",
            "firmware": self._safe(device.firmware),
            "capabilities": {
                "has_lighting": any(zone_effects.values()),
                "has_dpi": bool(model.max_dpi),
                "has_dpi_stages": bool(model.max_dpi),
                "has_poll_rate": bool(model.poll_rates),
                "has_matrix": bool(model.matrix),
                "matrix": list(model.matrix) if model.matrix else None,
                "has_brightness": "matrix" in zones,
                "has_smart_reel": model.smart_reel,
                "has_battery": model.battery,
                "has_idle_time": model.battery,
                "has_low_battery_threshold": model.battery,
                "max_dpi": model.max_dpi,
                "poll_rates": list(model.poll_rates),
                "effects": zone_effects.get("matrix", []),
                "zones": list(zone_effects),
                "zone_effects": zone_effects,
            },
        }

    def _with(self, device_id, act, writes=False):
        """What `act` gets from a device by its ID. LookupError if it isn't connected."""
        with self._lock:
            for _, product, node, known in self._nodes():
                if known["id"] == device_id:
                    link, model = self._open(product, node, writes)
                    with link:
                        return act(RazerDevice(link, model), known)
        raise LookupError("Device not found")

    def _change(self, device_id, act):
        """Let `act` change a device's settings. It checks everything it's given before it sends
        anything."""
        if not self._writes:
            raise ValueError("The Ctrl app's own Razer driver only reads for now")
        try:
            self._with(device_id, act, writes=True)
        except OSError as e:
            raise RuntimeError(e.strerror or str(e)) from e
        return True

    def handles(self, device_id):
        with self._lock:
            return any(known["id"] == device_id for *_, known in self._nodes())

    def get_devices(self):
        with self._lock:
            return [known for *_, known in self._nodes()]

    def get_device_state(self, device_id):
        try:
            return self._with(device_id, self._state)
        except LookupError:
            return None

    def _state(self, device, known):
        model, safe = device.model, self._safe
        state = {
            "serial": known["id"],
            "name": known["name"],
            "type": known["type"],
            "firmware": known["firmware"],
            "battery": None,
            "charging": None,
            "brightness": safe(device.brightness, "matrix"),
        }
        if model.battery:
            state["battery"] = safe(device.battery)
            state["charging"] = safe(device.charging)
            state["idle_time"] = safe(device.idle_time)
            state["low_battery_threshold"] = safe(device.low_battery)
        if model.max_dpi:
            profile = state["onboard_profile"] = safe(device.onboard_profile)
            state["dpi"] = safe(device.dpi)
            if profile is not None:
                stages = safe(device.dpi_stages, profile)
                if stages:
                    state["dpi_stages"] = stages
                state["poll_rate"] = safe(device.poll_rate, profile)
                if model.smart_reel:
                    state["smart_reel"] = safe(device.smart_reel, profile)
        if model.profile_leds:
            state["profile_leds"] = {
                colour: safe(device.profile_led, led) for colour, led in model.profile_leds.items()
            }
        return state

    def get_lighting(self, device_id):
        try:
            return self._with(device_id, self._lighting)
        except LookupError:
            return None

    def _lighting(self, device, known):
        zones = known["capabilities"]["zones"]
        looks = {zone: self._safe(device.lighting, zone) for zone in zones}
        return {zone: look for zone, look in looks.items() if look}

    # ---- changes -----------------------------------------------------------------------------

    def set_lighting(self, device_id, zone, effect, colour_hex, speed, direction):
        effect = EFFECT_ALIASES.get(str(effect).lower(), str(effect).lower())
        rgb = to_rgb(check_frame([[colour_hex or "#000000"]], 1, 1)[0][0])
        speed = max(1, min(int(speed), 3))

        def act(device, known):
            can = known["capabilities"]["zone_effects"]
            zones = list(can) if zone in EVERYWHERE else [zone]
            if not zones or any(z not in can for z in zones):
                raise ValueError(f"{known['name']} has no '{zone or 'matrix'}' lighting zone")
            for z in zones:
                if effect not in can[z]:
                    where = known["name"] if zone in EVERYWHERE else f"{known['name']} ({z})"
                    raise ValueError(f"{where} does not support the '{effect}' effect")
            for z in zones:
                device.set_effect(z, effect, rgb, speed, direction)

        return self._change(device_id, act)

    def set_brightness(self, device_id, brightness):
        percent = max(0, min(int(brightness), 100))

        def act(device, known):
            zones = known["capabilities"]["zones"]
            if not zones:
                raise ValueError(f"{known['name']} does not support brightness control")
            for zone in zones:
                device.set_brightness(zone, percent)

        return self._change(device_id, act)

    def set_frame(self, device_id, frame):
        def act(device, known):
            size = known["capabilities"]["matrix"]
            if not size:
                raise ValueError(f"{known['name']} has no per-key lighting")
            device.draw(check_frame(frame, *size), known["capabilities"]["zones"])

        return self._change(device_id, act)

    def set_performance(self, device_id, dpi_x, dpi_y, poll_rate, dpi_stage=None, dpi_stages=None):
        def act(device, known):
            model, name = device.model, known["name"]
            dpi = wanted = None
            if dpi_x is not None or dpi_y is not None:
                if not model.max_dpi:
                    raise ValueError(f"{name} does not support DPI changes")
                x, y = (
                    dpi_x if dpi_x is not None else dpi_y,
                    dpi_y if dpi_y is not None else dpi_x,
                )
                dpi = [max(MIN_DPI, min(int(value), model.max_dpi)) for value in (x, y)]
            if poll_rate is not None:
                if not model.poll_rates:
                    raise ValueError(f"{name} does not support polling rate changes")
                if int(poll_rate) not in model.poll_rates:
                    raise ValueError(f"Polling rate must be one of {list(model.poll_rates)}")
            if dpi_stage is not None or dpi_stages is not None:
                if not model.max_dpi:
                    raise ValueError(f"{name} does not support DPI stages")
                table = check_stages(dpi_stages, model.max_dpi) if dpi_stages is not None else None
                profile = device.onboard_profile()
                now = device.dpi_stages(profile)
                table = table or [tuple(stage) for stage in now["stages"]]
                active = int(dpi_stage) if dpi_stage is not None else min(now["active"], len(table))
                if not 1 <= active <= len(table):
                    raise ValueError(f"DPI stage must be between 1 and {len(table)}")
                wanted = profile, active, table
            if dpi:
                device.set_dpi(*dpi)
            if wanted:
                profile, active, table = wanted
                device.set_dpi_stages(profile, active, table)
                # The profile keeps its DPI apart from the stages.
                device.set_dpi(*table[active - 1], store=profile)
            if poll_rate is not None:
                device.set_poll_rate(device.onboard_profile(), int(poll_rate))

        return self._change(device_id, act)

    def set_power(self, device_id, idle_time=None, low_battery_threshold=None):
        if idle_time is None and low_battery_threshold is None:
            raise ValueError("Nothing to change: give a sleep timer or a low-battery level")
        seconds = check_idle_time(idle_time) if idle_time is not None else None
        percent = None
        if low_battery_threshold is not None:
            percent = check_low_battery(low_battery_threshold)

        def act(device, known):
            if not device.model.battery:
                raise ValueError(f"{known['name']} has no battery settings")
            if seconds is not None:
                device.set_idle_time(seconds)
            if percent is not None:
                device.set_low_battery(percent)

        return self._change(device_id, act)

    def set_smart_reel(self, device_id, enabled):
        def act(device, known):
            if not device.model.smart_reel:
                raise ValueError(f"{known['name']} has no Smart Reel")
            device.set_smart_reel(device.onboard_profile(), bool(enabled))

        return self._change(device_id, act)

    def status(self):
        nodes = self._find(MODELS)
        if not nodes:
            return IDLE, "No Razer device it knows is connected."
        for _, _, node in nodes:
            try:
                self._connect(node).close()
            except PermissionError:
                return PROBLEM, "The Ctrl app can't reach your Razer devices directly yet."
            except OSError as e:
                return PROBLEM, f"A Razer device can't be opened: {e.strerror or e}."
        return OK, "Sets them itself." if self._writes else "Reads them itself."
