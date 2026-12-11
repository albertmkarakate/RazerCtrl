"""Live readings of this computer for the dashboard: CPU and GPU temperature and load, fans,
memory, drive temperatures, the power profile and the battery.

Everything is read from the kernel (/sys/class/hwmon, /proc, /sys/class/power_supply) or from
power-profiles-daemon over D-Bus, and nvidia-smi for NVIDIA's own driver. A reading this machine
doesn't have is left out rather than made up. Nothing here changes anything.
"""

import getpass
import logging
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


class SystemStats:
    def __init__(self, root=SYS, proc=PROC, etc=ETC):
        self.root = Path(root)
        self.proc = Path(proc)
        self.etc = Path(etc)
        self.lock = threading.Lock()
        self._cpu_sample = None
        self._cached = {}  # name -> (time, value), for slower sources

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
        line = (_read(self.proc / "stat") or "").splitlines()[:1]
        if not line or not line[0].startswith("cpu "):
            return None
        values = [int(v) for v in line[0].split()[1:]]
        idle = values[3] + (values[4] if len(values) > 4 else 0)  # idle + iowait
        return sum(values[:8]), idle

    def _cpu_load(self):
        """Percent busy since the last reading (the first reading waits a moment)."""
        sample = self._cpu_times()
        if sample is None:
            return None
        if self._cpu_sample is None:
            time.sleep(0.25)
            self._cpu_sample, sample = sample, self._cpu_times()
        total = sample[0] - self._cpu_sample[0]
        idle = sample[1] - self._cpu_sample[1]
        self._cpu_sample = sample
        return round(100 * (1 - idle / total), 1) if total > 0 else None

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
        return {
            "model": self._cache("cpu_model", 3600, self.cpu_model),
            "temp": temp,
            "sensor": label,
            "load": self._cpu_load(),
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
            vram_used = _num(device / "mem_info_vram_used")
            vram_total = _num(device / "mem_info_vram_total")
            gpus.append(
                {
                    "name": GPU_DRIVERS[name],
                    "temp": temp,
                    "hotspot": temps.get("junction"),
                    "load": _num(device / "gpu_busy_percent"),
                    "fan_rpm": _num(d / "fan1_input"),
                    "power_w": round(power, 1) if power is not None else None,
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
                "memory.used,memory.total",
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
                except ValueError:
                    return None

            used, total = num(5), num(6)
            gpus.append(
                {
                    "name": cells[0] or "NVIDIA GPU",
                    "temp": num(1),
                    "hotspot": None,
                    "load": num(2),
                    "fan_rpm": None,
                    "fan_percent": num(4),
                    "power_w": num(3),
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

    def drives(self, hwmons):
        drives = []
        for d, name in hwmons:
            if name not in DRIVE_SENSORS:
                continue
            temp, _ = _pick(_temps(d), ("Composite", "temp1"))
            if temp is None:
                continue
            model = _read(d / "device" / "model") or _read(d / "device" / "device" / "model")
            drives.append({"name": model or name.upper(), "temp": temp})
        return drives

    def memory(self):
        info = {}
        for line in (_read(self.proc / "meminfo") or "").splitlines():
            key, _, rest = line.partition(":")
            if key in ("MemTotal", "MemAvailable"):
                info[key] = int(rest.split()[0]) * 1024
        if "MemTotal" not in info:
            return None
        total = info["MemTotal"]
        return {"total": total, "used": total - info.get("MemAvailable", 0)}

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
                ("power", self.power),
            ):
                try:
                    stats[key] = fn()
                except Exception as e:  # one broken sensor mustn't hide the rest
                    logger.warning("Reading %s failed: %s", key, e)
                    stats[key] = None
            return stats

    def info(self):
        """Who and where: shown on the sidebar's user card."""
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
        }
