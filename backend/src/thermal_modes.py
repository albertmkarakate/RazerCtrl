"""The firmware's thermal mode, through the kernel's platform profile.

A computer's firmware can run its fans and power limits in modes such as Quiet, Balanced or
Performance, which the kernel lists in /sys/class/platform-profile/*/choices. On most laptops
power-profiles-daemon sets the mode along with the power mode. Where it doesn't, Ctrl sets it
itself: an Alienware Aurora R10, for one, has quiet, balanced, balanced-performance and custom,
which power-profiles-daemon doesn't use since there's no "performance".

The mode file is root's, so a udev rule lets the input group write it. An Alienware desktop's
driver offers its modes only when asked to, with the alienware_wmi options
force_platform_profile=1 (the modes) and force_hwmon=1 (its fan speeds, which the system monitor
reads like any other fan).
"""

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# The modes Ctrl offers, in the kernel's order. "custom" is left out: it hands the fans to
# settings of its own (on an Alienware, manual fan control), which Ctrl doesn't set.
OFFERED = (
    "low-power",
    "cool",
    "quiet",
    "balanced",
    "balanced-performance",
    "performance",
    "max-power",
)
LABELS = {
    "low-power": "Low power",
    "cool": "Cool",
    "quiet": "Quiet",
    "balanced": "Balanced",
    "balanced-performance": "Balanced performance",
    "performance": "Performance",
    "max-power": "Max power",
    "custom": "Custom",
}
RULE_COMMAND = (
    'echo \'ACTION=="add", SUBSYSTEM=="platform-profile", ATTR{name}=="alienware-wmi",'
    ' RUN+="/bin/chgrp input %S%p/profile", RUN+="/bin/chmod g+w %S%p/profile"\''
    " | sudo tee /etc/udev/rules.d/99-razerctrl-thermal.rules"
    " && sudo udevadm control --reload"
    " && sudo udevadm trigger --action=add --subsystem-match=platform-profile"
)
MODULE_COMMAND = (
    "echo 'options alienware_wmi force_platform_profile=1 force_hwmon=1'"
    " | sudo tee /etc/modprobe.d/alienware-wmi.conf"
)


class ThermalError(Exception):
    pass


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


class ThermalModes:
    def __init__(self, root="/sys"):
        self.root = Path(root)

    def _device(self):
        """The first platform profile the kernel lists, or None."""
        try:
            entries = sorted((self.root / "class" / "platform-profile").iterdir())
        except OSError:
            return None
        return next((d for d in entries if (d / "profile").exists()), None)

    def state(self):
        device = self._device()
        if device is None:
            return {"available": False}
        choices = _read(device / "choices").split()
        return {
            "available": True,
            "driver": _read(device / "name"),
            "profile": _read(device / "profile"),
            "choices": [c for c in OFFERED if c in choices],
            "writable": os.access(device / "profile", os.W_OK),
            "command": RULE_COMMAND,
        }

    def set(self, profile, any_choice=False):
        """Set a mode Ctrl offers; with any_choice, any the firmware has (an app rule putting
        back the one that was on, Custom included)."""
        device = self._device()
        if device is None:
            raise ThermalError("This computer's firmware offers no thermal modes")
        choices = _read(device / "choices").split()
        if not any_choice:
            choices = [c for c in OFFERED if c in choices]
        if profile not in choices:
            raise ValueError(f"The thermal mode must be one of: {', '.join(choices)}")
        try:
            (device / "profile").write_text(profile)
        except PermissionError:
            raise ThermalError(
                "Only root can change the thermal mode. Let the input group change it with: "
                + RULE_COMMAND
            )
        except OSError as e:
            raise ThermalError(f"The firmware refused the thermal mode: {e.strerror or e}")
        logger.info("Thermal mode set to %s", profile)


class MockThermalModes:
    """An Alienware Aurora R10's modes, in memory, for mock mode and tests."""

    def __init__(self, profile="balanced-performance"):
        self.profile = profile
        self.choices = ["quiet", "balanced", "balanced-performance"]

    def state(self):
        return {
            "available": True,
            "driver": "alienware-wmi (mock)",
            "profile": self.profile,
            "choices": list(self.choices),
            "writable": True,
            "command": RULE_COMMAND,
        }

    def set(self, profile, any_choice=False):
        if profile not in self.choices + (["custom"] if any_choice else []):
            raise ValueError(f"The thermal mode must be one of: {', '.join(self.choices)}")
        self.profile = profile
