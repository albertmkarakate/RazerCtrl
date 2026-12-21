import json
import socket
import threading
import time

import pytest

from src.gpu_lact import ENABLE, Gpu, GpuError, LactLink, MockLactLink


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
    assert state["overdrive"] is False
    assert state["stats"]["temps"] == {"edge": 41, "junction": 44, "mem": 46}
    assert state["power_cap"] == {
        "current": 186.0,
        "min": 174.0,
        "max": 186.0,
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
