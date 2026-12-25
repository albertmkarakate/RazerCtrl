import json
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
    modes = ThermalModes(tmp_path, path=tmp_path / "kept.json")
    state = modes.state()
    # Custom hands the fans to settings of its own, which Ctrl doesn't set.
    assert state == {
        "available": True,
        "driver": "alienware-wmi",
        "profile": "balanced-performance",
        "choices": ["quiet", "balanced", "balanced-performance"],
        "writable": True,
        "remembered": None,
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


def test_the_picked_mode_is_kept_for_after_a_restart(tmp_path, monkeypatch):
    device = aurora(tmp_path)
    kept = tmp_path / "config" / "thermal_mode.json"
    modes = ThermalModes(tmp_path, path=kept)
    assert modes.restore() is None  # nothing picked yet

    modes.set("quiet", remember=True)
    assert modes.state()["remembered"] == "quiet"
    assert json.loads(kept.read_text()) == {"profile": "quiet"}
    modes.set("balanced")  # an app rule: not kept
    assert modes.remembered() == "quiet"
    assert modes.restore() is None  # a mode is on: left alone
    assert (device / "profile").read_text() == "balanced"

    # The firmware went back to Custom, as it can after a restart: the picked mode goes back.
    (device / "profile").write_text("custom")
    assert modes.restore() == "quiet"
    assert (device / "profile").read_text() == "quiet"

    # Not when it can't be: root-only, a mode this firmware lacks, or a damaged file.
    (device / "profile").write_text("custom")
    monkeypatch.setattr("src.thermal_modes.os.access", lambda path, mode: False)
    assert modes.restore() is None
    monkeypatch.undo()
    for bad in ('{"profile": "performance"}', '{"profile": "custom"}', "[1]", "{"):
        kept.write_text(bad)
        assert modes.restore() is None
    assert (device / "profile").read_text() == "custom"
    assert modes.state()["remembered"] is None


def test_no_modes_and_root_only(tmp_path, monkeypatch):
    nothing = ThermalModes(tmp_path, path=tmp_path / "kept.json")
    assert nothing.state() == {"available": False}
    (tmp_path / "kept.json").write_text('{"profile": "quiet"}')
    assert nothing.restore() is None
    with pytest.raises(ThermalError, match="offers no thermal modes"):
        ThermalModes(tmp_path, path=tmp_path / "kept.json").set("quiet")

    aurora(tmp_path)

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "write_text", refuse)
    with pytest.raises(ThermalError, match="Only root") as e:
        ThermalModes(tmp_path, path=tmp_path / "kept.json").set("quiet")
    assert RULE_COMMAND in str(e.value)


def test_mock():
    mock = MockThermalModes()
    assert mock.state()["profile"] == "balanced-performance"
    mock.set("quiet")
    assert mock.state()["profile"] == "quiet"
    with pytest.raises(ValueError):
        mock.set("custom")
    mock.set("custom", any_choice=True)
    assert mock.restore() is None
    mock.set("quiet", remember=True)
    mock.set("custom", any_choice=True)
    assert mock.restore() == "quiet" and mock.state()["remembered"] == "quiet"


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
