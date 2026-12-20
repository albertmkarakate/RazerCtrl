"""Dashboard readings from made-up /sys and /proc trees."""

import types

import pytest

from backend.src.system_stats import SystemStats

PROC = {
    "proc/stat": "cpu  100 0 100 800 0 0 0 0 0 0\n",
    "proc/cpuinfo": "model name\t: Intel(R) Core(TM) i7-1165G7 CPU @ 2.80GHz\n",
    "proc/meminfo": "MemTotal:       16000000 kB\nMemFree: 1 kB\nMemAvailable:    4000000 kB\n",
    "etc/os-release": 'NAME="Fedora"\nPRETTY_NAME="Fedora Linux 41 (Workstation Edition)"\n',
}


@pytest.fixture
def machine(tmp_path):
    def make(files):
        for path, text in files.items():
            target = tmp_path / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        stats = SystemStats(
            tmp_path / "sys",
            tmp_path / "proc",
            tmp_path / "etc",
            tmp_path / "dev",
            tmp_path / "udev",
        )
        # Pretend power-profiles-daemon and nvidia-smi aren't there.
        stats._cached["power_profile"] = (1e18, None)
        stats._cached["nvidia"] = (1e18, [])
        return stats

    return make


def test_intel_laptop(machine, tmp_path):
    stats = machine(
        {
            **PROC,
            "sys/class/hwmon/hwmon0/name": "coretemp\n",
            "sys/class/hwmon/hwmon0/temp1_input": "55000\n",
            "sys/class/hwmon/hwmon0/temp1_label": "Package id 0\n",
            "sys/class/hwmon/hwmon0/temp2_input": "61000\n",
            "sys/class/hwmon/hwmon0/temp2_label": "Core 0\n",
            "sys/class/hwmon/hwmon1/name": "thinkpad\n",
            "sys/class/hwmon/hwmon1/fan1_input": "2100\n",
            "sys/class/hwmon/hwmon2/name": "acpitz\n",
            "sys/class/hwmon/hwmon2/temp1_input": "-273000\n",
            "sys/firmware/acpi/platform_profile": "low-power\n",
            "sys/firmware/acpi/platform_profile_choices": "low-power balanced performance\n",
            "sys/class/power_supply/BAT0/type": "Battery\n",
            "sys/class/power_supply/BAT0/capacity": "54\n",
            "sys/class/power_supply/BAT0/status": "Discharging\n",
            "sys/class/power_supply/AC/type": "Mains\n",
            "sys/class/power_supply/AC/online": "0\n",
            "sys/class/power_supply/hidpp_battery_0/type": "Battery\n",
            "sys/class/power_supply/hidpp_battery_0/scope": "Device\n",
            "sys/class/power_supply/hidpp_battery_0/capacity": "90\n",
        }
    )
    snap = stats.snapshot()
    assert snap["cpu"]["temp"] == 55.0 and snap["cpu"]["sensor"] == "Package id 0"
    assert snap["cpu"]["model"] == "Intel Core i7-1165G7 @ 2.80GHz"
    assert snap["gpus"] == [] and snap["drives"] == []
    assert snap["fans"] == [{"label": "thinkpad fan1", "rpm": 2100}]
    assert snap["memory"] == {
        "total": 16000000 * 1024,
        "used": 12000000 * 1024,
        "swap_total": 0,
        "swap_used": 0,
    }
    power = snap["power"]
    assert power["profile"] == "low-power" and power["source"] == "firmware"
    # The laptop's own battery, not the wireless mouse's.
    assert power["battery"] == {"percent": 54, "status": "Discharging"}
    assert power["plugged_in"] is False
    assert stats.info()["os"] == "Fedora Linux 41 (Workstation Edition)"

    (tmp_path / "proc/stat").write_text("cpu  200 0 200 900 0 0 0 0 0 0\n")
    assert stats.snapshot()["cpu"]["load"] == pytest.approx(66.7, abs=0.1)


def test_settings_folder(machine, monkeypatch, tmp_path):
    stats = machine({})
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert stats.info()["config_dir"] == "~/.config/razerctrl"
    monkeypatch.setenv("XDG_CONFIG_HOME", "/srv/settings")
    assert stats.info()["config_dir"] == "/srv/settings/razerctrl"


