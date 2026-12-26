"""Checks that this Linux machine is set up for the app.

Each check says what it found and, when something is wrong, how to fix it, usually with a
command to paste into a terminal. Nothing here changes the system.

Statuses: "ok", "info" (worth knowing, nothing to fix), "warn" (works partly or needs a
re-login) and "fail" (a feature can't work until it is fixed).
"""

import grp
import logging
import os
import pwd
import re
import shlex
from pathlib import Path

from . import controller_order
from .engine.drivers.gamesir_lighting import rule_installed
from .thermal_modes import MODULE_COMMAND as THERMAL_MODULE_COMMAND
from .thermal_modes import RULE_COMMAND as THERMAL_RULE_COMMAND

logger = logging.getLogger(__name__)

RAZER_VENDOR = "1532"
RAZER_MODULES = ("razerkbd", "razermouse", "razeraccessory", "razerkraken")
# Installed with OpenRazer's drivers; it sets the group that may use Razer devices.
RAZER_RULES = (
    Path("/etc/udev/rules.d/99-razer.rules"),
    Path("/usr/lib/udev/rules.d/99-razer.rules"),
    Path("/lib/udev/rules.d/99-razer.rules"),
)
SECURE_BOOT = Path("/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c")
OPENRAZER_DOWNLOAD = "https://openrazer.github.io/#download"
UINPUT_RULE_COMMAND = (
    'echo \'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"\''
    " | sudo tee /etc/udev/rules.d/99-razerctrl-uinput.rules"
    " && sudo udevadm control --reload"
    " && sudo udevadm trigger --action=change --sysname-match=uinput"
)
# Keyboards whose lighting the app sets through their raw HID nodes (/dev/hidraw*), which are
# root-only unless a rule opens them: (vendor, product, name). 258a:010c is a chipset ID that the
# Redragon K587 PRO shares with AULA, Kreo and other keyboards on its cable.
HIDRAW_KEYBOARDS = (("258A", "010C", "Redragon K587 PRO"),)
HIDRAW_RULE_COMMAND = (
    'echo \'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="258a", ATTRS{idProduct}=="010c",'
    ' GROUP="input", MODE="0660"\''
    " | sudo tee /etc/udev/rules.d/99-razerctrl-keyboards.rules"
    " && sudo udevadm control --reload"
    " && sudo udevadm trigger --action=change --subsystem-match=hidraw"
)
# An Alienware desktop's case lighting controller (alienware_lighting.py), also raw HID.
ALIENWARE_LIGHTING = ("187C", "0550", "Alienware")
ALIENWARE_RULE_COMMAND = (
    'echo \'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="187c", ATTRS{idProduct}=="0550",'
    ' GROUP="input", MODE="0660"\''
    " | sudo tee /etc/udev/rules.d/99-razerctrl-alienware.rules"
    " && sudo udevadm control --reload"
    " && sudo udevadm trigger --action=change --subsystem-match=hidraw"
)
# The GameSir T4 Kaleid's app mode (USB 3537:9129), which the app puts it in for a moment to save
# its lighting (gamesir_lighting.py): raw HID too, but only there while the lighting is saved, so
# the rule needs no trigger.
GAMESIR = ("3537", ("1004", "9129"), "GameSir T4 Kaleid")
GAMESIR_RULE_COMMAND = (
    'echo \'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3537", ATTRS{idProduct}=="9129",'
    ' GROUP="input", MODE="0660"\''
    " | sudo tee /etc/udev/rules.d/99-razerctrl-gamesir.rules"
    " && sudo udevadm control --reload"
)
# An Alienware's WMAX interface, which alienware_wmi uses for its thermal modes and fans.
ALIENWARE_WMAX = "A70591CE-A997-11DA-B012-B622A1EF5492"
# SATA drives report their temperature through the kernel's drivetemp module, which most
# distributions don't load.
DRIVETEMP_COMMAND = (
    "echo drivetemp | sudo tee /etc/modules-load.d/drivetemp.conf && sudo modprobe drivetemp"
)
# Steam Input's virtual "Microsoft X-Box 360 pad".
STEAM_PAD = "Vendor=28de Product=11ff"
# The systemd user service `npm run service` installs (scripts/service.sh), and the app's
# folder this backend runs from.
SERVICE = "razerctrl-backend.service"
APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _check(id_, label, status, detail, fix=None, command=None):
    return {
        "id": id_,
        "label": label,
        "status": status,
        "detail": detail,
        "fix": fix,
        "command": command,
    }


