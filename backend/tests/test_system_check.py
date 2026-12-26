"""The System page's setup checks, against a made-up system folder."""

import os
import pathlib
import shlex
import types

import pytest

from backend.src import system_check as sc

ARCH = 'ID=cachyos\nID_LIKE="arch"\n'
UBUNTU = "ID=ubuntu\nID_LIKE=debian\n"
RULES = 'SUBSYSTEMS=="usb", ATTRS{idVendor}=="1532", GROUP="plugdev"\n'
ALIAS = (
    "alias hid:b0003g*v00001532p0000022B razerkbd\nalias hid:b0003g*v00001532p000000AA razermouse\n"
)


@pytest.fixture
def system(tmp_path, monkeypatch):
    """write(path, text): put a file in the fake system; every check reads from there."""
    real = pathlib.Path

    def rooted(path):
        path = str(path)
        return real(path) if path.startswith(str(tmp_path)) else tmp_path / path.lstrip("/")

    monkeypatch.setattr(sc, "Path", rooted)
    monkeypatch.setattr(sc, "RAZER_RULES", (tmp_path / "etc/udev/rules.d/99-razer.rules",))
    monkeypatch.setattr(sc, "SECURE_BOOT", tmp_path / "efivars/SecureBoot")
    monkeypatch.setattr(sc.os, "uname", lambda: types.SimpleNamespace(release="6.9.1-test"))

    def write(path, text=""):
        target = tmp_path / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            target.write_bytes(text)
        else:
            target.write_text(text)
        return target

    write.root = tmp_path
    return write


def hid_device(system, name, product, driver):
    """A Razer HID interface in /sys/bus/hid/devices, bound to `driver` (or none)."""
    entry = system(
        f"/sys/bus/hid/devices/0003:1532:{product.upper()}.0001/uevent", f"HID_NAME={name}\n"
    )
    if driver:
        target = system.root / "sys/bus/hid/drivers" / driver
        target.mkdir(parents=True, exist_ok=True)
        (entry.parent / "driver").symlink_to(target)


# ---- OpenRazer daemon ------------------------------------------------------------------------


def test_daemon_check(system):
    system("/etc/os-release", ARCH)
    assert sc.daemon_check("mock", True, False, None)["status"] == "warn"
    missing = sc.daemon_check("mock", False, False, None)
    assert missing["status"] == "fail" and missing["command"].startswith("sudo pacman -S")
    stopped = sc.daemon_check("openrazer", False, False, None)
    assert stopped["status"] == "fail"
    assert stopped["command"] == "systemctl --user enable --now openrazer-daemon"
    running = sc.daemon_check("openrazer", False, True, "3.10.1")
    assert running["status"] == "ok" and "3.10.1" in running["detail"]


@pytest.mark.parametrize(
    "os_release, starts",
    [
        (ARCH, "sudo pacman -S"),
        (UBUNTU, "sudo add-apt-repository ppa:openrazer/stable"),
        ("ID=debian\n", "sudo apt install openrazer-meta"),
        ("ID=gentoo\n", None),
    ],
)
def test_install_command_per_distribution(system, os_release, starts):
    system("/etc/os-release", os_release)
    command = sc._openrazer_install_command()
    assert command == starts if starts is None else command.startswith(starts)


# ---- kernel drivers --------------------------------------------------------------------------


def test_drivers_not_installed(system):
    system("/etc/os-release", ARCH)
    check = sc.driver_check()
    assert check["status"] == "fail" and check["command"].startswith("sudo pacman -S")


def test_drivers_not_built_for_this_kernel(system):
    system("/etc/os-release", ARCH)
    system("/etc/udev/rules.d/99-razer.rules", RULES)
    system("/usr/lib/modules/6.9.1-test/pkgbase", "linux-cachyos\n")
    check = sc.driver_check()
    assert check["status"] == "fail" and "6.9.1-test" in check["detail"]
    assert (
        check["command"] == "sudo pacman -S --needed linux-cachyos-headers && sudo dkms autoinstall"
    )


def drivers_installed(system):
    system("/etc/udev/rules.d/99-razer.rules", RULES)
    system("/lib/modules/6.9.1-test/modules.alias", ALIAS)