def test_amd_desktop(machine):
    snap = machine(
        {
            **PROC,
            "sys/class/hwmon/hwmon0/name": "k10temp\n",
            "sys/class/hwmon/hwmon0/temp1_input": "62600\n",
            "sys/class/hwmon/hwmon0/temp1_label": "Tctl\n",
            "sys/class/hwmon/hwmon1/name": "amdgpu\n",
            "sys/class/hwmon/hwmon1/temp1_input": "49000\n",
            "sys/class/hwmon/hwmon1/temp1_label": "edge\n",
            "sys/class/hwmon/hwmon1/temp2_input": "51000\n",
            "sys/class/hwmon/hwmon1/temp2_label": "junction\n",
            "sys/class/hwmon/hwmon1/fan1_input": "950\n",
            "sys/class/hwmon/hwmon1/power1_average": "30000000\n",
            "sys/class/hwmon/hwmon1/power1_cap": "186000000\n",
            "sys/class/hwmon/hwmon1/pwm1": "51\n",
            "sys/class/hwmon/hwmon1/freq1_input": "2450000000\n",
            "sys/class/hwmon/hwmon1/freq1_label": "sclk\n",
            "sys/class/hwmon/hwmon1/freq2_input": "1000000000\n",
            "sys/class/hwmon/hwmon1/freq2_label": "mclk\n",
            "sys/class/hwmon/hwmon1/device/gpu_busy_percent": "12\n",
            "sys/class/hwmon/hwmon1/device/mem_info_vram_used": "1000000000\n",
            "sys/class/hwmon/hwmon1/device/mem_info_vram_total": "12000000000\n",
        }
    ).snapshot()
    assert snap["cpu"]["temp"] == 62.6 and snap["cpu"]["sensor"] == "Tctl"
    assert snap["gpus"] == [
        {
            "name": "AMD GPU",
            "temp": 49.0,
            "hotspot": 51.0,
            "load": 12.0,
            "fan_rpm": 950.0,
            "fan_percent": 20,
            "power_w": 30.0,
            "power_cap_w": 186,
            "clock_mhz": 2450,
            "mem_clock_mhz": 1000,
            "vram_used": 1000000000,
            "vram_total": 12000000000,
        }
    ]
    assert snap["fans"] == [{"label": "GPU fan", "rpm": 950}]


def test_a_machine_with_nothing(machine):
    snap = machine({"proc/stat": "", "proc/meminfo": "", "proc/cpuinfo": ""}).snapshot()
    assert snap["cpu"] == {
        "model": None,
        "temp": None,
        "sensor": None,
        "load": None,
        "mhz": None,
        "cores": [],
    }
    assert snap["gpus"] == [] and snap["fans"] == [] and snap["drives"] == []
    assert snap["memory"] is None and snap["network"] is None
    assert snap["power"]["profile"] is None and snap["power"]["battery"] is None


def test_thermal_zone_and_a_broken_reading(machine):
    stats = machine(
        {
            **PROC,
            "sys/class/thermal/thermal_zone0/type": "x86_pkg_temp\n",
            "sys/class/thermal/thermal_zone0/temp": "48500\n",
        }
    )
    assert stats.snapshot()["cpu"]["temp"] == 48.5

    def broken(hwmons):
        raise ZeroDivisionError

    stats.drives = broken
    snap = stats.snapshot()  # one broken reading doesn't hide the rest
    assert snap["drives"] is None and snap["cpu"]["temp"] == 48.5


def _link(tmp_path, link, target):
    """A symlink in the fake tree, as sysfs has them."""
    link, target = tmp_path / link, tmp_path / target
    target.mkdir(parents=True, exist_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)


MOUNTINFO = (
    # btrfs subvolumes of one partition: listed once, at the shortest path.
    "26 1 0:25 /@ / rw,noatime shared:1 - btrfs /dev/nvme0n1p2 rw,subvol=/@\n"
    "27 26 0:25 /@home /home rw,noatime shared:2 - btrfs /dev/nvme0n1p2 rw,subvol=/@home\n"
    "28 26 259:1 / /boot rw shared:3 - vfat /dev/nvme0n1p1 rw\n"
    # A LUKS volume on the SATA SSD, through /dev/mapper; a space in the mount point.
    "29 26 254:0 / /mnt/my\\040games rw shared:4 - ext4 /dev/mapper/games rw\n"
    "30 26 8:17 / /run/media/me/STICK rw shared:5 - exfat /dev/sdb1 rw\n"
    # Not a drive: a tmpfs, a loop-mounted snap and a network share.
    "31 26 0:30 / /tmp rw shared:6 - tmpfs tmpfs rw\n"
    "32 26 7:0 / /snap/core/1 ro shared:7 - squashfs /dev/loop0 ro\n"
    "33 26 0:50 / /mnt/nas rw shared:8 - nfs4 nas:/share rw\n"
)

SIZES = {  # mount point -> (blocks, free blocks, available blocks) of 4096 bytes
    "/": (1000, 100, 50),
    "/boot": (100, 60, 60),
    "/mnt/my games": (2000, 1500, 1400),
    "/run/media/me/STICK": (500, 500, 500),
}


def _statvfs(path):
    if path not in SIZES:
        raise OSError("not mounted")
    blocks, free, avail = SIZES[path]
    return types.SimpleNamespace(f_blocks=blocks, f_bfree=free, f_bavail=avail, f_frsize=4096)