def _read(path):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def _os_ids():
    """ID and ID_LIKE from /etc/os-release, e.g. {"cachyos", "arch"}."""
    ids = set()
    for line in _read("/etc/os-release").splitlines():
        key, _, value = line.partition("=")
        if key in ("ID", "ID_LIKE"):
            ids.update(value.strip().strip('"').lower().split())
    return ids


def _join(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _group_state(name):
    """ "active" (this process has it), "pending" (added since login), "absent" or "missing"."""
    try:
        group = grp.getgrnam(name)
    except KeyError:
        return "missing"
    if group.gr_gid == os.getgid() or group.gr_gid in os.getgroups():
        return "active"
    user = pwd.getpwuid(os.getuid())
    if user.pw_name in group.gr_mem or user.pw_gid == group.gr_gid:
        return "pending"
    return "absent"


RELOGIN = "Log out and back in (or reboot) so it applies."


# --- OpenRazer ---------------------------------------------------------------------------------


def _openrazer_install_command():
    ids = _os_ids()
    if "arch" in ids:
        return (
            "sudo pacman -S --needed openrazer-daemon openrazer-driver-dkms python-openrazer"
            " && systemctl --user enable --now openrazer-daemon"
        )
    if "ubuntu" in ids:
        return (
            "sudo add-apt-repository ppa:openrazer/stable && sudo apt install openrazer-meta"
            " && systemctl --user enable --now openrazer-daemon"
        )
    if "debian" in ids:
        return "sudo apt install openrazer-meta && systemctl --user enable --now openrazer-daemon"
    return None


def daemon_check(mode, forced_mock, running, version):
    label = "OpenRazer daemon"
    if forced_mock:
        return _check(
            "openrazer",
            label,
            "warn",
            "RAZERCTRL_MOCK is set, so the app shows sample devices and changes no hardware.",
            "Start the Ctrl app without RAZERCTRL_MOCK to use your devices.",
        )
    if mode != "openrazer":
        return _check(
            "openrazer",
            label,
            "fail",
            "The OpenRazer library couldn't be loaded, so the app shows sample devices"
            " instead of yours.",
            "Install OpenRazer, then restart the Ctrl app. If it is installed, run `npm run setup`"
            f" to rebuild the app's Python environment. Other distributions: {OPENRAZER_DOWNLOAD}",
            _openrazer_install_command(),
        )
    if not running:
        return _check(
            "openrazer",
            label,
            "fail",
            "The OpenRazer daemon isn't running, so Razer devices can't be found or changed.",
            "Start it, and have it start when you log in.",
            "systemctl --user enable --now openrazer-daemon",
        )
    return _check(
        "openrazer", label, "ok", f"Running (version {version})." if version else "Running."
    )


# --- Kernel drivers ----------------------------------------------------------------------------


def _razer_rules():
    for path in RAZER_RULES:
        text = _read(path)
        if text:
            return text
    return ""


def _secure_boot():
    """True when Secure Boot is on (unsigned drivers then can't load)."""
    try:
        data = SECURE_BOOT.read_bytes()
    except OSError:
        return False
    # 4 bytes of attributes, then the value.
    return len(data) >= 5 and data[4] == 1


def _supported_products(release):
    """Razer product IDs that the installed drivers claim, from modules.alias."""
    text = _read(f"/lib/modules/{release}/modules.alias")
    pattern = re.compile(r"^alias hid:\S*v0000" + RAZER_VENDOR + r"p0000([0-9A-Fa-f]{4})\s+razer")
    return {m.group(1).lower() for m in map(pattern.match, text.splitlines()) if m}


def _has_modules(release):
    """Whether the kernel's module folder is on disk. Updating a kernel package deletes the
    running kernel's folder; the modules already loaded keep working until a restart."""
    return any(Path(f"{root}/{release}").is_dir() for root in ("/lib/modules", "/usr/lib/modules"))


def _flavour(release):
    """A kernel's flavour, what stays the same when it's updated: "7.3.8-1-cachyos" -> "cachyos",
    "6.8.0-45-generic" -> "generic"."""
    return re.sub(r"^\d+(?:\.\d+)*(?:-\d+)?[.-]?", "", release)


def _other_kernels(release):
    """The installed kernels other than the running one: those of its flavour first (the one
    an update of it brings), newest first."""
    names = set()
    for root in ("/lib/modules", "/usr/lib/modules"):
        try:
            names |= {p.name for p in Path(root).iterdir() if p.is_dir()}
        except OSError:
            pass
    names.discard(release)

    def order(name):
        version = [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]
        return (_flavour(name) == _flavour(release), version)

    return sorted(names, key=order, reverse=True)


def _razer_hid_devices():
    """{product_id: {"name", "drivers"}} for the Razer HID interfaces the kernel sees."""
    found = {}
    try:
        entries = list(Path("/sys/bus/hid/devices").iterdir())
    except OSError:
        return found
    for entry in entries:
        parts = entry.name.split(":")  # "0003:1532:022B.0001"
        if len(parts) != 3 or parts[1].upper() != RAZER_VENDOR:
            continue
        product = parts[2].split(".")[0].lower()
        driver_link = entry / "driver"
        driver = os.path.basename(os.path.realpath(driver_link)) if driver_link.exists() else ""
        info = found.setdefault(product, {"name": "", "drivers": set()})
        info["drivers"].add(driver)
        if not info["name"]:
            for line in _read(entry / "uevent").splitlines():
                if line.startswith("HID_NAME="):
                    info["name"] = line.split("=", 1)[1].strip()
    return found


def _device_label(product, info):
    name = info["name"] or "Razer device"
    # HID names often repeat the vendor: "Razer Razer Tartarus V2".
    name = re.sub(r"^Razer Razer ", "Razer ", name)
    return f"{name} ({RAZER_VENDOR}:{product})"


def _headers_command(release):
    ids = _os_ids()
    pkgbase = _read(f"/usr/lib/modules/{release}/pkgbase").strip()
    if "arch" in ids and pkgbase:
        return f"sudo pacman -S --needed {pkgbase}-headers && sudo dkms autoinstall"
    if "ubuntu" in ids or "debian" in ids:
        return f"sudo apt install linux-headers-{release} && sudo dkms autoinstall"
    if "fedora" in ids:
        return f"sudo dnf install kernel-devel-{release} && sudo dkms autoinstall"
    return "sudo dkms autoinstall"


def driver_check():
    label = "Razer drivers"
    release = os.uname().release
    if not _razer_rules():
        return _check(
            "drivers",
            label,
            "fail",
            "OpenRazer's kernel drivers aren't installed, so Razer devices only work as plain"
            " keyboards and mice.",
            f"Install OpenRazer's drivers: {OPENRAZER_DOWNLOAD}",
            _openrazer_install_command(),
        )

    supported = _supported_products(release)
    if not supported and not _has_modules(release):
        updated = _kernel_updated(label, release)
        if updated:
            return updated
    if not supported:
        return _check(
            "drivers",
            label,
            "fail",
            f"The Razer drivers aren't built for the running kernel ({release}). This usually"
            " happens after a kernel update when that kernel's headers aren't installed.",
            "Install this kernel's headers and rebuild the drivers, then reboot.",
            _headers_command(release),
        )

    loaded = {line.split()[0] for line in _read("/proc/modules").splitlines() if line.strip()}
    devices = _razer_hid_devices()
    driven = {p: i for p, i in devices.items() if any(d.startswith("razer") for d in i["drivers"])}
    stuck = {p: i for p, i in devices.items() if p not in driven and p in supported}
    unsupported = {p: i for p, i in devices.items() if p not in driven and p not in supported}

    if stuck:
        names = _join(_device_label(p, i) for p, i in stuck.items())
        if not any(m in loaded for m in RAZER_MODULES):
            secure = (
                " Secure Boot is on, so the drivers only load if they are signed with a key"
                " your firmware trusts."
                if _secure_boot()
                else ""
            )
            return _check(
                "drivers",
                label,
                "fail",
                f"The Razer drivers are installed but not loaded, so {names} can't be"
                f" controlled.{secure}",
                "Load them now. They normally load by themselves when a device is plugged in.",
                "sudo modprobe -a " + " ".join(RAZER_MODULES),
            )
        return _check(
            "drivers",
            label,
            "warn",
            f"The Razer drivers are loaded but aren't handling {names}.",
            "Unplug the device and plug it back in.",
        )

    if driven:
        detail = f"Handling {_join(_device_label(p, i) for p, i in driven.items())}."
    else:
        detail = f"Built for the running kernel ({release}). No Razer devices are plugged in."
    if unsupported:
        names = _join(_device_label(p, i) for p, i in unsupported.items())
        verb = "isn't" if len(unsupported) == 1 else "aren't"
        return _check(
            "drivers",
            label,
            "info",
            f"{detail} {names} {verb} supported by OpenRazer, so the app can't change"
            " its settings.",
        )
    return _check("drivers", label, "ok", detail)


def _kernel_updated(label, release):
    """The check when the running kernel's modules were removed by a kernel update that waits
    for a restart, or None if no other kernel is installed."""
    others = _other_kernels(release)
    if not others:
        return None
    new = others[0]
    loaded = {line.split()[0] for line in _read("/proc/modules").splitlines() if line.strip()}
    running = any(m in loaded for m in RAZER_MODULES)
    # The new kernel's drivers are the same version, so they say which devices they handle.
    supported = _supported_products(new)
    stuck = {
        p: i
        for p, i in _razer_hid_devices().items()
        if p in supported and not any(d.startswith("razer") for d in i["drivers"])
    }
    updated = f"A kernel update removed the running kernel's ({release}) drivers from disk"
    names = _join(_device_label(p, i) for p, i in stuck.items())

    if supported:
        if stuck:
            return _check(
                "drivers",
                label,
                "fail",
                f"{updated}, so the Razer drivers can't load and {names} can't be controlled."
                f" They're already built for the new kernel ({new}).",
                f"Restart the computer to start {new}.",
            )
        now = (
            "The Razer drivers loaded before that keep working"
            if running
            else "No Razer devices need the drivers now"
        )
        return _check(
            "drivers",
            label,
            "info",
            f"{updated}. {now}, and they're already built for the new kernel ({new}).",
            f"Restart the computer when it suits you, to start {new}.",
        )

    works = " The ones loaded now keep working until then." if running and not stuck else ""
    return _check(
        "drivers",
        label,
        "warn" if running and not stuck else "fail",
        f"{updated}, and the Razer drivers aren't built for the new kernel ({new}), so they"
        f" won't load once you restart.{works}",
        "Install the new kernel's headers and rebuild the drivers, then restart the computer.",
        _headers_command(new),
    )


def group_check():
    match = re.search(r'GROUP:?="([^"]+)"', _razer_rules())
    if not match:
        return None  # OpenRazer isn't installed; the driver check says so.
    name = match.group(1)
    label = f"OpenRazer access ({name} group)"
    state = _group_state(name)
    if state == "active":
        return _check("razer-group", label, "ok", f"You're in the {name} group.")
    if state == "pending":
        return _check(
            "razer-group",
            label,
            "warn",
            f"You were added to the {name} group after this session started.",
            RELOGIN,
        )
    command = f"sudo gpasswd -a $USER {name}"
    if state == "missing":
        command = f"sudo groupadd --system {name} && {command}"
    return _check(
        "razer-group",
        label,
        "fail",
        f"You aren't in the {name} group, so the OpenRazer daemon can't use your devices.",
        "Add yourself to it, then log out and back in.",
        command,
    )


# --- Remapping ---------------------------------------------------------------------------------


def input_check():
    label = "Reading keyboards and controllers"
    nodes = sorted(Path("/dev/input").glob("event*"))
    readable = [p for p in nodes if os.access(p, os.R_OK | os.W_OK)]
    if nodes and len(readable) == len(nodes):
        return _check(
            "input",
            label,
            "ok",
            f"Remapping can read all {len(nodes)} input devices.",
        )
    state = _group_state("input")
    if state == "pending":
        return _check(
            "input",
            label,
            "warn",
            "You were added to the input group after this session started.",
            RELOGIN,
        )
    if state in ("absent", "missing"):
        return _check(
            "input",
            label,
            "fail",
            "You aren't in the input group, so remapping can't read your keyboards, mice and"
            " controllers.",
            "Add yourself to it, then log out and back in. The input group can read every"
            " keyboard, so only add accounts you trust.",
            "sudo gpasswd -a $USER input",
        )
    return _check(
        "input",
        label,
        "warn",
        f"Remapping can read {len(readable)} of {len(nodes)} input devices.",
        "Check that /dev/input/event* belong to the input group.",
    )


def uinput_check():
    label = "Sending remapped input (/dev/uinput)"
    path = Path("/dev/uinput")
    if not path.exists():
        return _check(
            "uinput",
            label,
            "fail",
            "The uinput module isn't loaded, so remapping can't send keys or controller input.",
            "Load it now and at every boot.",
            "echo uinput | sudo tee /etc/modules-load.d/razerctrl-uinput.conf"
            " && sudo modprobe uinput",
        )
    if os.access(path, os.R_OK | os.W_OK):
        return _check("uinput", label, "ok", "Remapping can send keys, mouse and controller input.")
    try:
        input_gid = grp.getgrnam("input").gr_gid
    except KeyError:
        input_gid = None
    st = path.stat()
    if st.st_gid != input_gid or st.st_mode & 0o060 != 0o060:
        return _check(
            "uinput",
            label,
            "fail",
            "/dev/uinput isn't open to the input group, so remapping can't send keys or"
            " controller input.",
            "Let the input group use it. You also need to be in that group.",
            UINPUT_RULE_COMMAND,
        )
    if _group_state("input") == "pending":
        return _check(
            "uinput",
            label,
            "warn",
            "You were added to the input group after this session started.",
            RELOGIN,
        )
    return _check(
        "uinput",
        label,
        "fail",
        "You aren't in the input group, so remapping can't send keys or controller input.",
        "Add yourself to it, then log out and back in.",
        "sudo gpasswd -a $USER input",
    )


def _hidraw_nodes(vendor, product):
    """The /dev/hidraw* nodes of a HID device, one per interface."""
    nodes = []
    try:
        entries = list(Path("/sys/bus/hid/devices").iterdir())
    except OSError:
        return nodes
    for entry in entries:
        parts = entry.name.split(":")  # "0003:258A:010C.0002"
        if len(parts) != 3 or (parts[1].upper(), parts[2].split(".")[0].upper()) != (
            vendor,
            product,
        ):
            continue
        try:
            nodes += [Path("/dev") / node.name for node in (entry / "hidraw").iterdir()]
        except OSError:
            pass
    return sorted(nodes)


def _hidraw_check(id_, label, nodes, what, root_only, rule_command):
    """Whether the app can open a device's raw HID nodes: `what` names its lighting ("your
    Redragon K587 PRO's lighting"), `root_only` says what a root-only node means."""
    if all(os.access(node, os.R_OK | os.W_OK) for node in nodes):
        return _check(id_, label, "ok", f"The Ctrl app can reach {what}.")
    try:
        input_gid = grp.getgrnam("input").gr_gid
    except KeyError:
        input_gid = None
    if any(n.stat().st_gid != input_gid or n.stat().st_mode & 0o060 != 0o060 for n in nodes):
        return _check(
            id_,
            label,
            "warn",
            root_only,
            "Let the input group use it. You also need to be in that group.",
            rule_command,
        )
    if _group_state("input") == "pending":
        return _check(
            id_,
            label,
            "warn",
            "You were added to the input group after this session started.",
            RELOGIN,
        )
    return _check(
        id_,
        label,
        "warn",
        f"You aren't in the input group, so the Ctrl app can't set {what}.",
        "Add yourself to it, then log out and back in.",
        "sudo gpasswd -a $USER input",
    )


def keyboard_lighting_check():
    """Whether the app can reach the lighting of a plugged-in keyboard it drives over raw HID.
    Shown only while one is plugged in by cable."""
    for vendor, product, name in HIDRAW_KEYBOARDS:
        nodes = _hidraw_nodes(vendor, product)
        if nodes:
            return _hidraw_check(
                "hidraw",
                "Keyboard lighting (/dev/hidraw)",
                nodes,
                f"your {name}'s lighting",
                f"Your {name}'s lighting connection is root-only, so the Ctrl app can't set its"
                " lighting. The keyboard itself works.",
                HIDRAW_RULE_COMMAND,
            )
    return None


def case_lighting_check():
    """Whether the app can reach an Alienware desktop's case lighting controller. Shown only on
    a computer that has one."""
    vendor, product, name = ALIENWARE_LIGHTING
    nodes = _hidraw_nodes(vendor, product)
    if not nodes:
        return None
    return _hidraw_check(
        "case-lighting",
        "Case lighting (/dev/hidraw)",
        nodes,
        f"your {name}'s case lighting",
        f"Your {name}'s lighting controller is root-only, so the Ctrl app can't set the case"
        " lights.",
        ALIENWARE_RULE_COMMAND,
    )


def thermal_mode_check(sys_root="/sys"):
    """Whether the app can change an Alienware's thermal mode (thermal_modes.py). Shown only on an
    Alienware whose firmware has the interface for it."""
    root = Path(sys_root)
    label = "Thermal mode"
    try:
        profiles = sorted((root / "class" / "platform-profile").iterdir())
    except OSError:
        profiles = []
    alienware = [d for d in profiles if _read(d / "name").strip() == "alienware-wmi"]
    if alienware:
        node = alienware[0] / "profile"
        if os.access(node, os.W_OK):
            return _check(
                "thermal-mode",
                label,
                "ok",
                "The Ctrl app can change your Alienware's thermal mode.",
            )
        try:
            input_gid = grp.getgrnam("input").gr_gid
            opened = node.stat().st_gid == input_gid and node.stat().st_mode & 0o020
        except (KeyError, OSError):
            opened = False
        if opened and _group_state("input") == "pending":
            return _check(
                "thermal-mode",
                label,
                "warn",
                "You were added to the input group after this session started.",
                RELOGIN,
            )
        if opened:
            return _check(
                "thermal-mode",
                label,
                "warn",
                "You aren't in the input group, so the Ctrl app can't change your Alienware's"
                " thermal mode.",
                "Add yourself to it, then log out and back in.",
                "sudo gpasswd -a $USER input",
            )
        return _check(
            "thermal-mode",
            label,
            "warn",
            "Your Alienware's thermal mode is root-only, so the Ctrl app can't change it.",
            "Let the input group change it. You also need to be in that group.",
            THERMAL_RULE_COMMAND,
        )
    try:
        wmax = any(
            d.name.startswith(ALIENWARE_WMAX) for d in (root / "bus" / "wmi" / "devices").iterdir()
        )
    except OSError:
        wmax = False
    if not wmax:
        return None
    return _check(
        "thermal-mode",
        label,
        "info",
        "Your Alienware's driver doesn't offer its thermal modes (Quiet, Balanced…) and fan speeds"
        " on this model. Asking it to anyway works on the Aurora R10; if no modes appear, delete"
        " /etc/modprobe.d/alienware-wmi.conf again.",
        "Ask for them now and every time the computer starts:",
        THERMAL_MODULE_COMMAND
        + " && sudo modprobe -r alienware_wmi && sudo modprobe alienware_wmi",
    )


def _usb_present(vendor, products):
    """Whether a USB device with this vendor and one of these product IDs is plugged in."""
    try:
        entries = list(Path("/sys/bus/usb/devices").iterdir())
    except OSError:
        return False
    for entry in entries:
        ids = (
            _read(entry / "idVendor").strip().lower(),
            _read(entry / "idProduct").strip().lower(),
        )
        if ids[0] == vendor and ids[1] in products:
            return True
    return False


def controller_lighting_check():
    """Whether the app can save a GameSir T4 Kaleid's lighting: a udev rule opens its app mode
    to the input group, which you're in. Shown only while one is plugged in."""
    vendor, products, name = GAMESIR
    if not _usb_present(vendor, products):
        return None
    id_, label = "controller-lighting", "Controller lighting (/dev/hidraw)"
    dirs = tuple(Path(d) for d in ("/etc", "/run", "/usr/lib", "/lib"))
    if not rule_installed(tuple(d / "udev" / "rules.d" for d in dirs)):
        return _check(
            id_,
            label,
            "warn",
            f"The connection your {name}'s lighting is set over is root-only, so the Ctrl app can't"
            " set its lights. The controller itself works.",
            "Let the input group use it. You also need to be in that group.",
            GAMESIR_RULE_COMMAND,
        )
    state = _group_state("input")
    if state == "pending":
        return _check(
            id_,
            label,
            "warn",
            "You were added to the input group after this session started.",
            RELOGIN,
        )
    if state != "active":
        return _check(
            id_,
            label,
            "warn",
            f"You aren't in the input group, so the Ctrl app can't set your {name}'s lighting.",
            "Add yourself to it, then log out and back in.",
            "sudo gpasswd -a $USER input",
        )
    return _check(id_, label, "ok", f"The Ctrl app can reach your {name}'s lighting.")


def controller_order_command(pads):
    """Opens the USB nodes of these controllers, by (vendor, product), to the input group."""
    rules = " ".join(
        f'\'SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", ATTR{{idVendor}}=="{vendor}",'
        f' ATTR{{idProduct}}=="{product}", GROUP="input", MODE="0664"\''
        for vendor, product in pads
    )
    return (
        f"printf '%s\\n' {rules}"
        " | sudo tee /etc/udev/rules.d/99-razerctrl-controllers.rules"
        " && sudo udevadm control --reload"
        " && sudo udevadm trigger --action=change --subsystem-match=usb"
    )


def controller_order_check():
    """Whether a remapped controller's copy can go ahead of the real one, which games that use
    only the first controller need (controller_order.py). Shown only while one that can is
    plugged in."""
    pads = controller_order.connected()
    if not pads:
        return None
    id_, label = "controller-order", "Remapped controllers in games"
    closed = [pad for pad in pads if not pad.movable()]
    names = _join(dict.fromkeys(pad.name for pad in closed or pads))
    if not closed:
        return _check(
            id_, label, "ok", f"While remapped, games get the copy of your {names} first."
        )
    ids = {pad.ids for pad in pads if all(re.fullmatch("[0-9a-f]{4}", i) for i in pad.ids)}
    return _check(
        id_,
        label,
        "info",
        f"While your {names} is remapped, games see two controllers, and the first is silent. A"
        " game that uses only the first won't respond. Without remapping it works as normal.",
        "To remap it in every game, let the input group reach it over USB, so the Ctrl app can put"
        " its copy first. You also need to be in that group.",
        controller_order_command(sorted(ids)),
    )


def steam_check():
    label = "Steam Input"
    if STEAM_PAD in _read("/proc/bus/input/devices"):
        return _check(
            "steam",
            label,
            "info",
            "Steam is presenting a controller to games (Steam Input). If a remapped controller"
            " acts twice in a game, turn Steam Input off for that game: Properties → Controller.",
        )
    return _check("steam", label, "ok", "Steam isn't adding a virtual controller.")


def drive_temps_check():
    """Whether SATA drives can report their temperature to the dashboard. Shown only on a
    computer with SATA drives (USB drives don't report one)."""
    block = Path("/sys/block")
    try:
        names = sorted(d.name for d in block.iterdir() if re.match(r"sd[a-z]+$", d.name))
    except OSError:
        names = []
    sata = [
        n
        for n in names
        if "/usb" not in os.path.realpath(block / n)
        and _read(block / n / "size").strip() not in ("", "0")
    ]
    if not sata:
        return None
    label = "Drive temperatures"
    drives = "Your SATA drive" if len(sata) == 1 else f"Your {len(sata)} SATA drives"
    if Path("/sys/module/drivetemp").exists():
        return _check("drive-temps", label, "ok", f"{drives} report their temperature.")
    return _check(
        "drive-temps",
        label,
        "info",
        f"{drives} can't show their temperature on the dashboard until the kernel's drivetemp"
        " module is loaded. NVMe drives report theirs without it.",
        "Load it now and every time the computer starts:",
        DRIVETEMP_COMMAND,
    )


# --- Running as a service --------------------------------------------------------------------


def _unit_folder(unit):
    """The folder a razerctrl-backend unit runs the app from (its WorkingDirectory)."""
    for line in unit.splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "WorkingDirectory":
            return value.strip().strip('"').replace("%%", "%")
    return None


def service_check():
    label = "Ctrl app service"
    command = f"cd {shlex.quote(APP_DIR)} && npm run service"
    if not Path("/run/systemd/system").exists():
        return _check(
            "service",
            label,
            "info",
            "This system doesn't use systemd, so the Ctrl app can't run as a service here. It runs"
            " while `npm start` does; your desktop's autostart settings can start that when you"
            " log in.",
        )
    # A service's processes sit in a control group named after it.
    as_service = any(
        line.rstrip().endswith("/" + SERVICE) for line in _read("/proc/self/cgroup").splitlines()
    )
    units = Path(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"))
    units = units / "systemd" / "user"
    unit = _read(units / SERVICE)
    enabled = (units / "default.target.wants" / SERVICE).exists()
    folder = _unit_folder(unit)
    if folder and os.path.realpath(folder) != os.path.realpath(APP_DIR):
        return _check(
            "service",
            label,
            "warn",
            f"The `razerctrl-backend` service runs the copy of the Ctrl app in {folder}, not this"
            f" one in {APP_DIR}.",
            "Point the service at this folder; it restarts with this copy:",
            command,
        )
    if as_service and enabled:
        return _check(
            "service",
            label,
            "ok",
            "The Ctrl app runs as the `razerctrl-backend` service: it starts when you log in and"
            " keeps running with this window closed.",
        )
    if as_service:
        return _check(
            "service",
            label,
            "warn",
            "The Ctrl app runs as the `razerctrl-backend` service, but the service doesn't start"
            " when you log in.",
            "Have it start when you log in:",
            "systemctl --user enable razerctrl-backend",
        )
    if unit and enabled:
        return _check(
            "service",
            label,
            "info",
            "This copy of the Ctrl app runs from a terminal (`npm run dev` or `npm start`). The"
            " `razerctrl-backend` service is installed too, and starts the Ctrl app when you log"
            " in.",
        )
    return _check(
        "service",
        label,
        "info",
        "The Ctrl app runs from a terminal (`npm run dev` or `npm start`), so it stops when that"
        " does, and so do your bindings.",
        "Run it as a service instead: it starts when you log in and keeps running without a"
        " terminal. No sudo needed.",
        command,
    )


def run_checks(mode, forced_mock, daemon_running, daemon_version):
    checks = (
        (
            "openrazer",
            "OpenRazer daemon",
            lambda: daemon_check(mode, forced_mock, daemon_running, daemon_version),
        ),
        ("drivers", "Razer drivers", driver_check),
        ("razer-group", "OpenRazer access", group_check),
        ("input", "Reading keyboards and controllers", input_check),
        ("uinput", "Sending remapped input (/dev/uinput)", uinput_check),
        ("hidraw", "Keyboard lighting (/dev/hidraw)", keyboard_lighting_check),
        ("case-lighting", "Case lighting (/dev/hidraw)", case_lighting_check),
        ("thermal-mode", "Thermal mode", thermal_mode_check),
        ("controller-lighting", "Controller lighting (/dev/hidraw)", controller_lighting_check),
        ("controller-order", "Remapped controllers in games", controller_order_check),
        ("steam", "Steam Input", steam_check),
        ("drive-temps", "Drive temperatures", drive_temps_check),
        ("service", "Ctrl app service", service_check),
    )
    results = []
    for id_, label, run in checks:
        try:
            result = run()
        except Exception as e:  # one broken check shouldn't hide the others
            logger.exception("Setup check %s failed", id_)
            result = _check(id_, label, "warn", f"Couldn't check this: {e}")
        if result:
            results.append(result)
    return results