def test_drivers_not_loaded_with_secure_boot(system):
    drivers_installed(system)
    system("/proc/modules", "snd_hda_intel 1 0 - Live 0x0\n")
    system("/efivars/SecureBoot", b"\x06\x00\x00\x00\x01")
    hid_device(system, "Razer Razer Tartarus V2", "022b", "hid-generic")
    check = sc.driver_check()
    assert check["status"] == "fail"
    assert "Razer Tartarus V2 (1532:022b)" in check["detail"] and "Secure Boot" in check["detail"]
    assert check["command"].startswith("sudo modprobe -a razerkbd")


def test_drivers_loaded_but_not_handling_a_device(system):
    drivers_installed(system)
    system("/proc/modules", "razerkbd 1 0 - Live 0x0\n")
    hid_device(system, "Razer Tartarus V2", "022b", "hid-generic")
    assert sc.driver_check()["status"] == "warn"


def test_drivers_handling_devices(system):
    drivers_installed(system)
    system("/proc/modules", "razerkbd 1 0 - Live 0x0\n")
    hid_device(system, "Razer Razer Tartarus V2", "022b", "razerkbd")
    check = sc.driver_check()
    assert check == sc._check(
        "drivers", "Razer drivers", "ok", "Handling Razer Tartarus V2 (1532:022b)."
    )
    hid_device(system, "Razer Something New", "0fff", "hid-generic")
    check = sc.driver_check()
    assert check["status"] == "info" and "Razer Something New (1532:0fff) isn't supported" in (
        check["detail"]
    )


@pytest.mark.parametrize(
    "release, flavour",
    [
        ("7.3.8-1-cachyos", "cachyos"),
        ("7.3.9-1-cachyos-bore", "cachyos-bore"),
        ("6.8.0-45-generic", "generic"),
        ("6.10.6-200.fc40.x86_64", "fc40.x86_64"),
    ],
)
def test_kernel_flavours(release, flavour):
    assert sc._flavour(release) == flavour


def kernel_updated(system, new_kernel_has_drivers=True):
    """The running kernel (6.9.1-test) was updated: its module folder is gone. Installed now:
    its update 6.9.2-test, and a newer kernel of another flavour, both with the drivers."""
    system("/etc/os-release", ARCH)
    system("/etc/udev/rules.d/99-razer.rules", RULES)
    system("/usr/lib/modules/6.9.2-test/pkgbase", "linux-test\n")
    system("/lib/modules/6.10.0-1-other/modules.alias", ALIAS)
    if new_kernel_has_drivers:
        system("/lib/modules/6.9.2-test/modules.alias", ALIAS)
    # Razer's USB sound card, which OpenRazer doesn't drive whatever the kernel.
    hid_device(system, "Conexant CONEXANT USB AUDIO", "0529", "hid-generic")


def test_a_kernel_update_waiting_for_a_restart(system):
    """The update removed the running kernel's drivers from disk; those loaded keep working."""
    kernel_updated(system)
    system("/proc/modules", "razerkbd 1 0 - Live 0x0\n")
    hid_device(system, "Razer Razer Tartarus V2", "022b", "razerkbd")
    check = sc.driver_check()
    assert check == sc._check(
        "drivers",
        "Razer drivers",
        "info",
        "A kernel update removed the running kernel's (6.9.1-test) drivers from disk. The Razer"
        " drivers loaded before that keep working, and they're already built for the new kernel"
        " (6.9.2-test).",
        "Restart the computer when it suits you, to start 6.9.2-test.",
    )


def test_a_kernel_update_with_no_razer_device_plugged_in(system):
    kernel_updated(system)
    check = sc.driver_check()
    assert check["status"] == "info" and check["command"] is None
    assert "No Razer devices need the drivers now" in check["detail"]


def test_a_kernel_update_keeps_a_new_device_from_working(system):
    """Plugged in after the update, a device's driver can't be loaded from disk."""
    kernel_updated(system)
    hid_device(system, "Razer Razer Tartarus V2", "022b", "hid-generic")
    check = sc.driver_check()
    assert check["status"] == "fail" and check["command"] is None
    assert "Razer Tartarus V2 (1532:022b) can't be controlled" in check["detail"]
    assert "CONEXANT" not in check["detail"]
    assert check["fix"] == "Restart the computer to start 6.9.2-test."


