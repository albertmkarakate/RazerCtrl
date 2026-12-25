import json
import socket
import threading
import time

import pytest

from src.gpu_lact import ENABLE, Gpu, GpuError, LactLink, MockLactLink, overdrive_option


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class FakeLactd:
    """A lactd on a real Unix socket: one JSON request per line, one reply per line."""

    def __init__(self, path):
        self.path = str(path)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(self.path)
        self.server.listen()
        self.seen = []
        self.open = 0
        self.lock = threading.Lock()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def wait_open(self, count):
        """Whether exactly `count` connections are open within two seconds."""
        for _ in range(200):
            with self.lock:
                if self.open == count:
                    return True
            time.sleep(0.01)
        return False

    def _client(self, conn):
        buf = b""
        with self.lock:
            self.open += 1
        with conn:
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    with self.lock:
                        self.open -= 1
                    return
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    request = json.loads(line)
                    self.seen.append(request)
                    if request["command"] == "ping":
                        reply = {"status": "ok", "data": None}
                    elif request["command"] == "hold_profile":
                        reply = {"status": "ok", "data": 7}
                    elif request["command"] == "release_profile":
                        reply = {"status": "ok", "data": None}
                    elif request["command"] == "device_clocks_info":
                        # As LACT 0.10.1 answers with overdrive off.
                        cause = {"description": "io error: No such file", "source": None}
                        data = {"description": "Clocks table not available", "source": cause}
                        reply = {"status": "error", "data": data}
                    else:
                        reply = {"status": "error", "data": "unknown variant"}
                    conn.sendall(json.dumps(reply).encode() + b"\n")

    def close(self):
        self.server.close()


def test_the_socket_protocol(tmp_path):
    lactd = FakeLactd(tmp_path / "lactd.sock")
    try:
        link = LactLink(lactd.path, timeout=2)
        assert link.request("ping") is None
        assert lactd.seen == [{"command": "ping"}]
        with pytest.raises(GpuError, match="unknown variant"):
            link.request("nope", {"id": "x"})
        assert lactd.seen[-1] == {"command": "nope", "args": {"id": "x"}}
        # An error with a cause reads as one line.
        with pytest.raises(GpuError) as refused:
            link.request("device_clocks_info", {"id": "x"})
        assert str(refused.value) == "Clocks table not available: io error: No such file"

        # A hold keeps its connection open until it's released.
        assert lactd.wait_open(0)  # the one-off requests' connections have closed
        assert link.hold("Gaming") == 7
        time.sleep(0.1)
        assert lactd.wait_open(1)
        link.release(7)
        assert lactd.wait_open(0)
        assert lactd.seen[-2:] == [
            {"command": "hold_profile", "args": {"name": "Gaming"}},
            {"command": "release_profile", "args": {"cookie": 7}},
        ]
        link.release(7)  # already gone: nothing happens
    finally:
        lactd.close()


def test_lact_not_running(tmp_path):
    gpu = Gpu(LactLink(str(tmp_path / "missing.sock")))
    state = gpu.state()
    assert state == {
        "available": False,
        "error": f"LACT isn't running. Turn it on with: {ENABLE}",
        "enable": ENABLE,
    }


def test_state():
    gpu = Gpu(MockLactLink())
    state = gpu.state()
    assert state["available"] and state["name"] == "AMD Radeon RX 6700 XT (mock)"
    assert state["overdrive"] is True and state["overdrive_option"] is None
    assert state["stats"]["core_mv"] == 887
    assert state["stats"]["temps"] == {"edge": 41, "junction": 44, "mem": 46}
    assert state["power_cap"] == {
        "current": 186.0,
        "min": 174.0,
        "max": 213.0,
        "default": 186.0,
        "set": None,
    }
    assert state["performance_level"] == "high"
    assert state["power_profile"]["modes"][1] == {"index": 1, "name": "3D_FULL_SCREEN"}
    # CUSTOM needs tuning values of its own, so it isn't offered.
    assert [m["name"] for m in state["power_profile"]["modes"]][-1] == "COMPUTE"
    assert state["fan"]["mode"] == "auto"
    assert state["profiles"] == {"names": [], "current": None, "auto_switch": False}
    assert state["pending_seconds"] == 0


