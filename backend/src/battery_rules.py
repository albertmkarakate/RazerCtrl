"""Battery rules: when a wireless mouse's battery runs low, save power; when it's charged again,
put things back.

A rule belongs to a device model (its remap key, the same over the cable and the dongle), so it
follows the mouse from one to the other. Every minute, and when a rule changes, each connected
device with a rule is checked:

- at or below `low`% and not charging, the saver starts: a lower polling rate, dimmer lights, a
  shorter sleep timer and/or a profile. Only settings that would go down change, and what they
  were is kept.
- above `high`% or charging, it ends: what it changed is put back, or another profile applied.

The two levels are at least 10 points apart, so a battery hovering at one doesn't flip the saver
on and off. The state is kept on disk, so a restart in between still puts things back.

Settings and state are in ~/.config/razerctrl/battery_rules.json (in memory only, in mock mode).
"""

import json
import logging
import os
import threading
import time
from pathlib import Path

from .power import check_idle_time
from .profiles import check_name

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "razerctrl"
CHECK_SECONDS = 60
MIN_GAP = 10
POLL_RATES = (125, 250, 500, 1000, 2000, 4000, 8000)


def default_rule():
    return {
        "enabled": False,
        "low": 20,
        "high": 40,
        # What the saver does; None leaves a setting alone.
        "saver": {"poll_rate": None, "brightness": None, "idle_time": None, "profile": None},
        # When it ends: None puts back what it changed, else this profile is applied.
        "back_profile": None,
    }


