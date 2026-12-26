"""Lighting of non-Razer keyboards that the app drives itself over raw HID: the Redragon K587
PRO on its USB cable, whose 258a:010c chipset (Sinowealth) it shares with AULA, Kreo and other
keyboards. It's driven the way OpenRGB's "Sinowealth Keyboard 10c" driver and SignalRGB do it,
checked on a real K587 PRO:

- The keyboard is asked its model: feature report 6 = 06 82 01 00 01 00 06, zero-padded to 520
  bytes with the report ID, then read back. Byte 13 of the answer is the model (0xa0 for the
  K587 PRO). Only models in KEYBOARDS are driven: other keyboards on 258a:010c number their
  lights differently.
- Colours: feature report 6 = 06 08 00 00 01 00 7A 01, then R G B for each light slot, 520 bytes.
  A key's slot is column * 6 + row (rows top to bottom, columns left to right), so a 6-row frame
  maps straight onto it.
- Nothing is saved on the keyboard. It shows the colours only while they keep coming, and goes
  back to its own effect (set with its Fn keys) soon after they stop. So a thread keeps sending:
  twice a second for a still look, 20 times a second while an effect animates. If the app
  stops, the keyboard just shows its own effect again.

The app's effects here (static, breathing, spectrum, wave) are drawn by that thread. "onboard"
sends nothing and leaves the keyboard's own effect showing. While the screen saver is on, the
keys can be kept dark instead, whatever the setting.
"""

import colorsys
import fcntl
import json
import logging
import math
import os
import threading
import time
from pathlib import Path

from ...frames import check_frame, to_rgb
from ..driver import IDLE, OK, PROBLEM, Driver

logger = logging.getLogger(__name__)

DEFAULT_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "razerctrl"
    / "keyboard_lighting.json"
)

REPORT_SIZE = 520  # report ID 6 + 519 bytes
ASK_MODEL = bytes([0x06, 0x82, 0x01, 0x00, 0x01, 0x00, 0x06])
COLOURS_HEADER = bytes([0x06, 0x08, 0x00, 0x00, 0x01, 0x00, 0x7A, 0x01])
SLOTS = 0x7A  # light slots in one colour report
MODEL_BYTE = 13
# _IOC(READ | WRITE, 'H', nr, size): HIDIOCSFEATURE is 0x06, HIDIOCGFEATURE 0x07.
HIDIOCSFEATURE = (3 << 30) | (REPORT_SIZE << 16) | (ord("H") << 8) | 0x06
HIDIOCGFEATURE = (3 << 30) | (REPORT_SIZE << 16) | (ord("H") << 8) | 0x07

KEYBOARDS = {
    "redragon-k587-pro": {
        "name": "Redragon K587 PRO",
        "ids": (0x258A, 0x010C),
        "models": {0xA0},
        # 6 rows of 21 columns of slots. The keys use slots 0-107: the 87 main keys where
        # OpenRGB puts the AULA F87 Pro's, G1, G4 and G5 at 103, 106 and 107. M1 stays red and G2
        # and G3 green whatever is sent; M2-M4, MR and the media keys have no light.
        "matrix": (6, 21),
        # Its columns from left to right: G1, G4 and G5 (column 17) sit left of Esc.
        "columns": (17, *range(17)),
    },
}

EFFECTS = ["static", "spectrum", "wave", "breath", "none", "onboard"]
ANIMATED = {"spectrum", "wave", "breath"}
STILL_SECONDS = 0.5  # the keyboard goes back to its own effect about a second without colours
FRAME_SECONDS = 0.05
SCAN_SECONDS = 2.0
SCREENSAVER_SECONDS = 2.0
# One cycle, in seconds, at each speed (1 slow to 3 fast).
PERIODS = {
    "breath": {1: 6.0, 2: 4.0, 3: 2.5},
    "spectrum": {1: 20.0, 2: 10.0, 3: 5.0},
    "wave": {1: 6.0, 2: 3.5, 3: 2.0},
}

DEFAULTS = {
    "effect": "onboard",
    "colour_hex": "#00ff41",
    "speed": 2,
    "direction": "right",
    "brightness": 100,
    "frame": None,
    "off_with_screensaver": True,
}

NOTES = {
    "unplugged": "Its lighting can be set over its USB cable. Plug the cable in to change it here;"
    " over Bluetooth or the dongle, use the keyboard's Fn shortcuts.",
    "no-access": "The Ctrl app can't reach its lighting yet: the System page has the command that"
    " lets it.",
    "unknown-model": "This keyboard answered as a model whose lights the Ctrl app doesn't know, so"
    " it leaves its lighting alone.",
}


