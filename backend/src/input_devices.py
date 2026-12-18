"""Find input devices through evdev: non-Razer devices the app knows about, and the
event nodes of any device (used by the remapper).

OpenRazer only covers Razer hardware. Devices listed in KNOWN_DEVICES, and any game
controller, are shown in the app too; they have no lighting or DPI control here, only
remapping.
"""

import logging
import re

try:
    import evdev
    from evdev import ecodes
except ImportError:  # pragma: no cover - evdev is a distro package
    evdev = None
    ecodes = None

logger = logging.getLogger(__name__)

# phys of the virtual devices the remapper creates; never treat them as hardware. They keep
# the real device's name so desktop settings (pointer speed etc.) still apply.
VIRTUAL_PHYS = "razerctrl/remap"
# Other programs' virtual controllers: Steam Input's "Microsoft X-Box 360 pad N". And the GameSir
# T4 Kaleid's app mode, which it is in for a moment while its lighting is saved
# (gamesir_lighting.py).
IGNORED_IDS = {(0x28DE, 0x11FF), (0x3537, 0x9129)}

BUS_NAMES = {0x03: "USB", 0x05: "Bluetooth"}

RAZER_VENDOR = 0x1532
# OpenRazer names a device that connects more than one way after the connection, and each
# way has its own USB ID: "Razer Basilisk V3 Pro (Wired)" is 1532:00aa, "(Wireless)" (its
# dongle) 1532:00ab. Others say "(Receiver)" or "(Bluetooth)".
CONNECTION_SUFFIX = re.compile(r"\s*\((?:wired|wireless|receiver|bluetooth)\)\s*$", re.I)
RAZER_KEY = re.compile(r"^razer:[a-z0-9]+(?:-[a-z0-9]+)*$")

KNOWN_DEVICES = [
    {
        "catalog": "redragon-k587-pro",
        "name": "Redragon K587 PRO",
        "type": "keyboard",
        # (vendor, product) per connection, seen on a real unit: Bluetooth reports itself as
        # "BT 3.0 KEYBOARD", its cable as "BY Tech Gaming Keyboard" (a generic chipset ID) and
        # its 2.4 GHz receiver as "Compx 2.4G Wireless Receiver".
        "ids": [(0x3554, 0xFA08), (0x258A, 0x010C), (0x3554, 0xFA09)],
        # The receiver is a USB device, but the keyboard is wireless on it.
        "connections": {(0x3554, 0xFA09): "2.4 GHz"},
    },
    {
        "catalog": "xbox-controller",
        "name": "Xbox Controller",
        "type": "controller",
        # Every Microsoft gamepad (Xbox 360/One/Series/Elite; USB, Bluetooth or the wireless
        # adapter) has its own product ID, so match the vendor and "is a gamepad" instead.
        "vendors": [0x045E],
        "gamepad": True,
    },
]
# Other gamepads are listed as generic controllers with the Xbox layout, which most copy.
GENERIC_CONTROLLER = "xbox-controller"

NO_CAPABILITIES = {
    "has_lighting": False,
    "has_dpi": False,
    "has_dpi_stages": False,
    "has_poll_rate": False,
    "has_matrix": False,
    "has_brightness": False,
    "has_battery": False,
    "max_dpi": None,
    "poll_rates": [],
    "effects": [],
    "zones": [],
}


def available():
    return evdev is not None


def vid_pid(vendor, product):
    return f"{vendor:04x}:{product:04x}"


def parse_vid_pid(value):
    vendor, product = value.lower().split(":")
    return int(vendor, 16), int(product, 16)


def _open_all():
    if evdev is None:
        return []
    devices = []
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
        except OSError:
            continue
        if dev.phys == VIRTUAL_PHYS or (dev.info.vendor, dev.info.product) in IGNORED_IDS:
            dev.close()
            continue
        devices.append(dev)
    return devices


def is_gamepad(dev):
    caps = dev.capabilities(absinfo=False)
    return ecodes.BTN_GAMEPAD in caps.get(ecodes.EV_KEY, []) and ecodes.EV_ABS in caps


