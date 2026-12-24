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

The firmware doesn't always keep the mode: the Aurora R10 can start in Custom after a restart. So
the mode picked on the PC page is kept in ~/.config/razerctrl/thermal_mode.json, and put back when
Ctrl starts if the firmware has gone back to Custom. Only then, so a mode set by anything else (an
app rule mid-game, power-profiles-daemon on a laptop) is left alone.
"""

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "razerctrl"
# The mode the firmware is in when no mode is picked, as an Alienware can be after a restart.
UNPICKED = "custom"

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
    def __init__(self, root="/sys", path=None):
        self.root = Path(root)
        self.path = Path(path or CONFIG_DIR / "thermal_mode.json")

    def remembered(self):
        """The mode picked on the PC page, kept for after a restart, or None."""
        try:
            profile = json.loads(self.path.read_text()).get("profile")
        except (OSError, ValueError, AttributeError):
            return None
        return profile if profile in OFFERED else None

    def _remember(self, profile):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"profile": profile}))
            tmp.replace(self.path)
        except OSError as e:
            logger.warning("Couldn't keep the thermal mode for after a restart: %s", e)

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
            "remembered": self.remembered(),
            "command": RULE_COMMAND,
        }

    def set(self, profile, any_choice=False, remember=False):
        """Set a mode Ctrl offers; with any_choice, any the firmware has (an app rule putting
        back the one that was on, Custom included). With remember (a mode picked on the PC page),
        keep it for after a restart."""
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
        if remember:
            self._remember(profile)

    def restore(self):
        """At start: put back the mode picked on the PC page if the firmware has gone back to
        Custom. Returns the mode put back, or None. Never raises."""
        want = self.remembered()
        if want is None:
            return None
        try:
            state = self.state()
            if (
                not state["available"]
                or state["profile"] != UNPICKED
                or want not in state["choices"]
                or not state["writable"]
            ):
                return None
            self.set(want)
        except (ThermalError, ValueError, OSError) as e:
            logger.warning("Couldn't put the thermal mode back: %s", e)
            return None
        logger.info("Put the thermal mode back to %s after the firmware went back to Custom", want)
        return want


class MockThermalModes:
    """An Alienware Aurora R10's modes, in memory, for mock mode and tests."""

    def __init__(self, profile="balanced-performance"):
        self.profile = profile
        self.choices = ["quiet", "balanced", "balanced-performance"]
        self.kept = None

    def state(self):
        return {
            "available": True,
            "driver": "alienware-wmi (mock)",
            "profile": self.profile,
            "choices": list(self.choices),
            "writable": True,
            "remembered": self.kept,
            "command": RULE_COMMAND,
        }

    def set(self, profile, any_choice=False, remember=False):
        if profile not in self.choices + (["custom"] if any_choice else []):
            raise ValueError(f"The thermal mode must be one of: {', '.join(self.choices)}")
        self.profile = profile
        if remember:
            self.kept = profile

    def restore(self):
        if self.kept and self.profile == UNPICKED:
            self.profile = self.kept
            return self.kept
        return None