def lighting_node(vendor, product, root=Path("/sys/class/hidraw")):
    """(hidraw node, sysfs HID device name) of a keyboard's lighting interface: the one whose
    HID descriptor has the 519-byte feature report 6. (None, None) when it isn't plugged in by
    cable."""
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return None, None
    for entry in entries:
        device = (entry / "device").resolve()
        parts = device.name.split(":")  # "0003:258A:010C.0002"
        if len(parts) != 3:
            continue
        if (parts[1].upper(), parts[2].split(".")[0].upper()) != (
            f"{vendor:04X}",
            f"{product:04X}",
        ):
            continue
        try:
            descriptor = (device / "report_descriptor").read_bytes()
        except OSError:
            continue
        # Report ID 6, report count 519, feature.
        if b"\x85\x06" in descriptor and b"\x96\x07\x02" in descriptor:
            return Path("/dev") / entry.name, device.name
    return None, None


class HidrawLink:
    """An open lighting interface. Raises PermissionError when the node is root-only."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR)

    def ask_model(self):
        ask = bytearray(REPORT_SIZE)
        ask[: len(ASK_MODEL)] = ASK_MODEL
        fcntl.ioctl(self.fd, HIDIOCSFEATURE, bytes(ask))
        time.sleep(0.02)
        answer = bytearray(REPORT_SIZE)
        answer[0] = 0x06
        fcntl.ioctl(self.fd, HIDIOCGFEATURE, answer, True)
        return answer[MODEL_BYTE]

    def send(self, report):
        fcntl.ioctl(self.fd, HIDIOCSFEATURE, report)

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class ScreenSaver:
    """Whether the desktop's screen saver (or lock screen) is on, from the session bus. False
    when that can't be asked."""

    def __init__(self):
        self._proxy = None

    def active(self):
        try:
            if self._proxy is None:
                import dbus

                bus = dbus.SessionBus(private=True)
                self._proxy = bus.get_object("org.freedesktop.ScreenSaver", "/ScreenSaver")
            return bool(self._proxy.GetActive(dbus_interface="org.freedesktop.ScreenSaver"))
        except Exception as e:
            logger.debug("Couldn't ask the screen saver: %s", e)
            self._proxy = None
            return False


def colours_report(slots):
    """The colour report for a list of (r, g, b), one per slot."""
    report = bytearray(REPORT_SIZE)
    report[: len(COLOURS_HEADER)] = COLOURS_HEADER
    for i, rgb in enumerate(slots[:SLOTS]):
        start = len(COLOURS_HEADER) + i * 3
        report[start : start + 3] = bytes(rgb)
    return bytes(report)


def _hue(h):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, 1.0, 1.0)
    return round(r * 255), round(g * 255), round(b * 255)


def render(settings, now, matrix, columns=None):
    """The colour of every slot for a look at time `now` (seconds), brightness included.
    `columns` lists the matrix's columns from left to right on the keyboard, for Wave."""
    rows, cols = matrix
    effect = settings["effect"]
    speed = max(1, min(int(settings.get("speed", 2)), 3))
    base = to_rgb(settings["colour_hex"])
    slots = [(0, 0, 0)] * SLOTS

    def put(row, col, rgb):
        slot = col * rows + row
        if slot < SLOTS:
            slots[slot] = rgb

    if effect == "custom" and settings.get("frame"):
        for r, line in enumerate(settings["frame"]):
            for c, colour in enumerate(line):
                put(r, c, to_rgb(colour))
    elif effect == "static":
        slots = [base] * SLOTS
    elif effect == "breath":
        level = 0.5 - 0.5 * math.cos(2 * math.pi * now / PERIODS["breath"][speed])
        slots = [tuple(round(v * level) for v in base)] * SLOTS
    elif effect == "spectrum":
        slots = [_hue(now / PERIODS["spectrum"][speed])] * SLOTS
    elif effect == "wave":
        sign = -1 if settings.get("direction") == "left" else 1
        columns = columns or range(cols)
        for place, c in enumerate(columns):
            rgb = _hue(place / len(columns) - sign * now / PERIODS["wave"][speed])
            for r in range(rows):
                put(r, c, rgb)
    # "none" leaves every slot dark.

    level = max(0, min(int(settings.get("brightness", 100)), 100)) / 100
    if level < 1:
        slots = [tuple(round(v * level) for v in rgb) for rgb in slots]
    return slots


