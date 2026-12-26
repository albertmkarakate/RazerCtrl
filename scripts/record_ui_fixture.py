"""Record what the backend answers in mock mode, for the UI's tests.

Writes frontend/src/test/backend.json.
Runs the backend in-process with its mock devices and a throwaway config folder: no server is
started and no device is touched. The computer it describes (/system/info, /system/stats, the CPU
in /power-mode) is made up, so the fixture is the same on every machine and holds nothing about
yours. App rules' list of running programs and Steam games isn't recorded. Needs the backend's
test tools (backend/requirements-dev.txt):

    .venv/bin/python scripts/record_ui_fixture.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["RAZERCTRL_MOCK"] = "1"
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="razerctrl-fixture-")
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from backend.src import main  # noqa: E402
from backend.src.power_modes import MockLink, PowerModes  # noqa: E402

GB = 10**9
GIB = 2**30


def _fs(mount, fstype, size, used):
    return {"mount": mount, "fstype": fstype, "size": size, "used": used, "free": size - used}


class FakeComputer:
    """A desktop with an 8-core CPU, one GPU, an NVMe drive, a SATA hard drive and a USB stick."""

    def info(self):
        return {
            "hostname": "gaming-pc",
            "kernel": "6.18.2-arch1-1",
            "os": "Arch Linux",
            "user": "alex",
            "config_dir": "~/.config/razerctrl",
        }

    def snapshot(self):
        cores = [(34.8, 4566), (48.0, 3750), (12.5, 2200), (90.0, 4700)] * 2
        return {
            "time": 1797800000.0,
            "cpu": {
                "model": "AMD Ryzen 7 5800X",
                "temp": 72.4,
                "sensor": "Tctl",
                "load": 25.0,
                "mhz": 4700,
                "cores": [{"load": load, "mhz": mhz} for load, mhz in cores],
            },
            "gpus": [
                {
                    "name": "AMD Radeon RX 6700 XT",
                    "temp": 57.0,
                    "hotspot": 60.0,
                    "load": 90.0,
                    "fan_rpm": 957.0,
                    "fan_percent": 20,
                    "power_w": 148.0,
                    "power_cap_w": 186,
                    "clock_mhz": 2450,
                    "mem_clock_mhz": 1000,
                    "vram_used": 6 * GIB,
                    "vram_total": 12 * GIB,
                }
            ],
            "fans": [{"label": "GPU fan", "rpm": 957}, {"label": "CPU fan", "rpm": 1120}],
            "drives": [
                {
                    "id": "5f1c0e2a9b31",
                    "name": "Samsung SSD 980 PRO 2TB",
                    "device": "nvme0n1",
                    "kind": "nvme",
                    "size": 2000 * GB,
                    "temp": 41.9,
                    "filesystems": [
                        _fs("/", "btrfs", 1999 * GB, 1960 * GB),
                        _fs("/boot", "vfat", GB, GB // 5),
                    ],
                    "read_bps": 52_400_000,
                    "write_bps": 1_250_000,
                },
                {
                    "id": "a83d771c04ef",
                    "name": "ST2000DM008-2UB102",
                    "device": "sda",
                    "kind": "hdd",
                    "size": 2000 * GB,
                    "temp": None,
                    "filesystems": [_fs("/mnt/storage", "ext4", 1968 * GB, 1120 * GB)],
                    "read_bps": 0,
                    "write_bps": 0,
                },
                {
                    "id": "0c9b2e6f7d14",
                    "name": "Ultra USB 3.0",
                    "device": "sdb",
                    "kind": "usb",
                    "size": 64 * GB,
                    "temp": None,
                    "filesystems": [],
                    "read_bps": 0,
                    "write_bps": 0,
                },
            ],
            "memory": {
                "total": 32 * GIB,
                "used": 11 * GIB,
                "swap_total": 8 * GIB,
                "swap_used": GIB,
            },
            "network": {"adapters": ["enp5s0"], "down_bps": 2_400_000, "up_bps": 180_000},
            "power": {
                "profile": "balanced",
                "choices": ["power-saver", "balanced", "performance"],
                "source": "power-profiles-daemon",
                "battery": None,
                "plugged_in": None,
            },
        }


main.system_stats = FakeComputer()


def fake_cpu():
    """A made-up /sys with an AMD CPU's frequency settings."""
    root = Path(tempfile.mkdtemp(prefix="razerctrl-fixture-sys-"))
    cpu = root / "devices" / "system" / "cpu"
    for path, value in {
        "cpu0/cpufreq/scaling_driver": "amd-pstate-epp",
        "cpu0/cpufreq/scaling_governor": "powersave",
        "cpu0/cpufreq/energy_performance_preference": "balance_performance",
        "cpu0/cpufreq/cpuinfo_max_freq": "4900000",
        "cpufreq/boost": "1",
        "amd_pstate/status": "active",
    }.items():
        (cpu / path).parent.mkdir(parents=True, exist_ok=True)
        (cpu / path).write_text(value + "\n")
    return root


main.power_modes = PowerModes(MockLink(), root=fake_cpu())
client = TestClient(main.app, base_url="http://localhost:8000")
recorded = {}


def get(path):
    response = client.get("/api" + path)
    recorded[path] = {"status": response.status_code, "body": response.json()}
    return response.json()


PAGES = (
    "/health",
    "/system/checks",
    "/system/info",
    "/system/stats",
    "/audio",
    "/audio/effects",
    "/audio/quality",
    "/macros",
    "/profiles",
    "/power-mode",
    "/engine",
    "/thermal-mode",
    "/gpu",
    "/app-rules",
    "/remap",
)
for path in PAGES:
    get(path)
for device in get("/devices"):
    get(f"/device/{device['id']}")
    if device["capabilities"].get("has_lighting"):
        get(f"/lighting/{device['id']}")
    if device.get("remap_id"):
        get(f"/remap/{device['remap_id']}")
    if device["capabilities"].get("has_battery"):
        get(f"/battery-rules/{device['id']}")

out = ROOT / "frontend" / "src" / "test" / "backend.json"
out.write_text(json.dumps(recorded, indent=1, sort_keys=True) + "\n")
print(f"Recorded {len(recorded)} responses in {out.relative_to(ROOT)}")