@pytest.fixture
def drives(machine, tmp_path):
    """An NVMe system drive, a SATA SSD with an encrypted partition, an HDD, a USB stick, an
    empty card reader, zram swap and a loop device."""
    devices = "sys/devices/pci0000:00"
    _link(tmp_path, "sys/block/nvme0n1", f"{devices}/nvme/nvme0/nvme0n1")
    _link(tmp_path, "sys/block/nvme0n1/device", f"{devices}/nvme/nvme0")
    _link(tmp_path, "sys/class/hwmon/hwmon0/device", f"{devices}/nvme/nvme0")
    _link(tmp_path, "sys/block/sda", f"{devices}/ata1/host0/target0:0:0/0:0:0:0/block/sda")
    _link(tmp_path, "sys/block/sda/device", f"{devices}/ata1/host0/target0:0:0/0:0:0:0")
    _link(tmp_path, "sys/class/hwmon/hwmon1/device", f"{devices}/ata1/host0/target0:0:0/0:0:0:0")
    _link(tmp_path, "sys/block/sdc", f"{devices}/ata2/host1/target1:0:0/1:0:0:0/block/sdc")
    _link(tmp_path, "sys/block/sdb", f"{devices}/usb2/2-3/host8/target8:0:0/8:0:0:0/block/sdb")
    _link(tmp_path, "sys/block/sdd", f"{devices}/usb2/2-4/host9/target9:0:0/9:0:0:0/block/sdd")
    _link(tmp_path, "dev/mapper/games", "dev/dm-0")
    stats = machine(
        {
            **PROC,
            "proc/self/mountinfo": MOUNTINFO,
            "proc/diskstats": (
                " 259 0 nvme0n1 10 0 2000 0 20 0 4000 0 0 0 0\n"
                "   8 0 sda 1 0 100 0 1 0 100 0 0 0 0\n"
                "   7 0 loop0 1 0 100 0 1 0 100 0 0 0 0\n"
            ),
            "sys/block/nvme0n1/size": "3907029168\n",
            "sys/block/nvme0n1/dev": "259:0\n",
            "sys/block/nvme0n1/queue/rotational": "0\n",
            "sys/block/nvme0n1/wwid": "eui.0123456789abcdef\n",
            "sys/block/nvme0n1/device/model": "CT2000P3PSSD8          \n",
            "sys/block/nvme0n1/nvme0n1p1/partition": "1\n",
            "sys/block/nvme0n1/nvme0n1p2/partition": "2\n",
            "sys/class/hwmon/hwmon0/name": "nvme\n",
            "sys/class/hwmon/hwmon0/temp1_input": "34900\n",
            "sys/class/hwmon/hwmon0/temp1_label": "Composite\n",
            "sys/block/sda/size": "1953525168\n",
            "sys/block/sda/dev": "8:0\n",
            "sys/block/sda/queue/rotational": "0\n",
            "sys/block/sda/device/vendor": "ATA     \n",
            "sys/block/sda/device/model": "Samsung SSD 870 \n",
            "sys/block/sda/device/wwid": "naa.5002538f00000000\n",
            "sys/block/sda/sda1/partition": "1\n",
            "udev/b8:0": "E:ID_MODEL=Samsung_SSD_870_QVO_1TB\n"
            "E:ID_MODEL_ENC=Samsung\\x20SSD\\x20870\\x20QVO\\x201TB\\x20\\x20\n",
            "sys/class/hwmon/hwmon1/name": "drivetemp\n",
            "sys/class/hwmon/hwmon1/temp1_input": "31000\n",
            "sys/block/dm-0/size": "1953521000\n",
            "sys/block/dm-0/slaves/sda1": "",
            "sys/block/sdc/size": "3907029168\n",
            "sys/block/sdc/queue/rotational": "1\n",
            "sys/block/sdc/device/vendor": "ATA     \n",
            "sys/block/sdc/device/model": "WDC WD20SPZX-60U\n",
            "sys/block/sdb/size": "488397168\n",
            "sys/block/sdb/queue/rotational": "1\n",
            "sys/block/sdb/device/vendor": "USB     \n",
            "sys/block/sdb/device/model": "SanDisk 3.2Gen1\n",
            "sys/block/sdb/sdb1/partition": "1\n",
            "sys/block/sdd/size": "0\n",  # a card reader with no card
            "sys/block/zram0/size": "65536\n",
            "sys/block/loop0/size": "1024\n",
        }
    )
    stats._statvfs = _statvfs
    clock = [100.0]
    stats._clock = lambda: clock[0]
    stats.tick = clock
    return stats