def _whole(value, what, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{what} must be a whole number")
    if not low <= value <= high:
        raise ValueError(f"{what} can be {low} to {high}")
    return value


def check_rule(rule):
    """A complete, valid rule from what was sent, or ValueError saying what's wrong."""
    if not isinstance(rule, dict):
        raise ValueError("A rule must be an object")
    out = default_rule()
    out["enabled"] = bool(rule.get("enabled", False))
    out["low"] = _whole(rule.get("low", out["low"]), "The low level", 5, 80)
    out["high"] = _whole(rule.get("high", out["high"]), "The level it ends at", 15, 95)
    if out["high"] - out["low"] < MIN_GAP:
        raise ValueError(
            f"The level it ends at must be at least {MIN_GAP} points above the low level, so the "
            "saver doesn't turn on and off as the battery hovers"
        )
    saver = rule.get("saver") or {}
    if not isinstance(saver, dict):
        raise ValueError("The saver's settings must be an object")
    if saver.get("poll_rate") is not None:
        if saver["poll_rate"] not in POLL_RATES:
            raise ValueError(f"The polling rate must be one of {list(POLL_RATES)}")
        out["saver"]["poll_rate"] = saver["poll_rate"]
    if saver.get("brightness") is not None:
        out["saver"]["brightness"] = _whole(saver["brightness"], "The brightness", 0, 100)
    if saver.get("idle_time") is not None:
        out["saver"]["idle_time"] = check_idle_time(saver["idle_time"])
    if saver.get("profile"):
        out["saver"]["profile"] = check_name(saver["profile"])
    if rule.get("back_profile"):
        out["back_profile"] = check_name(rule["back_profile"])
    if out["enabled"] and not any(v is not None for v in out["saver"].values()):
        raise ValueError("Pick at least one thing for the saver to do")
    return out


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


class BatteryRules:
    """list_devices(): the connected devices, as /api/devices gives them. device_state(id): a
    device's state, with battery, charging, poll_rate, brightness and idle_time. The setters
    are the app's own: set_poll_rate(id, hz), set_brightness(id, percent), set_idle_time(id,
    seconds) and apply_profile(name), which returns the profile's apply report."""

    def __init__(
        self,
        list_devices,
        device_state,
        set_poll_rate,
        set_brightness,
        set_idle_time,
        apply_profile,
        path=None,
        interval=CHECK_SECONDS,
        persist=True,
    ):
        self.list_devices = list_devices
        self.device_state = device_state
        self.set_poll_rate = set_poll_rate
        self.set_brightness = set_brightness
        self.set_idle_time = set_idle_time
        self.apply_profile = apply_profile
        self.path = Path(path or CONFIG_DIR / "battery_rules.json")
        self.interval = interval
        self.persist = persist
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self.rules, self.status = self._load()

    # ---- keeping them ---------------------------------------------------------------------

    def _load(self):
        if not self.persist:
            return {}, {}
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}, {}
        except (OSError, ValueError) as e:
            logger.warning("Ignoring unreadable battery rules %s: %s", self.path, e)
            return {}, {}
        rules, status = {}, {}
        for key, rule in (data.get("rules") or {}).items():
            try:
                rules[key] = check_rule(rule)
            except ValueError as e:
                logger.warning("Ignoring the battery rule for %s: %s", key, e)
        for key, st in (data.get("status") or {}).items():
            if isinstance(st, dict) and key in rules:
                status[key] = st
        return rules, status

    def _save(self):
        if not self.persist:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"rules": self.rules, "status": self.status}, indent=2))
        os.replace(tmp, self.path)

    @staticmethod
    def key(device):
        return device.get("remap_id") or device["id"]

    def _device(self, device_id):
        for device in self.list_devices():
            if device["id"] == device_id:
                return device
        return None

    # ---- the API --------------------------------------------------------------------------

    def get(self, device_id):
        """The rule of a connected device and how it stands: {"rule", "status"}."""
        device = self._device(device_id)
        if device is None:
            raise LookupError("Device not found")
        if not device.get("capabilities", {}).get("has_battery"):
            raise ValueError(f"{device['name']} has no battery")
        key = self.key(device)
        with self.lock:
            rule = self.rules.get(key) or default_rule()
            return {"rule": rule, "status": self._status(key)}

    def put(self, device_id, rule):
        """Save a device's rule and check it at once."""
        device = self._device(device_id)
        if device is None:
            raise LookupError("Device not found")
        if not device.get("capabilities", {}).get("has_battery"):
            raise ValueError(f"{device['name']} has no battery")
        rule = check_rule(rule)
        key = self.key(device)
        with self.lock:
            self.rules[key] = rule
            st = self.status.get(key) or {}
            if st.get("active") and not rule["enabled"]:
                # Turned off while saving: put things back now.
                self._end(device, key, rule, "the battery saver was turned off")
            self._save()
            if rule["enabled"]:
                self._check(device, key)
            return {"rule": rule, "status": self._status(key)}

    def _status(self, key):
        st = dict(self.status.get(key) or {})
        st.setdefault("active", False)
        return st

    # ---- checking -------------------------------------------------------------------------

    def check(self):
        """Check every connected device that has a rule (or a saver still on)."""
        with self.lock:
            if not any(r["enabled"] for r in self.rules.values()) and not any(
                st.get("active") for st in self.status.values()
            ):
                return  # nothing to watch: don't ask the devices
            try:
                devices = self.list_devices()
            except Exception as e:
                logger.debug("Battery rules: can't list devices: %s", e)
                return
            seen = set()
            for device in devices:
                key = self.key(device)
                if key in seen or key not in self.rules:
                    continue
                seen.add(key)
                try:
                    self._check(device, key)
                except Exception as e:  # one device's trouble mustn't stop the others
                    logger.warning("Battery rule for %s failed: %s", device.get("name"), e)

    def _check(self, device, key):
        rule = self.rules[key]
        st = self.status.setdefault(key, {"active": False})
        state = self.device_state(device["id"]) or {}
        battery, charging = state.get("battery"), state.get("charging")
        # Asleep or out of reach, a mouse can report 0%: wait for a real reading.
        if battery is None or (battery <= 0 and not charging):
            return
        if not st.get("active"):
            if rule["enabled"] and not charging and battery <= rule["low"]:
                self._start(device, key, rule, state, battery)
        elif charging or battery > rule["high"]:
            reason = "charging" if charging else f"back to {battery}%"
            self._end(device, key, rule, reason)
        self.status[key].update(battery=battery, charging=bool(charging), checked=_now_iso())
        self._save()

    def _start(self, device, key, rule, state, battery):
        saver = rule["saver"]
        saved, done, problems = {}, [], []
        if saver["profile"]:
            try:
                report = self.apply_profile(saver["profile"])
                if report.get("applied"):
                    done.append(f"profile “{saver['profile']}”")
                else:
                    problems.append(f"Profile “{saver['profile']}” didn't apply")
            except Exception as e:
                problems.append(f"Profile “{saver['profile']}”: {e}")
            state = self.device_state(device["id"]) or state
        steps = (
            ("poll_rate", self.set_poll_rate, lambda v: f"polling {v} Hz"),
            (
                "brightness",
                self.set_brightness,
                lambda v: "lights off" if v == 0 else f"lights {v}%",
            ),
            ("idle_time", self.set_idle_time, lambda v: f"sleep after {v // 60} min"),
        )
        for name, setter, label in steps:
            target, now = saver[name], state.get(name)
            if target is None or now is None or now <= target:
                continue  # only ever lowers a setting
            try:
                setter(device["id"], target)
                saved[name] = now
                done.append(label(target))
            except Exception as e:
                problems.append(f"{label(target)}: {e}")
        self.status[key] = {
            "active": True,
            "since": _now_iso(),
            "level": battery,
            "saved": saved,
            "done": done,
            "problems": problems,
        }
        logger.info("Battery saver on for %s at %s%%: %s", device["name"], battery, done)

    def _end(self, device, key, rule, reason):
        st = self.status.get(key) or {}
        done, problems = [], []
        if rule["back_profile"]:
            try:
                report = self.apply_profile(rule["back_profile"])
                if report.get("applied"):
                    done.append(f"profile “{rule['back_profile']}”")
                else:
                    problems.append(f"Profile “{rule['back_profile']}” didn't apply")
            except Exception as e:
                problems.append(f"Profile “{rule['back_profile']}”: {e}")
        else:
            setters = {
                "poll_rate": self.set_poll_rate,
                "brightness": self.set_brightness,
                "idle_time": self.set_idle_time,
            }
            for name, value in (st.get("saved") or {}).items():
                try:
                    setters[name](device["id"], value)
                    done.append(name)
                except Exception as e:
                    problems.append(f"{name}: {e}")
        self.status[key] = {
            "active": False,
            "ended": _now_iso(),
            "reason": reason,
            "restored": done,
            "problems": problems,
        }
        logger.info("Battery saver off for %s (%s): %s", device["name"], reason, done)

    # ---- the loop -------------------------------------------------------------------------

    def _run(self):
        while not self._stop.wait(self.interval):
            self.check()

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="battery-rules", daemon=True)
            self._thread.start()

    def shutdown(self):
        self._stop.set()