@pytest.mark.parametrize("loaded, status", [(True, "warn"), (False, "fail")])
def test_a_kernel_update_without_the_drivers(system, loaded, status):
    kernel_updated(system, new_kernel_has_drivers=False)
    system("/proc/modules", "razerkbd 1 0 - Live 0x0\n" if loaded else "")
    check = sc.driver_check()
    assert check["status"] == status
    assert "aren't built for the new kernel (6.9.2-test)" in check["detail"]
    assert ("keep working until then" in check["detail"]) == loaded
    assert check["command"] == "sudo pacman -S --needed linux-test-headers && sudo dkms autoinstall"


def test_no_module_folder_and_no_other_kernel(system):
    system("/etc/udev/rules.d/99-razer.rules", RULES)
    check = sc.driver_check()
    assert check["status"] == "fail"
    assert "aren't built for the running kernel (6.9.1-test)" in check["detail"]


# ---- groups and device access ----------------------------------------------------------------


@pytest.mark.parametrize(
    "state, status, command",
    [
        ("active", "ok", None),
        ("pending", "warn", None),
        ("absent", "fail", "sudo gpasswd -a $USER plugdev"),
        ("missing", "fail", "sudo groupadd --system plugdev && sudo gpasswd -a $USER plugdev"),
    ],
)
def test_group_check(system, monkeypatch, state, status, command):
    system("/etc/udev/rules.d/99-razer.rules", RULES)
    monkeypatch.setattr(sc, "_group_state", lambda name: state)
    check = sc.group_check()
    assert check["status"] == status and check["command"] == command
    assert check["label"] == "OpenRazer access (plugdev group)"


def test_group_check_without_openrazer(system):
    assert sc.group_check() is None  # the driver check reports it


@pytest.mark.parametrize(
    "readable, state, status",
    [(3, "active", "ok"), (0, "absent", "fail"), (0, "pending", "warn"), (2, "active", "warn")],
)
def test_input_check(system, monkeypatch, readable, state, status):
    nodes = [system(f"/dev/input/event{i}") for i in range(3)]
    allowed = {str(p) for p in nodes[:readable]}
    monkeypatch.setattr(sc.os, "access", lambda path, mode: str(path) in allowed)
    monkeypatch.setattr(sc, "_group_state", lambda name: state)
    check = sc.input_check()
    assert check["status"] == status
    if status == "warn" and state == "active":
        assert "2 of 3" in check["detail"]


def test_uinput_check(system, monkeypatch):
    missing = sc.uinput_check()
    assert missing["status"] == "fail" and "modprobe uinput" in missing["command"]

    node = system("/dev/uinput")
    monkeypatch.setattr(sc.os, "access", lambda path, mode: True)
    assert sc.uinput_check()["status"] == "ok"

    monkeypatch.setattr(sc.os, "access", lambda path, mode: False)
    monkeypatch.setattr(sc.grp, "getgrnam", lambda name: types.SimpleNamespace(gr_gid=os.getgid()))
    node.chmod(0o600)  # not open to the group
    assert sc.uinput_check()["command"] == sc.UINPUT_RULE_COMMAND

    node.chmod(0o660)  # open to it, but this session isn't in it yet
    monkeypatch.setattr(sc, "_group_state", lambda name: "pending")
    assert sc.uinput_check()["status"] == "warn"
    monkeypatch.setattr(sc, "_group_state", lambda name: "absent")
    assert sc.uinput_check()["command"] == "sudo gpasswd -a $USER input"


def test_keyboard_lighting_check(system, monkeypatch):
    assert sc.keyboard_lighting_check() is None  # no such keyboard plugged in

    system("/sys/bus/hid/devices/0003:258A:010C.0001/hidraw/hidraw0/uevent")
    system("/sys/bus/hid/devices/0003:258A:010C.0002/hidraw/hidraw1/uevent")
    system("/sys/bus/hid/devices/0003:1532:00AA.0003/hidraw/hidraw4/uevent")
    nodes = [system("/dev/hidraw0"), system("/dev/hidraw1"), system("/dev/hidraw4")]
    asked = []
    monkeypatch.setattr(sc.os, "access", lambda path, mode: asked.append(path.name) or True)
    assert sc.keyboard_lighting_check()["status"] == "ok"
    assert asked == ["hidraw0", "hidraw1"]  # only the keyboard's own nodes

    monkeypatch.setattr(sc.os, "access", lambda path, mode: False)
    monkeypatch.setattr(sc.grp, "getgrnam", lambda name: types.SimpleNamespace(gr_gid=os.getgid()))
    for node in nodes:
        node.chmod(0o600)  # root-only
    missing = sc.keyboard_lighting_check()
    assert missing["status"] == "warn" and missing["command"] == sc.HIDRAW_RULE_COMMAND
    assert "Redragon K587 PRO" in missing["detail"]

    for node in nodes:
        node.chmod(0o660)  # open to the group, but this session isn't in it yet
    monkeypatch.setattr(sc, "_group_state", lambda name: "pending")
    assert sc.keyboard_lighting_check()["fix"] == sc.RELOGIN
    monkeypatch.setattr(sc, "_group_state", lambda name: "absent")
    assert sc.keyboard_lighting_check()["command"] == "sudo gpasswd -a $USER input"


