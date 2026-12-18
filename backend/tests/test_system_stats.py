"""Dashboard readings from made-up /sys and /proc trees."""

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
        stats = SystemStats(tmp_path / "sys", tmp_path / "proc", tmp_path / "etc")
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
    assert snap["memory"] == {"total": 16000000 * 1024, "used": 12000000 * 1024}
    power = snap["power"]
    assert power["profile"] == "low-power" and power["source"] == "firmware"
    # The laptop's own battery, not the wireless mouse's.
    assert power["battery"] == {"percent": 54, "status": "Discharging"}
    assert power["plugged_in"] is False
    assert stats.info()["os"] == "Fedora Linux 41 (Workstation Edition)"

    (tmp_path / "proc/stat").write_text("cpu  200 0 200 900 0 0 0 0 0 0\n")
    assert stats.snapshot()["cpu"]["load"] == pytest.approx(66.7, abs=0.1)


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
            "sys/class/hwmon/hwmon1/device/gpu_busy_percent": "12\n",
            "sys/class/hwmon/hwmon1/device/mem_info_vram_used": "1000000000\n",
            "sys/class/hwmon/hwmon1/device/mem_info_vram_total": "12000000000\n",
            "sys/class/hwmon/hwmon2/name": "nvme\n",
            "sys/class/hwmon/hwmon2/temp1_input": "34900\n",
            "sys/class/hwmon/hwmon2/temp1_label": "Composite\n",
            "sys/class/hwmon/hwmon2/device/model": "CT2000P3PSSD8          \n",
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
            "power_w": 30.0,
            "vram_used": 1000000000,
            "vram_total": 12000000000,
        }
    ]
    assert snap["fans"] == [{"label": "GPU fan", "rpm": 950}]
    assert snap["drives"] == [{"name": "CT2000P3PSSD8", "temp": 34.9}]


def test_a_machine_with_nothing(machine):
    snap = machine({"proc/stat": "", "proc/meminfo": "", "proc/cpuinfo": ""}).snapshot()
    assert snap["cpu"] == {"model": None, "temp": None, "sensor": None, "load": None}
    assert snap["gpus"] == [] and snap["fans"] == [] and snap["drives"] == []
    assert snap["memory"] is None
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
