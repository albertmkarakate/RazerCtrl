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

Clocks and voltage: with overdrive on in amdgpu (a bit of its ppfeaturemask option, off by
default), the highest core and memory clocks can be moved within the range the card gives, and the
core voltage lowered. The kernel passes any voltage offset on to the card unchecked, and RDNA 2
gives no range for it, so the limit is Ctrl's own: down by LOWEST_OFFSET_MV, never up. LACT resets
the clock table before it applies anything, so undoing a change brings the card's own values back.
A change that's kept is applied again each time LACT starts.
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
FEATURE_MASK = "/sys/module/amdgpu/parameters/ppfeaturemask"
OVERDRIVE_BIT = 0x4000
LOWEST_OFFSET_MV = -150
# Ctrl's settings, by LACT's names for them.
CLOCK_KEYS = {
    "core_clock": "max_core_clock",
    "memory_clock": "max_memory_clock",
    "voltage_offset": "voltage_offset",
}
CLOCK_LABELS = {
    "core_clock": "The highest core clock",
    "memory_clock": "The highest memory clock",
    "voltage_offset": "The voltage offset",
}


class GpuError(Exception):
    pass


def _num(value, lo, hi, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise ValueError(f"{what} must be from {lo:g} to {hi:g}")
    return value


def _error_text(data):
    """LACT's errors as one line: it sends a text, or a description with what caused it."""
    parts = []
    while isinstance(data, dict):
        text = str(data.get("description") or "").strip()
        if text and text not in parts:
            parts.append(text)
        data = data.get("source")
    if isinstance(data, str) and data:
        parts.append(data)
    return ": ".join(parts) or "LACT refused the request"


def overdrive_option(path=FEATURE_MASK):
    """The kernel option that turns overdrive on and leaves the driver's other features as they
    are, or None if the driver's mask can't be read."""
    try:
        with open(path) as f:
            mask = int(f.read().strip(), 0)
    except (OSError, ValueError):
        return None
    return f"amdgpu.ppfeaturemask={mask | OVERDRIVE_BIT:#x}"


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
            raise GpuError(_error_text(reply.get("data")))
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


def _full(entry):
    """A range LACT gives as {"min", "max"}, or None unless both ends are there."""
    if not isinstance(entry, dict):
        return None
    lo, hi = entry.get("min"), entry.get("max")
    if not all(isinstance(v, int) for v in (lo, hi)) or lo >= hi:
        return None
    return lo, hi


def _clocks(info):
    """The clocks and voltage that can be set, from LACT's clock table: {key: {current, min,
    max}}. Only RDNA's kind of table; a setting the card doesn't have is left out."""
    table = (info or {}).get("table") or {}
    value = table.get("value") or {}
    if table.get("type") != "amd" or value.get("kind") != "rdna":
        return {}
    data = value.get("data") or {}
    limits = data.get("od_range") or {}
    out = {}
    for key, now, limit in (
        ("core_clock", "current_sclk_range", "sclk"),
        ("memory_clock", "current_mclk_range", "mclk"),
    ):
        span = _full(limits.get(limit))
        current = (data.get(now) or {}).get("max")
        if span and isinstance(current, int):
            # The highest clock can't go below the lowest one.
            lowest = (data.get(now) or {}).get("min")
            lo = max(span[0], lowest) if isinstance(lowest, int) else span[0]
            if lo < span[1]:
                out[key] = {"current": current, "min": lo, "max": span[1]}
    offset = data.get("voltage_offset")
    if isinstance(offset, int):
        span = _full(limits.get("voltage_offset")) or (LOWEST_OFFSET_MV, 0)
        lo, hi = max(span[0], LOWEST_OFFSET_MV), min(span[1], 0)
        if lo < hi:
            out["voltage_offset"] = {"current": offset, "min": lo, "max": hi}
    return out


class Gpu:
    def __init__(self, link=None, clock=time.monotonic, feature_mask=FEATURE_MASK):
        self.link = link or LactLink()
        self.clock = clock
        self.feature_mask = feature_mask
        self._pending_until = 0.0
        self._defaults = {}  # the card's own clocks, seen while none was set
        # Held while a change is applied and while the settings and clocks are read together, so
        # a clock that's just being set isn't taken for the card's own.
        self._lock = threading.Lock()

    def _clock_settings(self, gpu_id, config):
        """What _clocks gives, with what's set in LACT and the card's own values where known.
        `config` is LACT's, as it stands on the card. Call with the lock held."""
        try:
            clocks = _clocks(self.link.request("device_clocks_info", {"id": gpu_id}))
        except GpuError as e:
            logger.info("The card's clock table: %s", e)
            return {}
        for key, entry in clocks.items():
            entry["set"] = config.get(CLOCK_KEYS[key])
            if key == "voltage_offset":
                entry["default"] = 0
                continue
            if entry["set"] is None:
                self._defaults[(gpu_id, key)] = entry["current"]
            entry["default"] = self._defaults.get((gpu_id, key))
        return clocks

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
            overdrive = bool(info.get("amdgpu_overdrive_enabled"))
            with self._lock:
                config = self.link.request("get_gpu_config", {"id": gpu_id}) or {}
                clocks = self._clock_settings(gpu_id, config) if overdrive else {}
            profiles = self.link.request("list_profiles", {"include_state": False}) or {}
        except GpuError as e:
            return {"available": False, "error": str(e), "enable": ENABLE}
        try:
            modes, active = _modes(self.link.request("device_power_profile_modes", {"id": gpu_id}))
        except GpuError:
            modes, active = [], None
        power = stats.get("power") or {}
        speeds = stats.get("clockspeed") or {}
        vram = stats.get("vram") or {}
        core_mv = (stats.get("voltage") or {}).get("gpu")
        pending = max(0.0, self._pending_until - self.clock())
        return {
            "available": True,
            "error": None,
            "version": info.get("version"),
            "overdrive": overdrive,
            "overdrive_option": None if overdrive else overdrive_option(self.feature_mask),
            "id": gpu_id,
            "name": device.get("name") or "Graphics card",
            "stats": {
                "busy_percent": stats.get("busy_percent"),
                "core_mhz": speeds.get("gpu_clockspeed"),
                "memory_mhz": speeds.get("vram_clockspeed"),
                "core_mv": core_mv if isinstance(core_mv, int) and 0 < core_mv < 0xFFFF else None,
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
            "clocks": clocks,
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
        with self._lock:
            return self._set(changes)

    def _set(self, changes):
        device = self._device()
        gpu_id = device["id"]
        stats = self.link.request("device_stats", {"id": gpu_id}) or {}
        config = dict(self.link.request("get_gpu_config", {"id": gpu_id}) or {})
        clocks = {}
        if any(changes.get(key) is not None for key in CLOCK_KEYS):
            clocks = self._clock_settings(gpu_id, dict(config))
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
            elif key in CLOCK_KEYS:
                if value is None:
                    config.pop(CLOCK_KEYS[key], None)
                    continue
                if key not in clocks:
                    raise ValueError(
                        f"{CLOCK_LABELS[key]} can't be changed: the driver doesn't offer it"
                    )
                span, unit = clocks[key], "mV" if key == "voltage_offset" else "MHz"
                _num(value, span["min"], span["max"], f"{CLOCK_LABELS[key]}, in {unit},")
                if value != int(value):
                    raise ValueError(f"{CLOCK_LABELS[key]} is a whole number of {unit}")
                config[CLOCK_KEYS[key]] = int(value)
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

    def __init__(self, clock=time.monotonic, overdrive=True):
        self.clock = clock
        self.overdrive = overdrive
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
            return {"version": "0.10.1", "amdgpu_overdrive_enabled": self.overdrive}
        if command == "device_clocks_info":
            if not self.overdrive:
                raise GpuError("Clocks table not available")
            # What LACT 0.10.1 gives for a real RX 6700 XT.
            core = self.config.get("max_core_clock", 2529)
            memory = self.config.get("max_memory_clock", 1000)
            data = {
                "current_sclk_range": {"min": 500, "max": core},
                "sclk_offset": None,
                "current_mclk_range": {"min": 97, "max": memory},
                "vddc_curve": [],
                "voltage_offset": self.config.get("voltage_offset", 0),
                "od_range": {
                    "sclk": {"min": 500, "max": 2800},
                    "sclk_offset": None,
                    "mclk": {"min": 674, "max": 1075},
                    "curve_sclk_points": [],
                    "curve_voltage_points": [],
                    "voltage_offset": None,
                },
            }
            table = {"type": "amd", "value": {"kind": "rdna", "data": data}}
            return {"max_sclk": core, "max_mclk": memory, "table": table}
        if command == "device_stats":
            cap = self.config.get("power_cap", 186.0)
            return {
                "busy_percent": 3,
                "clockspeed": {"gpu_clockspeed": 500, "vram_clockspeed": 96},
                "voltage": {"gpu": 887 + self.config.get("voltage_offset", 0)},
                "power": {
                    "average": 9.0,
                    "cap_current": cap,
                    "cap_min": 174.0,
                    "cap_max": 213.0 if self.overdrive else 186.0,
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