class KeyboardLighting(Driver):
    """The looks of the keyboards in KEYBOARDS, saved in keyboard_lighting.json, and the thread
    that keeps showing them. Device ids are the app's ("input:redragon-k587-pro")."""

    id = "keyboards"
    name = "Redragon keyboards"

    def __init__(self, path=None, enabled=True, open_link=HidrawLink, find=lighting_node):
        self.path = Path(path) if path else DEFAULT_PATH
        self.enabled = enabled
        self._open_link = open_link
        self._find = find
        self.screensaver = ScreenSaver()
        self._lock = threading.Lock()
        self._settings = self._load()
        # catalog id -> {"link", "device", "status", "model", "next_scan", "sending"}
        self._links = {
            catalog: {"link": None, "device": None, "status": "unplugged", "next_scan": 0.0}
            for catalog in KEYBOARDS
        }
        self._screensaver_on = False
        self._screensaver_checked = -SCREENSAVER_SECONDS
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    # ---- saved looks -------------------------------------------------------------------

    def _load(self):
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as e:
            logger.warning("Couldn't read %s (%s): starting with defaults", self.path, e)
            data = {}
        settings = {}
        for catalog in KEYBOARDS:
            saved = data.get(catalog) if isinstance(data, dict) else None
            merged = dict(DEFAULTS)
            if isinstance(saved, dict):
                merged.update({k: v for k, v in saved.items() if k in DEFAULTS})
            if merged["effect"] not in EFFECTS + ["custom"] or (
                merged["effect"] == "custom" and not isinstance(merged["frame"], list)
            ):
                merged["effect"] = DEFAULTS["effect"]
            settings[catalog] = merged
        return settings

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._settings, indent=1))
            tmp.replace(self.path)
        except OSError as e:
            logger.warning("Couldn't save %s: %s", self.path, e)

    def _change(self, device_id, **changes):
        catalog = self._catalog(device_id)
        with self._lock:
            self._settings[catalog].update(changes)
            self._save()
        self._wake.set()
        return True

    # ---- the app's device ids ------------------------------------------------------------

    @staticmethod
    def handles(device_id):
        return isinstance(device_id, str) and device_id.removeprefix("input:") in KEYBOARDS

    def _catalog(self, device_id):
        catalog = device_id.removeprefix("input:") if isinstance(device_id, str) else None
        if catalog not in KEYBOARDS:
            raise LookupError("Device not found")
        return catalog

    def _require_ready(self, device_id):
        catalog = self._catalog(device_id)
        status = self._links[catalog]["status"]
        if status != "ok":
            raise ValueError(NOTES.get(status, "Its lighting can't be set right now."))
        return catalog

    def link_status(self, catalog):
        return self._links[catalog]["status"] if self.enabled else "unplugged"

    def status(self):
        statuses = [self.link_status(catalog) for catalog in KEYBOARDS]
        if "no-access" in statuses:
            return PROBLEM, NOTES["no-access"]
        if "ok" in statuses:
            return OK, "Draws the lights itself while the keyboard is on its cable."
        return IDLE, NOTES["unknown-model" if "unknown-model" in statuses else "unplugged"]

    def capabilities_for(self, device):
        return self.capabilities(device["catalog_id"])

    def capabilities(self, catalog):
        """Capabilities to put on the keyboard's device entry."""
        status = self.link_status(catalog)
        if status != "ok":
            return {"has_lighting": False, "lighting_note": NOTES.get(status)}
        return {
            "has_lighting": True,
            "has_matrix": True,
            "matrix": list(KEYBOARDS[catalog]["matrix"]),
            "has_brightness": True,
            "effects": list(EFFECTS),
            "zones": ["matrix"],
            "zone_effects": {"matrix": list(EFFECTS)},
            "has_screensaver_off": True,
        }

    def state(self, device_id):
        """Lighting values for the device's state."""
        catalog = self._catalog(device_id)
        if self.link_status(catalog) != "ok":
            return {}
        with self._lock:
            s = self._settings[catalog]
            return {
                "brightness": s["brightness"],
                "lights_off_with_screensaver": s["off_with_screensaver"],
            }

    # ---- the lighting API (see ../driver.py) -------------------------------------

    def get_lighting(self, device_id):
        catalog = self._catalog(device_id)
        with self._lock:
            s = dict(self._settings[catalog])
        if s["effect"] == "custom" and s.get("frame"):
            return {"matrix": {"effect": "custom", "frame": s["frame"]}}
        return {
            "matrix": {
                "effect": s["effect"],
                "colour_hex": s["colour_hex"],
                "speed": s["speed"],
                "direction": s["direction"],
            }
        }

    def set_lighting(self, device_id, zone, effect, colour_hex, speed, direction):
        catalog = self._require_ready(device_id)
        if zone not in (None, "", "matrix", "all"):
            raise ValueError(f"{KEYBOARDS[catalog]['name']} has one lighting zone")
        effect = {"breathing": "breath", "off": "none", "rainbow": "spectrum"}.get(
            (effect or "").lower(), (effect or "").lower()
        )
        if effect not in EFFECTS:
            raise ValueError(f"{KEYBOARDS[catalog]['name']} does not support the '{effect}' effect")
        colour = check_frame([[colour_hex]], 1, 1)[0][0]
        return self._change(
            device_id,
            effect=effect,
            colour_hex=colour,
            speed=max(1, min(int(speed), 3)),
            direction="left" if direction in ("left", "up") else "right",
            frame=None,
        )

    def set_frame(self, device_id, frame):
        catalog = self._require_ready(device_id)
        frame = check_frame(frame, *KEYBOARDS[catalog]["matrix"])
        return self._change(device_id, effect="custom", frame=frame)

    def set_brightness(self, device_id, brightness):
        self._require_ready(device_id)
        return self._change(device_id, brightness=max(0, min(int(brightness), 100)))

    def set_screensaver_off(self, device_id, enabled):
        self._require_ready(device_id)
        return self._change(device_id, off_with_screensaver=bool(enabled))

    # ---- showing the looks -----------------------------------------------------------------

    def start(self):
        if not self.enabled or self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="keyboard-lighting", daemon=True)
        self._thread.start()

    def shutdown(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=2)
        for state in self._links.values():
            if state["link"]:
                state["link"].close()
                state["link"] = None

    def _run(self):
        while not self._stop.is_set():
            try:
                delay = self.tick(time.monotonic())
            except Exception:
                logger.exception("Keyboard lighting failed")
                delay = SCAN_SECONDS
            self._wake.wait(delay)
            self._wake.clear()

    def _connect(self, catalog, now):
        state = self._links[catalog]
        node, device = self._find(*KEYBOARDS[catalog]["ids"])
        if node is None:
            state["status"] = "unplugged"
            state["device"] = None
            return
        if state["status"] == "unknown-model" and state["device"] == device:
            return  # asked already; ask again only once it's plugged in again
        try:
            link = self._open_link(node)
        except PermissionError:
            state["status"] = "no-access"
            return
        except OSError as e:
            logger.debug("Couldn't open %s: %s", node, e)
            state["status"] = "unplugged"
            return
        try:
            model = link.ask_model()
        except OSError as e:
            logger.info("%s didn't answer the model question: %s", node, e)
            link.close()
            state["status"] = "unplugged"
            return
        state["device"] = device
        if model not in KEYBOARDS[catalog]["models"]:
            logger.info(
                "Keyboard at %s is model 0x%02x, not one whose lights are known: leaving it alone",
                node,
                model,
            )
            link.close()
            state["status"] = "unknown-model"
            return
        logger.info("Driving the lighting of the %s at %s", KEYBOARDS[catalog]["name"], node)
        state["link"] = link
        state["status"] = "ok"

    def _screensaver_active(self, now):
        if now - self._screensaver_checked >= SCREENSAVER_SECONDS:
            self._screensaver_checked = now
            self._screensaver_on = self.screensaver.active()
        return self._screensaver_on

    def tick(self, now):
        """Connect to plugged-in keyboards and send each its look for `now`. Returns how long
        until the next tick."""
        delay = SCAN_SECONDS
        for catalog in KEYBOARDS:
            state = self._links[catalog]
            if state["link"] is None:
                if now < state["next_scan"]:
                    delay = min(delay, state["next_scan"] - now)
                    continue
                state["next_scan"] = now + SCAN_SECONDS
                self._connect(catalog, now)
                if state["link"] is None:
                    continue
            with self._lock:
                settings = dict(self._settings[catalog])
            if settings["off_with_screensaver"] and self._screensaver_active(now):
                slots = [(0, 0, 0)] * SLOTS
                wait = STILL_SECONDS
            elif settings["effect"] == "onboard":
                # Nothing sent: the keyboard shows its own effect. Look again now and then for
                # the screen saver.
                delay = min(delay, SCREENSAVER_SECONDS if settings["off_with_screensaver"] else 1.0)
                continue
            else:
                keyboard = KEYBOARDS[catalog]
                slots = render(settings, now, keyboard["matrix"], keyboard.get("columns"))
                wait = FRAME_SECONDS if settings["effect"] in ANIMATED else STILL_SECONDS
            try:
                state["link"].send(colours_report(slots))
            except OSError as e:
                logger.info("Lost the %s's lighting: %s", KEYBOARDS[catalog]["name"], e)
                state["link"].close()
                state["link"] = None
                state["status"] = "unplugged"
                state["next_scan"] = now + SCAN_SECONDS
                continue
            delay = min(delay, wait)
        return delay
