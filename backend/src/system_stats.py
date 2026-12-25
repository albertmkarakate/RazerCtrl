"""Live readings of this computer for the dashboard: CPU and GPU temperature, load and clocks,
fans, memory and swap, every drive (its space, temperature and speed), the network, the power
profile and the battery.

Everything is read from the kernel (/sys/class/hwmon, /sys/block, /proc, /sys/class/power_supply)
or from power-profiles-daemon over D-Bus, and nvidia-smi for NVIDIA's own driver. A reading this
machine doesn't have is left out rather than made up. Nothing here changes anything.
"""

import getpass
import hashlib
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

SYS = Path("/sys")
PROC = Path("/proc")
ETC = Path("/etc")
DEV = Path("/dev")
UDEV = Path("/run/udev/data")  # udev's database: a drive's whole model name
SECTOR = 512  # /proc/diskstats and /sys/block/*/size count 512-byte sectors
# Block devices that aren't a drive of their own: loop files, RAM disks and zram swap, optical
# drives, floppies, device-mapper and RAID volumes (their drives are listed), network block
# devices, and an eMMC's boot and RPMB areas.
NOT_A_DRIVE = re.compile(r"^(loop|ram|zram|sr|fd|dm-|md|nbd)|^mmcblk\d+(boot|rpmb)")
# What the kernel puts in a drive's vendor field when it's only the bus.
BUS_VENDORS = {"", "ATA", "USB"}

# CPU temperature drivers and the sensor labels to prefer, best first.
CPU_SENSORS = {
    "k10temp": ("Tdie", "Tctl"),
    "zenpower": ("Tdie", "Tctl"),
    "coretemp": ("Package id 0",),
    "cpu_thermal": (),
    "soc_thermal": (),
}
GPU_DRIVERS = {"amdgpu": "AMD GPU", "nouveau": "NVIDIA GPU", "radeon": "AMD GPU"}
DRIVE_SENSORS = ("nvme", "drivetemp")
POWER_PROFILES = (
    (
        "org.freedesktop.UPower.PowerProfiles",
        "/org/freedesktop/UPower/PowerProfiles",
        "org.freedesktop.UPower.PowerProfiles",
    ),
    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles"),
)


def _read(path):
    try:
        return Path(path).read_text().strip()
    except (OSError, ValueError):
        return None


def _num(path, scale=1.0):
    text = _read(path)
    try:
        return float(text) / scale if text not in (None, "") else None
    except ValueError:
        return None


def _hwmons(root):
    hwmon = root / "class" / "hwmon"
    if not hwmon.is_dir():
        return []
    return sorted(((d, _read(d / "name") or "") for d in hwmon.iterdir()), key=lambda x: x[0].name)


def _temps(d):
    """{label: °C} for one hwmon device; unlabelled sensors are called temp1, temp2..."""
    temps = {}
    for f in sorted(d.glob("temp*_input")):
        value = _num(f, 1000)
        if value is None or value <= -40 or value >= 200:
            continue  # absent or bogus
        n = f.name[: -len("_input")]
        temps[_read(d / f"{n}_label") or n] = round(value, 1)
    return temps


def _pick(temps, preferred):
    for label in preferred:
        if label in temps:
            return temps[label], label
    if temps:
        label = max(temps, key=temps.get)
        return temps[label], label
    return None, None