def test_every_drive_with_its_space(drives):
    found = {d["device"]: d for d in drives.snapshot()["drives"]}
    assert list(found) == ["nvme0n1", "sda", "sdb", "sdc"]  # no empty reader, zram or loop
    nvme, ssd, stick, hdd = found.values()

    assert nvme["name"] == "CT2000P3PSSD8" and nvme["kind"] == "nvme"
    assert nvme["size"] == 3907029168 * 512 and nvme["temp"] == 34.9
    assert nvme["filesystems"] == [
        {"mount": "/", "fstype": "btrfs", "size": 4096000, "used": 3686400, "free": 204800},
        {"mount": "/boot", "fstype": "vfat", "size": 409600, "used": 163840, "free": 245760},
    ]
    # The whole model name from udev, its sensor, and the LUKS volume on its partition.
    assert ssd["name"] == "Samsung SSD 870 QVO 1TB" and ssd["kind"] == "ssd"
    assert ssd["temp"] == 31.0
    assert [f["mount"] for f in ssd["filesystems"]] == ["/mnt/my games"]
    assert stick["name"] == "SanDisk 3.2Gen1" and stick["kind"] == "usb"
    assert [f["mount"] for f in stick["filesystems"]] == ["/run/media/me/STICK"]
    assert hdd["name"] == "WDC WD20SPZX-60U" and hdd["kind"] == "hdd"
    assert hdd["temp"] is None and hdd["filesystems"] == []  # no drivetemp sensor, not mounted

    # Ids stay put and don't give away the serial number in the world-wide name.
    assert len({d["id"] for d in found.values()}) == 4
    assert all("0123456789abcdef" not in d["id"] for d in found.values())
    assert drives.snapshot()["drives"][0]["id"] == nvme["id"]


def test_drive_speed(drives, tmp_path):
    first = {d["device"]: d for d in drives.snapshot()["drives"]}
    assert first["nvme0n1"]["read_bps"] is None  # nothing to compare with yet

    drives.tick[0] += 2
    (tmp_path / "proc/diskstats").write_text(
        " 259 0 nvme0n1 10 0 6000 0 20 0 4000 0 0 0 0\n   8 0 sda 1 0 100 0 1 0 2148 0 0 0 0\n"
    )
    later = {d["device"]: d for d in drives.snapshot()["drives"]}
    assert later["nvme0n1"]["read_bps"] == 4000 * 512 / 2 and later["nvme0n1"]["write_bps"] == 0
    assert later["sda"]["write_bps"] == 2048 * 512 / 2
    assert later["sdb"]["read_bps"] is None  # not in diskstats


def test_cores_swap_and_network(machine, tmp_path):
    stats = machine(
        {
            "proc/stat": (
                "cpu  400 0 400 3200 0 0 0 0 0 0\n"
                "cpu0 100 0 100 800 0 0 0 0 0 0\n"
                "cpu1 100 0 100 800 0 0 0 0 0 0\n"
                "intr 12345\n"
            ),
            "proc/meminfo": "MemTotal: 1000 kB\nMemAvailable: 400 kB\n"
            "SwapTotal: 2000 kB\nSwapFree: 1500 kB\n",
            "sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq": "4650000\n",
            "sys/devices/system/cpu/cpu1/cpufreq/scaling_cur_freq": "3600000\n",
            "sys/class/net/lo/statistics/rx_bytes": "999\n",
            "sys/class/net/eno1/device/uevent": "",
            "sys/class/net/eno1/statistics/rx_bytes": "1000\n",
            "sys/class/net/eno1/statistics/tx_bytes": "500\n",
            "sys/class/net/docker0/statistics/rx_bytes": "7\n",  # virtual: no device
        }
    )
    clock = [50.0]
    stats._clock = lambda: clock[0]
    first = stats.snapshot()
    assert first["cpu"]["mhz"] == 4650
    assert first["memory"]["swap_total"] == 2000 * 1024
    assert first["memory"]["swap_used"] == 500 * 1024
    assert first["network"] == {"adapters": ["eno1"], "down_bps": None, "up_bps": None}

    (tmp_path / "proc/stat").write_text(
        "cpu  500 0 500 3400 0 0 0 0 0 0\n"
        "cpu0 200 0 200 800 0 0 0 0 0 0\n"  # all busy
        "cpu1 100 0 100 1000 0 0 0 0 0 0\n"  # all idle
    )
    (tmp_path / "sys/class/net/eno1/statistics/rx_bytes").write_text("5000\n")
    clock[0] += 4
    snap = stats.snapshot()
    assert snap["cpu"]["cores"] == [{"load": 100.0, "mhz": 4650}, {"load": 0.0, "mhz": 3600}]
    assert snap["cpu"]["load"] == 50.0
    assert snap["network"]["down_bps"] == 1000.0 and snap["network"]["up_bps"] == 0.0
