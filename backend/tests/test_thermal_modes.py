from pathlib import Path

import pytest

from src import system_check
from src.thermal_modes import (
    MODULE_COMMAND,
    RULE_COMMAND,
    MockThermalModes,
    ThermalError,
    ThermalModes,
)


def aurora(root, profile="balanced-performance"):
    """A made-up /sys with an Aurora R10's platform profile, as alienware_wmi gives it."""
    device = Path(root) / "class" / "platform-profile" / "platform-profile-0"
    device.mkdir(parents=True)
    (device / "name").write_text("alienware-wmi\n")
    (device / "choices").write_text("quiet balanced balanced-performance custom\n")
    (device / "profile").write_text(profile + "\n")
    return device


def test_state_and_set(tmp_path):
    device = aurora(tmp_path)
    modes = ThermalModes(tmp_path)
    state = modes.state()
    # Custom hands the fans to settings of its own, which Ctrl doesn't set.
    assert state == {
        "available": True,
        "driver": "alienware-wmi",
        "profile": "balanced-performance",
        "choices": ["quiet", "balanced", "balanced-performance"],
        "writable": True,
        "command": RULE_COMMAND,
    }
    modes.set("quiet")
    assert (device / "profile").read_text() == "quiet"
    for bad in ("custom", "performance", "turbo"):
        with pytest.raises(ValueError, match="quiet, balanced, balanced-performance"):
            modes.set(bad)
    # An app rule may put back whatever was on, Custom included.
    modes.set("custom", any_choice=True)
    assert (device / "profile").read_text() == "custom"


def test_no_modes_and_root_only(tmp_path, monkeypatch):
    assert ThermalModes(tmp_path).state() == {"available": False}
    with pytest.raises(ThermalError, match="offers no thermal modes"):
        ThermalModes(tmp_path).set("quiet")

    aurora(tmp_path)

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "write_text", refuse)
    with pytest.raises(ThermalError, match="Only root") as e:
        ThermalModes(tmp_path).set("quiet")
    assert RULE_COMMAND in str(e.value)


def test_mock():
    mock = MockThermalModes()
    assert mock.state()["profile"] == "balanced-performance"
    mock.set("quiet")
    assert mock.state()["profile"] == "quiet"
    with pytest.raises(ValueError):
        mock.set("custom")
    mock.set("custom", any_choice=True)


def test_setup_check(tmp_path, monkeypatch):
    # Not an Alienware with the interface: nothing to say.
    assert system_check.thermal_mode_check(tmp_path) is None

    # An Alienware whose driver doesn't offer the modes: how to ask for them.
    wmi = tmp_path / "bus" / "wmi" / "devices"
    (wmi / f"{system_check.ALIENWARE_WMAX}-6").mkdir(parents=True)
    check = system_check.thermal_mode_check(tmp_path)
    assert check["status"] == "info" and check["command"].startswith(MODULE_COMMAND)

    # The modes, root-only: the udev rule.
    device = aurora(tmp_path)
    monkeypatch.setattr(system_check.os, "access", lambda path, mode: False)
    check = system_check.thermal_mode_check(tmp_path)
    assert check["status"] == "warn" and check["command"] == RULE_COMMAND

    monkeypatch.setattr(system_check.os, "access", lambda path, mode: path == device / "profile")
    assert system_check.thermal_mode_check(tmp_path)["status"] == "ok"