def test_changes_are_checked_and_confirmed():
    clock = Clock()
    lact = MockLactLink(clock)
    gpu = Gpu(lact, clock=clock)
    # A power profile takes the Manual level with it: amdgpu takes one on no other level.
    assert gpu.set({"power_cap": 180, "power_profile": 1}) == {"revert_in": 5}
    assert lact.config == {
        "power_cap": 180.0,
        "performance_level": "manual",
        "power_profile_mode_index": 1,
    }
    assert gpu.state()["pending_seconds"] == 5
    # One change at a time, as LACT allows.
    with pytest.raises(GpuError, match="unconfirmed"):
        gpu.set({"power_cap": 178})
    gpu.confirm(True)
    assert lact.pending is None and gpu.state()["power_cap"]["set"] == 180.0
    assert gpu.state()["performance_level"] == "manual"
    assert gpu.state()["power_profile"]["active"] == 1

    gpu.set({"power_cap": 176})
    gpu.confirm(False)
    assert lact.config["power_cap"] == 180.0

    # Auto, Low or High drops the power profile, which they can't have.
    gpu.set({"performance_level": "auto"})
    gpu.confirm(True)
    assert lact.config == {"power_cap": 180.0, "performance_level": "auto"}

    # Not confirmed in time: LACT puts it back by itself.
    gpu.set({"performance_level": "low"})
    clock.now += 6
    assert gpu.state()["performance_level"] == "auto" and gpu.state()["pending_seconds"] == 0

    for changes, message in [
        ({"power_cap": 300}, "power limit"),
        ({"power_cap": 150}, "power limit"),
        ({"performance_level": "manual"}, "auto, low or high"),
        ({"performance_level": "high", "power_profile": 2}, "needs the Manual level"),
        ({"power_profile": 9}, "power profiles"),
        ({"power_profile": 6}, "power profiles"),
        ({"fan": {"mode": "fast"}}, "auto, static or curve"),
        ({"fan": {"mode": "static", "percent": 5}}, "fan speed"),
        ({"fan": {"mode": "curve", "curve": [80, 60, 50, 40, 100]}}, "slow down"),
        ({"fan": {"mode": "curve", "curve": [10, 20, 30, 40, 45]}}, "50% or more"),
        ({"clock": 2600}, "Unknown GPU setting"),
        ({}, "Nothing to change"),
    ]:
        with pytest.raises(ValueError, match=message):
            gpu.set(changes)
    assert lact.pending is None  # nothing refused was sent


def test_clocks_and_voltage():
    clock = Clock()
    lact = MockLactLink(clock)
    gpu = Gpu(lact, clock=clock)
    core = {"current": 2529, "min": 500, "max": 2800, "set": None, "default": 2529}
    memory = {"current": 1000, "min": 674, "max": 1075, "set": None, "default": 1000}
    # The card gives no range for the voltage, so it's Ctrl's own, and only ever down.
    offset = {"current": 0, "min": -150, "max": 0, "set": None, "default": 0}
    assert gpu.state()["clocks"] == {
        "core_clock": core,
        "memory_clock": memory,
        "voltage_offset": offset,
    }

    gpu.set({"core_clock": 2600, "memory_clock": 1050, "voltage_offset": -50})
    assert lact.config == {
        "max_core_clock": 2600,
        "max_memory_clock": 1050,
        "voltage_offset": -50,
    }
    clocks = gpu.state()["clocks"]
    # The card's own values are still known while others are set.
    assert clocks["core_clock"] == {**core, "current": 2600, "set": 2600}
    assert clocks["memory_clock"] == {**memory, "current": 1050, "set": 1050}
    assert clocks["voltage_offset"] == {**offset, "current": -50, "set": -50}
    assert gpu.state()["stats"]["core_mv"] == 837
    clock.now += 6  # not kept: LACT puts it back
    assert lact.request("get_gpu_config") is None
    assert gpu.state()["clocks"]["core_clock"] == core

    gpu.set({"core_clock": 2600, "power_cap": 200})
    gpu.confirm(True)
    # Resetting one clock while setting another doesn't take the old one for the card's own.
    gpu.set({"core_clock": None, "memory_clock": 1020})
    gpu.confirm(True)
    assert lact.config == {"power_cap": 200.0, "max_memory_clock": 1020}
    assert gpu.state()["clocks"]["core_clock"] == core
    assert gpu.state()["clocks"]["memory_clock"]["default"] == 1000

    # A restarted app finds clocks set, and says so without guessing the card's own.
    assert Gpu(lact).state()["clocks"]["memory_clock"] == {
        **memory,
        "current": 1020,
        "set": 1020,
        "default": None,
    }

    sent = len([c for c, _ in lact.requests if c == "set_gpu_config"])
    for changes, message in [
        ({"core_clock": 2801}, "highest core clock, in MHz, must be from 500 to 2800"),
        ({"core_clock": 499}, "highest core clock"),
        ({"core_clock": 2600.5}, "whole number of MHz"),
        ({"core_clock": True}, "highest core clock"),
        ({"core_clock": "2600"}, "highest core clock"),
        ({"memory_clock": 1076}, "highest memory clock, in MHz, must be from 674 to 1075"),
        ({"voltage_offset": 1}, "voltage offset, in mV, must be from -150 to 0"),
        ({"voltage_offset": -151}, "voltage offset"),
        ({"voltage_offset": float("nan")}, "voltage offset"),
        ({"voltage_offset": -50, "core_clock": 9999}, "highest core clock"),
    ]:
        with pytest.raises(ValueError, match=message):
            gpu.set(changes)
    assert len([c for c, _ in lact.requests if c == "set_gpu_config"]) == sent


