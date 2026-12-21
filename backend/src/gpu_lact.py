"""The graphics card, through LACT's daemon (lactd).

LACT runs as root and answers on /run/lactd.sock to its admin group (wheel or sudo), so Ctrl,
running as the user, can read the card and change it without a password once LACT's service is on
(`sudo systemctl enable --now lactd`). Requests are one JSON object per line, each answered with
{"status": "ok" | "error", "data": ...}.

Settings: the power limit, performance level, power profile and fan. amdgpu takes a power profile
only on the Manual level, so choosing one sets Manual, and choosing Auto, Low or High drops it.
Each change goes through
LACT's own check: it's applied, and put back after a few seconds (5 by default) unless confirmed,
so a setting that hangs the screen undoes itself. Ctrl asks Keep or Undo.

Profiles: LACT keeps named GPU profiles. An app rule *holds* one while its game runs; LACT ends a
hold when the connection that took it closes, and puts back what was on before, so the card
can't be left on a game's profile if Ctrl stops.
"""

import json
import logging
import socket
import threading
import time

logger = logging.getLogger(__name__)

SOCKET = "/run/lactd.sock"
ENABLE = "sudo systemctl enable --now lactd"
LEVELS = ("auto", "low", "high")
FAN_MODES = ("auto", "static", "curve")
FAN_TEMPS = (40, 50, 60, 70, 80)
MAX_NAME = 64


class GpuError(Exception):
    pass