def _groups():
    """Connected devices by (vendor, product): their event nodes, bus, and whether one of
    the nodes is a gamepad (with the gamepad node's name)."""
    groups = {}
    for dev in _open_all():
        group = groups.setdefault(
            (dev.info.vendor, dev.info.product),
            {"paths": [], "bustype": dev.info.bustype, "pad": False, "name": dev.name},
        )
        group["paths"].append(dev.path)
        try:
            if is_gamepad(dev) and not group["pad"]:
                group["pad"], group["name"] = True, dev.name
        except OSError:
            pass
        dev.close()
    return groups


def _known_matches(known, ids, pad):
    if "ids" in known:
        return ids in known["ids"]
    return ids[0] in known["vendors"] and pad == known.get("gamepad", False)


def razer_key(name):
    """The remap key of a Razer device: its model, the same over a cable, a dongle or
    Bluetooth, so bindings follow the device ("Razer Basilisk V3 Pro (Wired)" ->
    "razer:basilisk-v3-pro"). None for an empty name."""
    base = CONNECTION_SUFFIX.sub("", name or "").strip()
    base = re.sub(r"^razer\s+", "", base, flags=re.I)
    slug = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:60].strip("-")
    return f"razer:{slug}" if slug else None


def is_razer_key(key):
    return bool(RAZER_KEY.match(key or "")) and len(key) <= 66


def check_key(key):
    """A remap key is a known device's catalog id (all its connections), a Razer model
    (razer_key) or a plain "vvvv:pppp" ID. ValueError if it is none of these."""
    if is_razer_key(key) or any(key == known["catalog"] for known in KNOWN_DEVICES):
        return
    parse_vid_pid(key)


def node_paths(key, ids=()):
    """Event node paths of every interface of the device(s) behind a remap key. A Razer
    model covers the USB IDs ("vvvv:pppp") it has been seen with, given as ids."""
    check_key(key)
    known = next((k for k in KNOWN_DEVICES if k["catalog"] == key), None)
    model_ids = {parse_vid_pid(i) for i in ids} if is_razer_key(key) else None
    paths = []
    for found, group in _groups().items():
        if known is not None:
            match = _known_matches(known, found, group["pad"])
        elif model_ids is not None:
            match = found in model_ids
        else:
            match = found == parse_vid_pid(key)
        if match:
            paths += group["paths"]
    return sorted(paths)


def present_ids():
    """{(vendor, product): bustype} for every connected input device."""
    return {ids: group["bustype"] for ids, group in _groups().items()}


def _entry(device_id, name, type_, ids, bustype, catalog, remap_id, connection=None):
    return {
        "id": device_id,
        "name": name,
        "type": type_,
        "vid_pid": vid_pid(*ids),
        "firmware": None,
        "connection": connection or BUS_NAMES.get(bustype, "Wireless"),
        "catalog_id": catalog,
        "remap_id": remap_id,
        "capabilities": dict(NO_CAPABILITIES, has_remap=True),
    }


def list_devices():
    """Known non-Razer devices and game controllers that are connected, shaped like
    OpenRazer devices."""
    if evdev is None:
        return []
    groups = _groups()
    devices = []
    claimed = set()
    for known in KNOWN_DEVICES:
        for ids, group in sorted(groups.items()):
            if ids in claimed or not _known_matches(known, ids, group["pad"]):
                continue
            claimed.add(ids)
            # One entry and one remap whichever way (or how many times) it is connected.
            if not any(d["id"] == f"input:{known['catalog']}" for d in devices):
                devices.append(
                    _entry(
                        f"input:{known['catalog']}",
                        known["name"],
                        known["type"],
                        ids,
                        group["bustype"],
                        known["catalog"],
                        known["catalog"],
                        known.get("connections", {}).get(ids),
                    )
                )
    for ids, group in sorted(groups.items()):
        if ids in claimed or not group["pad"]:
            continue
        key = vid_pid(*ids)
        devices.append(
            _entry(
                f"input:{key}",
                group["name"],
                "controller",
                ids,
                group["bustype"],
                GENERIC_CONTROLLER,
                key,
            )
        )
    return devices


def get_device_state(device_id):
    for dev in list_devices():
        if dev["id"] == device_id:
            return {
                "serial": dev["id"],
                "name": dev["name"],
                "type": dev["type"],
                "firmware": None,
                "battery": None,
                "charging": None,
                "connection": dev["connection"],
            }
    return None