def test_clocks_only_where_the_card_has_them():
    lact = MockLactLink()
    gpu = Gpu(lact)
    real = lact.request
    table = real("device_clocks_info")["table"]["value"]
    answer = {"table": {"type": "amd", "value": table}}
    lact.request = lambda command, args=None: (
        json.loads(json.dumps(answer)) if command == "device_clocks_info" else real(command, args)
    )

    # A card that gives a voltage range: Ctrl's limits still hold.
    table["data"]["od_range"]["voltage_offset"] = {"min": -200, "max": 200}
    offset = gpu.state()["clocks"]["voltage_offset"]
    assert (offset["min"], offset["max"]) == (-150, 0)
    table["data"]["od_range"]["voltage_offset"] = {"min": -75, "max": 0}
    assert gpu.state()["clocks"]["voltage_offset"]["min"] == -75

    # RDNA 4 moves its core clock by an offset instead, and some firmware has no voltage offset.
    table["data"]["od_range"]["sclk"] = None
    table["data"]["voltage_offset"] = None
    assert list(gpu.state()["clocks"]) == ["memory_clock"]
    with pytest.raises(ValueError, match="voltage offset can't be changed"):
        gpu.set({"voltage_offset": -25})

    table["kind"] = "gcn"  # a table of another shape
    assert gpu.state()["clocks"] == {}
    answer["table"] = None
    assert gpu.state()["clocks"] == {}


def test_overdrive_off(tmp_path):
    mask = tmp_path / "ppfeaturemask"
    mask.write_text("0xfff7bfff\n")
    lact = MockLactLink(overdrive=False)
    gpu = Gpu(lact, feature_mask=str(mask))
    state = gpu.state()
    assert state["overdrive"] is False and state["clocks"] == {}
    # Only overdrive's bit is added: the driver's other features stay as they are.
    assert state["overdrive_option"] == "amdgpu.ppfeaturemask=0xfff7ffff"
    assert state["power_cap"]["max"] == 186.0
    with pytest.raises(ValueError, match="core clock can't be changed"):
        gpu.set({"core_clock": 2600})
    assert lact.pending is None
    assert overdrive_option(str(tmp_path / "missing")) is None


def test_the_cards_own_clocks_arent_learned_mid_change():
    """LACT moves the clocks first and saves its settings after. A page asking for the state in
    between waits, or it would take the new clock for the card's own."""
    lact = MockLactLink()
    gpu = Gpu(lact)
    real = lact.request
    applying, finish = threading.Event(), threading.Event()

    def request(command, args=None):
        if command == "set_gpu_config":
            applying.set()
            finish.wait(2)
        reply = real(command, args)
        if command == "device_clocks_info" and applying.is_set():
            reply["table"]["value"]["data"]["current_sclk_range"]["max"] = 2650
        return reply

    lact.request = request
    change = threading.Thread(target=gpu.set, args=({"core_clock": 2650},))
    change.start()
    assert applying.wait(2)
    states = []
    page = threading.Thread(target=lambda: states.append(gpu.state()))
    page.start()
    page.join(0.1)
    finish.set()
    change.join(2)
    page.join(2)
    core = states[0]["clocks"]["core_clock"]
    assert (core["current"], core["set"], core["default"]) == (2650, 2650, 2529)


def test_power_profile_off_goes_back_to_auto():
    lact = MockLactLink()
    gpu = Gpu(lact)
    gpu.set({"power_profile": 2})
    gpu.confirm(True)
    gpu.set({"power_profile": None})
    gpu.confirm(True)
    assert lact.config == {"performance_level": "auto"}


def test_fan_settings():
    lact = MockLactLink()
    gpu = Gpu(lact)
    gpu.set({"fan": {"mode": "static", "percent": 60}})
    gpu.confirm(True)
    assert lact.config["fan_control_enabled"] is True
    settings = lact.config["fan_control_settings"]
    assert settings["mode"] == "static" and settings["static_speed"] == 0.6
    assert settings["temperature_key"] == "edge" and settings["interval_ms"] == 500
    assert gpu.state()["fan"]["mode"] == "static" and gpu.state()["fan"]["static_percent"] == 60

    gpu.set({"fan": {"mode": "curve", "curve": [20, 30, 50, 70, 100]}})
    gpu.confirm(True)
    fan = gpu.state()["fan"]
    assert fan["mode"] == "curve"
    assert [p["percent"] for p in fan["curve"]] == [20, 30, 50, 70, 100]

    gpu.set({"fan": {"mode": "auto"}})
    gpu.confirm(True)
    assert gpu.state()["fan"]["mode"] == "auto"


def test_profiles():
    lact = MockLactLink()
    gpu = Gpu(lact)
    gpu.create_profile("Gaming")
    assert gpu.state()["profiles"] == {
        "names": ["Gaming"],
        "current": "Gaming",
        "auto_switch": False,
    }
    gpu.set_profile(None)
    assert gpu.state()["profiles"]["current"] is None
    cookie = gpu.hold_profile("Gaming")
    assert gpu.state()["profiles"]["current"] == "Gaming"
    with pytest.raises(GpuError, match="hold is active"):
        gpu.set_profile(None)
    gpu.release_profile(cookie)
    assert gpu.state()["profiles"]["current"] is None
    with pytest.raises(ValueError):
        gpu.create_profile(" ")
    gpu.delete_profile("Gaming")
    assert gpu.state()["profiles"]["names"] == []