def _num(value, lo, hi, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise ValueError(f"{what} must be from {lo:g} to {hi:g}")
    return value


def check_profile_name(name):
    name = str(name or "").strip()
    if not name or len(name) > MAX_NAME or any(c in name for c in "\n\r\t"):
        raise ValueError(f"A GPU profile needs a name of up to {MAX_NAME} characters")
    return name


class LactLink:
    """lactd's socket. Each request opens its own connection, except holds, which keep theirs
    open for as long as they last."""

    def __init__(self, path=SOCKET, timeout=10):
        self.path = path
        self.timeout = timeout
        self._holds = {}
        self._lock = threading.Lock()

    def _connect(self):
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(self.timeout)
        try:
            conn.connect(self.path)
        except FileNotFoundError as e:
            conn.close()
            raise GpuError(f"LACT isn't running. Turn it on with: {ENABLE}") from e
        except PermissionError as e:
            conn.close()
            raise GpuError("LACT refused the connection: you need to be in its admin group") from e
        except OSError as e:
            conn.close()
            raise GpuError(f"Can't reach LACT: {e}") from e
        return conn

    @staticmethod
    def _exchange(conn, command, args):
        request = {"command": command}
        if args is not None:
            request["args"] = args
        conn.sendall(json.dumps(request).encode() + b"\n")
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(65536)
            if not chunk:
                raise GpuError("LACT closed the connection")
            data += chunk
        reply = json.loads(data)
        if reply.get("status") != "ok":
            detail = reply.get("data")
            raise GpuError(str(detail if detail is not None else "LACT refused the request"))
        return reply.get("data")

    def request(self, command, args=None):
        conn = self._connect()
        try:
            return self._exchange(conn, command, args)
        except (OSError, ValueError) as e:
            raise GpuError(f"LACT didn't answer: {e}") from e
        finally:
            conn.close()

    def hold(self, name):
        conn = self._connect()
        try:
            cookie = int(self._exchange(conn, "hold_profile", {"name": name}))
        except (OSError, ValueError, GpuError) as e:
            conn.close()
            raise GpuError(str(e)) from e
        with self._lock:
            self._holds[cookie] = conn
        return cookie

    def release(self, cookie):
        with self._lock:
            conn = self._holds.pop(cookie, None)
        if conn is None:
            return
        try:
            self._exchange(conn, "release_profile", {"cookie": cookie})
        except (OSError, ValueError, GpuError) as e:
            logger.info("GPU profile hold %s: %s", cookie, e)
        finally:
            conn.close()


def _temps(raw):
    temps = {}
    for name, entry in (raw or {}).items():
        current = entry.get("current") if isinstance(entry, dict) else None
        if isinstance(current, (int, float)):
            temps[name] = round(current)
    return temps


def _modes(raw):
    """LACT's power profile table as [{index, name}] and the active index. CUSTOM is left out:
    it needs tuning values of its own, which Ctrl doesn't set."""
    if not isinstance(raw, dict):
        return [], None
    modes = raw.get("modes")
    out = []
    if isinstance(modes, dict):
        for index, mode in modes.items():
            name = mode.get("name") if isinstance(mode, dict) else mode
            if str(name).upper() != "CUSTOM":
                out.append({"index": int(index), "name": str(name)})
    elif isinstance(modes, list):
        for i, mode in enumerate(modes):
            name = mode.get("name") if isinstance(mode, dict) else mode
            if str(name).upper() != "CUSTOM":
                out.append({"index": i, "name": str(name)})
    active = raw.get("active")
    return sorted(out, key=lambda m: m["index"]), active if isinstance(active, int) else None


def _fan(config, stats_fan):
    settings = config.get("fan_control_settings") or {}
    curve = settings.get("curve") or {}
    points = []
    for temp in FAN_TEMPS:
        value = curve.get(str(temp), curve.get(temp))
        points.append({"temp": temp, "percent": None if value is None else round(value * 100)})
    mode = "auto"
    if config.get("fan_control_enabled"):
        mode = "static" if settings.get("mode") == "static" else "curve"
    static = settings.get("static_speed")
    return {
        "mode": mode,
        "static_percent": round(static * 100) if isinstance(static, (int, float)) else 50,
        "curve": points,
        "rpm": stats_fan.get("speed_current"),
        "percent": (
            round(stats_fan["pwm_current"] / 255 * 100)
            if isinstance(stats_fan.get("pwm_current"), (int, float))
            else None
        ),
    }


class Gpu:
    def __init__(self, link=None, clock=time.monotonic):
        self.link = link or LactLink()
        self.clock = clock
        self._pending_until = 0.0

    def _device(self):
        devices = self.link.request("list_devices") or []
        if not devices:
            raise GpuError("LACT found no graphics card")
        dedicated = [d for d in devices if d.get("device_type") == "Dedicated"]
        return (dedicated or devices)[0]

    def state(self):
        try:
            device = self._device()
            gpu_id = device["id"]
            info = self.link.request("system_info") or {}
            stats = self.link.request("device_stats", {"id": gpu_id}) or {}
            config = self.link.request("get_gpu_config", {"id": gpu_id}) or {}
            profiles = self.link.request("list_profiles", {"include_state": False}) or {}
        except GpuError as e:
            return {"available": False, "error": str(e), "enable": ENABLE}
        try:
            modes, active = _modes(self.link.request("device_power_profile_modes", {"id": gpu_id}))
        except GpuError:
            modes, active = [], None
        power = stats.get("power") or {}
        clocks = stats.get("clockspeed") or {}
        vram = stats.get("vram") or {}
        pending = max(0.0, self._pending_until - self.clock())
        return {
            "available": True,
            "error": None,
            "version": info.get("version"),
            "overdrive": bool(info.get("amdgpu_overdrive_enabled")),
            "id": gpu_id,
            "name": device.get("name") or "Graphics card",
            "stats": {
                "busy_percent": stats.get("busy_percent"),
                "core_mhz": clocks.get("gpu_clockspeed"),
                "memory_mhz": clocks.get("vram_clockspeed"),
                "power_w": power.get("average") or power.get("current"),
                "temps": _temps(stats.get("temps")),
                "vram_used": vram.get("used"),
                "vram_total": vram.get("total"),
            },
            "power_cap": {
                "current": power.get("cap_current"),
                "min": power.get("cap_min"),
                "max": power.get("cap_max"),
                "default": power.get("cap_default"),
                "set": config.get("power_cap"),
            },
            "performance_level": stats.get("performance_level"),
            "level_set": config.get("performance_level"),
            "power_profile": {"modes": modes, "active": active},
            "fan": _fan(config, stats.get("fan") or {}),
            "profiles": {
                "names": list((profiles.get("profiles") or {}).keys()),
                "current": profiles.get("current_profile"),
                "auto_switch": bool(profiles.get("auto_switch")),
            },
            "pending_seconds": round(pending, 1),
        }

    def set(self, changes):
        """Change the card's settings. Returns {"revert_in": seconds}: confirm() keeps them."""
        if not isinstance(changes, dict) or not changes:
            raise ValueError("Nothing to change")
        device = self._device()
        gpu_id = device["id"]
        stats = self.link.request("device_stats", {"id": gpu_id}) or {}
        config = dict(self.link.request("get_gpu_config", {"id": gpu_id}) or {})
        for key, value in changes.items():
            if key == "power_cap":
                if value is None:
                    config.pop("power_cap", None)
                else:
                    power = stats.get("power") or {}
                    lo, hi = power.get("cap_min") or 0, power.get("cap_max")
                    if not hi:
                        raise ValueError("This card's power limit can't be changed")
                    config["power_cap"] = float(_num(value, lo, hi, "The power limit"))
            elif key == "performance_level":
                if value not in LEVELS:
                    raise ValueError("The performance level is auto, low or high")
                if changes.get("power_profile") is not None:
                    raise ValueError(
                        "A power profile needs the Manual level, so it can't be set with Auto,"
                        " Low or High"
                    )
                config["performance_level"] = value
                config.pop("power_profile_mode_index", None)
            elif key == "power_profile":
                if value is None:
                    config.pop("power_profile_mode_index", None)
                    if config.get("performance_level") == "manual":
                        config["performance_level"] = "auto"
                else:
                    raw = self.link.request("device_power_profile_modes", {"id": gpu_id})
                    indexes = {m["index"] for m in _modes(raw)[0]}
                    if value not in indexes:
                        raise ValueError("Pick one of the card's power profiles")
                    config["power_profile_mode_index"] = value
                    config["performance_level"] = "manual"
            elif key == "fan":
                self._fan(config, value)
            else:
                raise ValueError(f"Unknown GPU setting: {key}")
        seconds = self.link.request("set_gpu_config", {"id": gpu_id, "config": config})
        seconds = seconds if isinstance(seconds, (int, float)) else 5
        self._pending_until = self.clock() + seconds
        return {"revert_in": seconds}

    @staticmethod
    def _fan(config, fan):
        if not isinstance(fan, dict) or fan.get("mode") not in FAN_MODES:
            raise ValueError("The fan is auto, static or curve")
        if fan["mode"] == "auto":
            config["fan_control_enabled"] = False
            return
        settings = dict(config.get("fan_control_settings") or {})
        settings.setdefault("temperature_key", "edge")
        settings.setdefault("interval_ms", 500)
        settings.setdefault(
            "curve", {str(t): s for t, s in zip(FAN_TEMPS, (0.3, 0.35, 0.5, 0.75, 1.0))}
        )
        if fan["mode"] == "static":
            percent = _num(fan.get("percent"), 20, 100, "The fan speed")
            settings.update(mode="static", static_speed=percent / 100)
        else:
            points = fan.get("curve")
            if not isinstance(points, list) or len(points) != len(FAN_TEMPS):
                raise ValueError("A fan curve has a speed for 40, 50, 60, 70 and 80 °C")
            speeds = [_num(p, 0, 100, "Each fan speed") for p in points]
            if speeds != sorted(speeds) or speeds[-1] < 50:
                raise ValueError(
                    "A fan curve can't slow down as it gets hotter, and ends at 50% or more"
                )
            settings.update(
                mode="curve", curve={str(t): s / 100 for t, s in zip(FAN_TEMPS, speeds)}
            )
        config["fan_control_enabled"] = True
        config["fan_control_settings"] = settings

    def confirm(self, keep):
        self.link.request("confirm_pending_config", {"command": "confirm" if keep else "revert"})
        self._pending_until = 0.0

    def set_profile(self, name):
        """Switch LACT to a profile (None: its default settings). LACT resets the card to its
        own defaults first, then applies the profile."""
        name = None if name is None else check_profile_name(name)
        self.link.request("set_profile", {"name": name, "auto_switch": False})

    def create_profile(self, name):
        """A new profile starting from the default settings, which becomes the current one."""
        name = check_profile_name(name)
        self.link.request("create_profile", {"name": name, "base": "default"})
        self.link.request("set_profile", {"name": name, "auto_switch": False})

    def delete_profile(self, name):
        self.link.request("delete_profile", {"name": check_profile_name(name)})

    # For app rules: LACT ends a hold if Ctrl's connection goes away.
    def hold_profile(self, name):
        return self.link.hold(check_profile_name(name))

    def release_profile(self, cookie):
        self.link.release(cookie)


class MockLactLink:
    """An in-memory lactd with an RX 6700 XT, for mock mode and tests."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.config = {}
        self.saved = {}
        self.pending = None
        self.profiles = {}
        self.current = None
        self.holds = {}
        self._next = 1
        self.requests = []

    def _expire(self):
        if self.pending and self.clock() >= self.pending[0]:
            self.config = self.pending[1]
            self.pending = None

    def request(self, command, args=None):
        self._expire()
        self.requests.append((command, args))
        gid = "1002:73DF-mock"
        if command == "list_devices":
            return [{"id": gid, "name": "AMD Radeon RX 6700 XT (mock)", "device_type": "Dedicated"}]
        if command == "system_info":
            return {"version": "0.10.1", "amdgpu_overdrive_enabled": False}
        if command == "device_stats":
            cap = self.config.get("power_cap", 186.0)
            return {
                "busy_percent": 3,
                "clockspeed": {"gpu_clockspeed": 500, "vram_clockspeed": 96},
                "power": {
                    "average": 9.0,
                    "cap_current": cap,
                    "cap_min": 174.0,
                    "cap_max": 186.0,
                    "cap_default": 186.0,
                },
                "temps": {
                    "edge": {"current": 41.0},
                    "junction": {"current": 44.0},
                    "mem": {"current": 46.0},
                },
                "fan": {"speed_current": 0, "pwm_current": 0},
                "vram": {"used": 900 << 20, "total": 12 << 30},
                "performance_level": self.config.get("performance_level", "high"),
            }
        if command == "get_gpu_config":
            return json.loads(json.dumps(self.config)) or None
        if command == "device_power_profile_modes":
            names = [
                "BOOTUP_DEFAULT",
                "3D_FULL_SCREEN",
                "POWER_SAVING",
                "VIDEO",
                "VR",
                "COMPUTE",
                "CUSTOM",
            ]
            active = self.config.get("power_profile_mode_index", 0)
            return {"modes": {str(i): {"name": n} for i, n in enumerate(names)}, "active": active}
        if command == "list_profiles":
            return {
                "profiles": {n: None for n in self.profiles},
                "current_profile": self.current,
                "auto_switch": False,
            }
        if command == "set_gpu_config":
            if self.pending:
                raise GpuError("There is an unconfirmed configuration change pending")
            config = args["config"]
            if config.get("power_profile_mode_index") is not None and (
                config.get("performance_level") != "manual"
            ):
                # What lactd says, as amdgpu refuses it.
                raise GpuError(
                    "could not apply settings: Performance level has to be set to `manual` to use"
                    " power profile modes"
                )
            self.pending = (self.clock() + 5, self.config)
            self.config = config
            return 5
        if command == "confirm_pending_config":
            if not self.pending:
                raise GpuError("No pending config changes")
            if args["command"] == "revert":
                self.config = self.pending[1]
            self.pending = None
            return None
        if command == "set_profile":
            if self.holds:
                raise GpuError("Cannot change profile while a hold is active")
            self.current = args["name"]
            return None
        if command == "create_profile":
            self.profiles[args["name"]] = {}
            return None
        if command == "delete_profile":
            self.profiles.pop(args["name"], None)
            return None
        raise GpuError(f"unknown variant `{command}`")

    def hold(self, name):
        if name not in self.profiles:
            raise GpuError(f"Profile {name} not found")
        cookie, self._next = self._next, self._next + 1
        self.holds[cookie] = (name, self.current)
        self.current = name
        return cookie

    def release(self, cookie):
        held = self.holds.pop(cookie, None)
        if held and not self.holds:
            self.current = held[1]