def test_case_lighting_check(system, monkeypatch):
    assert sc.case_lighting_check() is None  # not an Alienware desktop

    system("/sys/bus/hid/devices/0003:187C:0550.000C/hidraw/hidraw11/uevent")
    system("/sys/bus/hid/devices/0003:258A:010C.0001/hidraw/hidraw0/uevent")
    nodes = [system("/dev/hidraw11"), system("/dev/hidraw0")]
    asked = []
    monkeypatch.setattr(sc.os, "access", lambda path, mode: asked.append(path.name) or True)
    ok = sc.case_lighting_check()
    assert ok["status"] == "ok" and ok["id"] == "case-lighting"
    assert asked == ["hidraw11"]  # only the lighting controller's node

    monkeypatch.setattr(sc.os, "access", lambda path, mode: False)
    monkeypatch.setattr(sc.grp, "getgrnam", lambda name: types.SimpleNamespace(gr_gid=os.getgid()))
    nodes[0].chmod(0o600)  # root-only
    missing = sc.case_lighting_check()
    assert missing["status"] == "warn" and missing["command"] == sc.ALIENWARE_RULE_COMMAND
    assert "99-razerctrl-alienware.rules" in missing["command"] and "Alienware" in missing["detail"]

    nodes[0].chmod(0o660)  # open to the group, but this session isn't in it yet
    monkeypatch.setattr(sc, "_group_state", lambda name: "pending")
    assert sc.case_lighting_check()["fix"] == sc.RELOGIN


def test_controller_lighting_check(system, monkeypatch):
    assert sc.controller_lighting_check() is None  # no GameSir plugged in

    system("/sys/bus/usb/devices/1-10/idVendor", "1532\n")
    system("/sys/bus/usb/devices/1-10/idProduct", "00aa\n")
    system("/sys/bus/usb/devices/1-13/idVendor", "3537\n")
    system("/sys/bus/usb/devices/1-13/idProduct", "1004\n")
    system("/usr/lib/udev/rules.d/60-other.rules", 'ATTRS{idVendor}=="3537", MODE="0660"\n')
    missing = sc.controller_lighting_check()
    assert missing["status"] == "warn" and missing["id"] == "controller-lighting"
    assert missing["command"] == sc.GAMESIR_RULE_COMMAND
    assert "99-razerctrl-gamesir.rules" in missing["command"] and "9129" in missing["command"]

    system("/etc/udev/rules.d/99-razerctrl-gamesir.rules", sc.GAMESIR_RULE_COMMAND.split("'")[1])
    monkeypatch.setattr(sc, "_group_state", lambda name: "active")
    assert sc.controller_lighting_check()["status"] == "ok"
    monkeypatch.setattr(sc, "_group_state", lambda name: "pending")
    assert sc.controller_lighting_check()["fix"] == sc.RELOGIN
    monkeypatch.setattr(sc, "_group_state", lambda name: "absent")
    assert "gpasswd" in sc.controller_lighting_check()["command"]

    # In its app mode, while its lighting is saved, it's still the controller.
    system("/sys/bus/usb/devices/1-13/idProduct", "9129\n")
    assert sc.controller_lighting_check() is not None


