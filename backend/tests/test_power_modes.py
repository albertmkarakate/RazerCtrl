import pytest

from src.power_modes import MockLink, PowerModeError, PowerModes, read_cpu


def fake_sys(tmp_path):
    cpu = tmp_path / "devices" / "system" / "cpu"
    policy = cpu / "cpu0" / "cpufreq"
    policy.mkdir(parents=True)
    (cpu / "amd_pstate").mkdir()
    (cpu / "cpufreq").mkdir()
    for name, value in {
        "scaling_driver": "amd-pstate-epp",
        "scaling_governor": "powersave",
        "energy_performance_preference": "balance_performance",
        "cpuinfo_max_freq": "4853585",
    }.items():
        (policy / name).write_text(value + "\n")
    (cpu / "amd_pstate" / "status").write_text("active\n")
    (cpu / "cpufreq" / "boost").write_text("1\n")
    return tmp_path


def test_cpu_readings(tmp_path):
    assert read_cpu(fake_sys(tmp_path)) == {
        "driver": "amd-pstate-epp",
        "mode": "active",
        "governor": "powersave",
        "epp": "balance_performance",
        "boost": True,
        "max_mhz": 4853,
    }
    # A machine without cpufreq shows nothing rather than failing.
    assert read_cpu(tmp_path / "none") == {
        "driver": None,
        "mode": None,
        "governor": None,
        "epp": None,
        "boost": None,
        "max_mhz": None,
    }


def test_state_set_and_holds(tmp_path):
    link = MockLink("balanced")
    modes = PowerModes(link, root=fake_sys(tmp_path))
    state = modes.state()
    assert state["available"] and state["profile"] == "balanced"
    assert state["holdable"] == ["performance", "power-saver"]
    assert state["cpu"]["epp"] == "balance_performance"

    assert modes.set("performance")["profile"] == "performance"
    with pytest.raises(ValueError):
        modes.set("turbo")

    cookie = modes.hold("power-saver", "Game (Ctrl app rule)")
    held = modes.state()
    assert held["profile"] == "power-saver"
    assert held["holds"] == [
        {"profile": "power-saver", "reason": "Game (Ctrl app rule)", "app": "Ctrl"}
    ]
    with pytest.raises(ValueError):
        modes.hold("balanced", "x")  # power-profiles-daemon only holds the other two

    modes.release(cookie)
    assert modes.state()["profile"] == "performance"
    # Choosing a mode by hand ends every hold; releasing one that's gone is fine.
    cookie = modes.hold("performance", "x")
    modes.set("balanced")
    assert modes.state()["holds"] == []
    modes.release(cookie)


def test_unavailable(tmp_path):
    class Gone:
        def read(self):
            raise PowerModeError("power-profiles-daemon isn't running")

    state = PowerModes(Gone(), root=tmp_path).state()
    assert state["available"] is False
    assert state["error"] == "power-profiles-daemon isn't running"
    assert state["choices"] == [] and state["holdable"] == []


def test_a_mode_the_machine_lacks_is_refused(tmp_path):
    class TwoModes(MockLink):
        def read(self):
            state = super().read()
            state["choices"] = ["power-saver", "balanced"]
            return state

    with pytest.raises(ValueError, match="power-saver, balanced"):
        PowerModes(TwoModes(), root=tmp_path).set("performance")