def _unescape(field):
    """A mount point as /proc writes it: spaces, tabs and newlines as octal escapes."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def _config_dir():
    """Where the app keeps its settings, with the home folder written as ~."""
    home = str(Path.home())
    folder = str(Path(os.environ.get("XDG_CONFIG_HOME") or Path(home) / ".config") / "razerctrl")
    return "~" + folder[len(home) :] if folder.startswith(home + "/") else folder


def _rate(now, sample, previous):
    """Per-second rates of counters since the previous (time, *counters), or Nones."""
    if not previous or now <= previous[0]:
        return [None] * len(sample)
    elapsed = now - previous[0]
    return [max(0.0, round((a - b) / elapsed, 1)) for a, b in zip(sample, previous[1:])]


class SystemStats:
    def __init__(self, root=SYS, proc=PROC, etc=ETC, dev=DEV, udev=UDEV):
        self.root = Path(root)
        self.proc = Path(proc)
        self.etc = Path(etc)
        self.dev = Path(dev)
        self.udev = Path(udev)
        self.lock = threading.Lock()
        self._cpu_sample = None
        self._cached = {}  # name -> (time, value), for slower sources
        self._io = {}  # drive -> (time, sectors read, sectors written)
        self._net = None  # (time, bytes received, bytes sent)
        self._statvfs = os.statvfs
        self._clock = time.monotonic

    def _cache(self, name, seconds, fn):
        now = time.monotonic()
        hit = self._cached.get(name)
        if hit and now - hit[0] < seconds:
            return hit[1]
        try:
            value = fn()
        except Exception as e:
            logger.debug("Reading %s failed: %s", name, e)
            value = None
        self._cached[name] = (now, value)
        return value

    # ---- pieces --------------------------------------------------------------------------

    def _cpu_times(self):
        """{"cpu": (total, idle), "cpu0": ..., ...} from /proc/stat, or None."""
        times = {}
        for line in (_read(self.proc / "stat") or "").splitlines():
            if not line.startswith("cpu"):
                break
            name, *fields = line.split()
            values = [int(v) for v in fields]
            if len(values) < 4:
                continue
            idle = values[3] + (values[4] if len(values) > 4 else 0)  # idle + iowait
            times[name] = (sum(values[:8]), idle)
        return times if "cpu" in times else None

    def _cpu_loads(self):
        """Percent busy since the last reading, for the whole CPU and each core: {"cpu": %,
        "cpu0": %, ...}. The first reading waits a moment."""
        sample = self._cpu_times()
        if sample is None:
            return {}
        if self._cpu_sample is None:
            time.sleep(0.25)
            self._cpu_sample, sample = sample, self._cpu_times() or sample
        loads = {}
        for name, (total, idle) in sample.items():
            before = self._cpu_sample.get(name)
            if before is None or total - before[0] <= 0:
                loads[name] = None
                continue
            busy = 1 - (idle - before[1]) / (total - before[0])
            loads[name] = round(100 * min(max(busy, 0.0), 1.0), 1)
        self._cpu_sample = sample
        return loads

    def _cores(self, loads):
        """Each core's load and clock, in the kernel's order."""
        names = sorted((n for n in loads if n != "cpu"), key=lambda n: int(n[3:]))
        cores = []
        for name in names:
            khz = _num(self.root / "devices/system/cpu" / name / "cpufreq/scaling_cur_freq")
            cores.append({"load": loads[name], "mhz": round(khz / 1000) if khz else None})
        return cores

    def cpu_model(self):
        for line in (_read(self.proc / "cpuinfo") or "").splitlines():
            if line.startswith(("model name", "Model")):
                name = line.split(":", 1)[1]
                name = re.sub(r"\((R|TM|tm)\)|CPU|\d+-Core Processor|Processor", "", name)
                return re.sub(r"\s+", " ", name).strip() or None
        return None

    def cpu(self, hwmons):
        temp = label = None
        for d, name in hwmons:
            if name in CPU_SENSORS:
                temp, label = _pick(_temps(d), CPU_SENSORS[name])
                if temp is not None:
                    break
        if temp is None:  # Some machines only have a thermal zone.
            zones = self.root / "class" / "thermal"
            for zone in sorted(zones.glob("thermal_zone*")) if zones.is_dir() else []:
                if (_read(zone / "type") or "") in ("x86_pkg_temp", "cpu-thermal", "cpu_thermal"):
                    temp, label = _num(zone / "temp", 1000), "Package"
                    break
        loads = self._cpu_loads()
        cores = self._cores(loads)
        clocks = [c["mhz"] for c in cores if c["mhz"]]
        return {
            "model": self._cache("cpu_model", 3600, self.cpu_model),
            "temp": temp,
            "sensor": label,
            "load": loads.get("cpu"),
            # The fastest core: a boosting core shows the clock the CPU reaches.
            "mhz": max(clocks) if clocks else None,
            "cores": cores,
        }

    def gpus(self, hwmons):
        gpus = []
        for d, name in hwmons:
            if name not in GPU_DRIVERS:
                continue
            temps = _temps(d)
            temp, _ = _pick(temps, ("edge", "temp1"))
            device = d / "device"
            power = _num(d / "power1_average", 1e6) or _num(d / "power1_input", 1e6)
            cap = _num(d / "power1_cap", 1e6)
            vram_used = _num(device / "mem_info_vram_used")
            vram_total = _num(device / "mem_info_vram_total")
            # The core and memory clocks: amdgpu labels its freq inputs sclk and mclk (in Hz).
            clocks = {}
            for f in sorted(d.glob("freq*_input")):
                hz = _num(f)
                label = _read(d / f.name.replace("_input", "_label"))
                if hz is not None and label:
                    clocks[label] = round(hz / 1e6)
            pwm = _num(d / "pwm1")
            gpus.append(
                {
                    "name": GPU_DRIVERS[name],
                    "temp": temp,
                    "hotspot": temps.get("junction"),
                    "load": _num(device / "gpu_busy_percent"),
                    "fan_rpm": _num(d / "fan1_input"),
                    "fan_percent": round(100 * pwm / 255) if pwm is not None else None,
                    "power_w": round(power, 1) if power is not None else None,
                    "power_cap_w": round(cap) if cap else None,
                    "clock_mhz": clocks.get("sclk"),
                    "mem_clock_mhz": clocks.get("mclk"),
                    "vram_used": int(vram_used) if vram_used is not None else None,
                    "vram_total": int(vram_total) if vram_total is not None else None,
                }
            )
        gpus.extend(self._cache("nvidia", 5, self._nvidia) or [])
        return gpus

    @staticmethod
    def _nvidia():
        """NVIDIA's own driver has no hwmon sensors; nvidia-smi reports them instead."""
        if not shutil.which("nvidia-smi"):
            return []
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,temperature.gpu,utilization.gpu,power.draw,fan.speed,"
                "memory.used,memory.total,clocks.gr,clocks.mem,power.limit",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout
        gpus = []
        for row in out.strip().splitlines():
            cells = [c.strip() for c in row.split(",")]
            if len(cells) < 7:
                continue

            def num(i):
                try:
                    return float(cells[i])
                except (IndexError, ValueError):
                    return None

            used, total = num(5), num(6)
            clock, mem_clock, cap = num(7), num(8), num(9)
            gpus.append(
                {
                    "name": cells[0] or "NVIDIA GPU",
                    "temp": num(1),
                    "hotspot": None,
                    "load": num(2),
                    "fan_rpm": None,
                    "fan_percent": num(4),
                    "power_w": num(3),
                    "power_cap_w": round(cap) if cap else None,
                    "clock_mhz": round(clock) if clock is not None else None,
                    "mem_clock_mhz": round(mem_clock) if mem_clock is not None else None,
                    "vram_used": int(used * 2**20) if used is not None else None,
                    "vram_total": int(total * 2**20) if total is not None else None,
                }
            )
        return gpus

    def fans(self, hwmons):
        fans = []
        for d, name in hwmons:
            for f in sorted(d.glob("fan*_input")):
                rpm = _num(f)
                if rpm is None:
                    continue
                n = f.name[: -len("_input")]
                label = _read(d / f"{n}_label")
                if name in GPU_DRIVERS:
                    label = "GPU fan"
                fans.append({"label": label or f"{name} {n}", "rpm": int(rpm)})
        return fans

    def _drive_temps(self, hwmons):
        """{the drive's device folder: °C} from the nvme and drivetemp sensors. A sensor's device
        is the same folder as its drive's /sys/block/<drive>/device."""
        temps = {}
        for d, name in hwmons:
            if name not in DRIVE_SENSORS:
                continue
            temp, _ = _pick(_temps(d), ("Composite", "temp1"))
            if temp is not None:
                temps[os.path.realpath(d / "device")] = temp
        return temps

    def _udev_model(self, folder):
        """The model name udev read from the drive. The kernel cuts SATA drives' to 16
        characters ("Samsung SSD 870" for "Samsung SSD 870 QVO 1TB")."""
        number = _read(folder / "dev")
        for line in (_read(self.udev / f"b{number}") or "").splitlines() if number else []:
            if line.startswith("E:ID_MODEL_ENC="):
                return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), line[15:])
        return None

    def _drive_info(self, folder):
        """What doesn't change about one drive: its name, kind, size and id."""
        name = folder.name
        device = folder / "device"
        vendor = (_read(device / "vendor") or "").strip()
        model = self._udev_model(folder) or _read(device / "model") or ""
        model = re.sub(r"\s+", " ", model).strip()
        label = " ".join(p for p in (vendor if vendor not in BUS_VENDORS else "", model) if p)
        if name.startswith("nvme"):
            kind = "nvme"
        elif "/usb" in os.path.realpath(folder):
            kind = "usb"
        elif name.startswith("mmcblk"):
            kind = "sd"
        elif _read(folder / "queue" / "rotational") == "0":
            kind = "ssd"
        else:
            kind = "hdd"
        size = int(_num(folder / "size") or 0) * SECTOR
        # A stable id for remembering which drives to show (sda and sdb can swap at boot). The
        # drive's world-wide name holds its serial number, so only a hash of it leaves here.
        wwid = _read(folder / "wwid") or _read(device / "wwid")
        key = wwid or f"{label}:{size}"
        return {
            "id": hashlib.sha1(key.encode()).hexdigest()[:12],
            "name": label or name,
            "device": name,
            "kind": kind,
            "size": size,
        }

    def _mounts(self, owners):
        """{drive: [filesystem, ...]}: what is mounted from each drive, with its space. A
        filesystem mounted in several places (btrfs subvolumes, bind mounts) is listed once,
        at its shortest path."""
        best = {}  # block device -> (drive, mount point, fstype)
        for line in (_read(self.proc / "self" / "mountinfo") or "").splitlines():
            left, sep, right = line.partition(" - ")
            fields, extra = left.split(), right.split()
            if not sep or len(fields) < 5 or len(extra) < 2 or not extra[1].startswith("/dev/"):
                continue
            block = self._block_name(extra[1])
            drive = owners.get(block)
            if not drive:
                continue
            mount = _unescape(fields[4])
            if block not in best or len(mount) < len(best[block][1]):
                best[block] = (drive, mount, extra[0])
        mounts = {}
        for drive, mount, fstype in sorted(best.values(), key=lambda m: m[1]):
            try:
                st = self._statvfs(mount)
            except OSError:
                continue
            size = st.f_blocks * st.f_frsize
            if size <= 0:
                continue
            mounts.setdefault(drive, []).append(
                {
                    "mount": mount,
                    "fstype": fstype,
                    "size": size,
                    "used": (st.f_blocks - st.f_bfree) * st.f_frsize,
                    "free": st.f_bavail * st.f_frsize,
                }
            )
        return mounts

    def _block_name(self, source):
        """The kernel's name for a mounted device (/dev/mapper/root is dm-0, say)."""
        try:
            path = self.dev / Path(source).relative_to("/dev")
        except ValueError:
            return None
        try:
            path = path.resolve()
        except OSError:
            pass
        return path.name

    def _owners(self, drives):
        """{block device: the drive it's on}, for each drive, its partitions and the
        device-mapper volumes (LUKS, LVM) built on them."""
        block = self.root / "block"
        owners = {}
        for name in drives:
            owners[name] = name
            for part in (block / name).iterdir():
                if (part / "partition").exists():
                    owners[part.name] = name
        for dm in sorted(block.glob("dm-*")):
            slaves = sorted(p.name for p in (dm / "slaves").glob("*"))
            for slave in slaves:
                if slave in owners:
                    owners[dm.name] = owners[slave]
                    break
        # A volume on a volume (LVM inside LUKS): its slave is a dm device found above.
        for dm in sorted(block.glob("dm-*")):
            if dm.name not in owners:
                for slave in sorted(p.name for p in (dm / "slaves").glob("*")):
                    if slave in owners:
                        owners[dm.name] = owners[slave]
                        break
        return owners

    def _io_rates(self, names):
        """{drive: (bytes read per second, bytes written per second)} since the last reading."""
        now = self._clock()
        rates = {}
        for line in (_read(self.proc / "diskstats") or "").splitlines():
            f = line.split()
            if len(f) < 10 or f[2] not in names:
                continue
            sample = (int(f[5]) * SECTOR, int(f[9]) * SECTOR)
            rates[f[2]] = _rate(now, sample, self._io.get(f[2]))
            self._io[f[2]] = (now, *sample)
        return rates

    def drives(self, hwmons):
        """Every drive: name, kind (nvme, ssd, hdd, usb, sd), size, temperature, what's mounted
        from it with its space, and how fast it's reading and writing."""
        block = self.root / "block"
        if not block.is_dir():
            return []
        folders = {}
        for folder in sorted(block.iterdir(), key=lambda f: f.name):
            if not NOT_A_DRIVE.match(folder.name) and _num(folder / "size"):
                folders[folder.name] = folder
        temps = self._drive_temps(hwmons)
        mounts = self._mounts(self._owners(folders))
        rates = self._io_rates(folders)
        drives = []
        for name, folder in folders.items():
            info = self._drive_info(folder)
            read, write = rates.get(name, (None, None))
            drives.append(
                {
                    **info,
                    "temp": temps.get(os.path.realpath(folder / "device")),
                    "filesystems": mounts.get(name, []),
                    "read_bps": read,
                    "write_bps": write,
                }
            )
        return drives

    def memory(self):
        info = {}
        for line in (_read(self.proc / "meminfo") or "").splitlines():
            key, _, rest = line.partition(":")
            if key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                info[key] = int(rest.split()[0]) * 1024
        if "MemTotal" not in info:
            return None
        total = info["MemTotal"]
        swap = info.get("SwapTotal") or 0
        return {
            "total": total,
            "used": total - info.get("MemAvailable", 0),
            "swap_total": swap,
            "swap_used": swap - info.get("SwapFree", swap),
        }

    def network(self):
        """Bytes per second received and sent by the network adapters (not loopback or
        virtual ones), since the last reading."""
        net = self.root / "class" / "net"
        names, received, sent = [], 0, 0
        for d in sorted(net.iterdir()) if net.is_dir() else []:
            if d.name == "lo" or not (d / "device").exists():
                continue
            rx, tx = _num(d / "statistics" / "rx_bytes"), _num(d / "statistics" / "tx_bytes")
            if rx is None or tx is None:
                continue
            names.append(d.name)
            received += rx
            sent += tx
        if not names:
            return None
        now = self._clock()
        down, up = _rate(now, (received, sent), self._net)
        self._net = (now, received, sent)
        return {"adapters": names, "down_bps": down, "up_bps": up}

    @staticmethod
    def _power_profile():
        import dbus  # system package; absent on some machines

        bus = dbus.SystemBus()
        for name, path, iface in POWER_PROFILES:
            try:
                props = dbus.Interface(
                    bus.get_object(name, path), "org.freedesktop.DBus.Properties"
                )
                return {
                    "profile": str(props.Get(iface, "ActiveProfile")),
                    "choices": [str(p["Profile"]) for p in props.Get(iface, "Profiles")],
                    "source": "power-profiles-daemon",
                }
            except dbus.DBusException:
                continue
        return None

    def power(self):
        power = self._cache("power_profile", 5, self._power_profile)
        if power is None:
            profile = _read(self.root / "firmware" / "acpi" / "platform_profile")
            if profile:
                choices = _read(self.root / "firmware" / "acpi" / "platform_profile_choices")
                power = {
                    "profile": profile,
                    "choices": (choices or "").split(),
                    "source": "firmware",
                }
        power = dict(power or {"profile": None, "choices": [], "source": None})

        supplies = self.root / "class" / "power_supply"
        battery = plugged_in = None
        for s in sorted(supplies.iterdir()) if supplies.is_dir() else []:
            kind = _read(s / "type")
            if kind == "Battery" and _read(s / "scope") != "Device" and battery is None:
                capacity = _num(s / "capacity")
                if capacity is not None:
                    battery = {"percent": int(capacity), "status": _read(s / "status")}
            elif kind == "Mains":
                online = _num(s / "online")
                if online is not None:
                    plugged_in = bool(online) or bool(plugged_in)
        power["battery"] = battery  # a laptop's own battery, not a wireless mouse's
        power["plugged_in"] = plugged_in
        return power

    # ---- the API -------------------------------------------------------------------------

    def snapshot(self):
        with self.lock:
            hwmons = _hwmons(self.root)
            stats = {"time": time.time()}
            for key, fn in (
                ("cpu", lambda: self.cpu(hwmons)),
                ("gpus", lambda: self.gpus(hwmons)),
                ("fans", lambda: self.fans(hwmons)),
                ("drives", lambda: self.drives(hwmons)),
                ("memory", self.memory),
                ("network", self.network),
                ("power", self.power),
            ):
                try:
                    stats[key] = fn()
                except Exception as e:  # one broken sensor mustn't hide the rest
                    logger.warning("Reading %s failed: %s", key, e)
                    stats[key] = None
            return stats

    def info(self):
        """Who and where: shown on the sidebar's user card and the System page's About tab."""
        os_name = None
        for line in (_read(self.etc / "os-release") or "").splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip().strip('"')
        try:
            user = getpass.getuser()
        except Exception:
            user = None
        return {
            "user": user,
            "hostname": socket.gethostname(),
            "os": os_name or platform.system(),
            "kernel": platform.release(),
            "config_dir": _config_dir(),
        }