def test_controller_order_check(monkeypatch):
    pads = []
    monkeypatch.setattr(sc.controller_order, "connected", lambda: pads)
    assert sc.controller_order_check() is None  # no controller it could be done for

    def pad(vendor, product, name, movable):
        return types.SimpleNamespace(ids=(vendor, product), name=name, movable=lambda: movable)

    pads[:] = [pad("3537", "1004", "GameSir T4 Kaleid", True)]
    assert sc.controller_order_check()["status"] == "ok"
    pads[:] += [pad("045e", "028e", "Xbox 360 pad", False), pad('"; rm', "028e", "Odd one", False)]
    closed = sc.controller_order_check()
    assert closed["status"] == "info"  # nothing is wrong until it's remapped
    assert "Xbox 360 pad and Odd one" in closed["detail"] and "GameSir" not in closed["detail"]
    # The file is written whole, so it keeps the controllers that are open already. IDs that
    # aren't IDs never reach the command.
    words = shlex.split(closed["command"])
    assert words[:2] == ["printf", "%s\\n"] and "rm" not in closed["command"]
    assert words[2:4] == [
        f'SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", ATTR{{idVendor}}=="{vendor}",'
        f' ATTR{{idProduct}}=="{product}", GROUP="input", MODE="0664"'
        for vendor, product in (("045e", "028e"), ("3537", "1004"))
    ]
    assert words[4:7] == ["|", "sudo", "tee"]


def test_steam_check(system):
    system("/proc/bus/input/devices", "I: Bus=0003 Vendor=046d Product=c52b Version=0111\n")
    assert sc.steam_check()["status"] == "ok"
    system("/proc/bus/input/devices", "I: Bus=0003 Vendor=28de Product=11ff Version=0001\n")
    assert sc.steam_check()["status"] == "info"


def test_drive_temps_check(system):
    assert sc.drive_temps_check() is None  # no SATA drives
    system("/sys/block/nvme0n1/size", "100\n")
    usb = system("/sys/devices/usb2/2-3/host8/block/sdd/size", "100\n").parent
    (system.root / "sys/block/sdd").symlink_to(usb)
    assert sc.drive_temps_check() is None  # a USB stick doesn't report one anyway

    system("/sys/block/sda/size", "100\n")
    system("/sys/block/sdb/size", "100\n")
    system("/sys/block/sdc/size", "0\n")  # an empty card reader
    missing = sc.drive_temps_check()
    assert missing["status"] == "info" and missing["id"] == "drive-temps"
    assert missing["detail"].startswith("Your 2 SATA drives")
    assert missing["command"] == sc.DRIVETEMP_COMMAND
    assert "/etc/modules-load.d/drivetemp.conf" in missing["command"]

    system("/sys/module/drivetemp/refcnt", "0\n")
    assert sc.drive_temps_check()["status"] == "ok"


def test_a_broken_check_does_not_hide_the_others(system, monkeypatch):
    def broken():
        raise RuntimeError("boom")

    monkeypatch.setattr(sc, "driver_check", broken)
    checks = {c["id"]: c for c in sc.run_checks("mock", True, False, None)}
    assert checks["drivers"]["status"] == "warn" and "boom" in checks["drivers"]["detail"]
    assert {"openrazer", "input", "uinput", "steam", "service"} <= set(checks)


# ---- Running as a service --------------------------------------------------------------------

UNITS = "/home/me/.config/systemd/user"
TERMINAL = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/app-konsole-1234.scope\n"
SERVICE = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/razerctrl-backend.service\n"


def test_service_check(system, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", "/home/me/.config")
    install = f"cd {shlex.quote(sc.APP_DIR)} && npm run service"

    assert "doesn't use systemd" in sc.service_check()["detail"]
    system("/run/systemd/system/.keep")

    # Run from a terminal: offers the service.
    system("/proc/self/cgroup", TERMINAL)
    check = sc.service_check()
    assert (check["status"], check["command"]) == ("info", install)
    assert "runs from a terminal" in check["detail"]

    # The service is installed, but this copy runs from a terminal.
    system(f"{UNITS}/razerctrl-backend.service", f"[Service]\nWorkingDirectory={sc.APP_DIR}\n")
    wants = system(f"{UNITS}/default.target.wants/razerctrl-backend.service")
    check = sc.service_check()
    assert (check["status"], check["command"]) == ("info", None)
    assert "installed too" in check["detail"]

    # Running as the service.
    system("/proc/self/cgroup", SERVICE)
    assert sc.service_check()["status"] == "ok"

    # Running as the service, which doesn't start at login.
    wants.unlink()
    check = sc.service_check()
    assert (check["status"], check["command"]) == (
        "warn",
        "systemctl --user enable razerctrl-backend",
    )

    # The service runs another copy of the app.
    system(f"{UNITS}/razerctrl-backend.service", "WorkingDirectory=/srv/old copy 100%%/RazerCtrl\n")
    check = sc.service_check()
    assert (check["status"], check["command"]) == ("warn", install)
    assert "/srv/old copy 100%/RazerCtrl" in check["detail"]
