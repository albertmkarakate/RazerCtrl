"""Profiles: a saved copy of devices' lighting, brightness, DPI, polling rate, power settings
and button bindings, put back on the devices in one go.

A profile is captured from the devices as they are now (the lighting as the OpenRazer daemon, or
for the keyboards the app lights itself, the app last set it), never written by hand, and each
setting goes back through the same checked paths as the device pages use.

One file per profile in ~/.config/razerctrl/profiles/<name>.json:
{"version": 1, "name", "saved": ISO time, "devices": [entry, ...]}, where an entry is
{"id", "remap_id", "vid_pid", "name", "type", "notes": [...], and any of
 "lighting": {zone: {"effect", "colour_hex", "speed", "direction"}}, or for per-key colours
   {"matrix": {"effect": "custom", "frame": [[colour, ...], ...]}}, "brightness": 0-100,
 "screensaver_off": bool (lights off while the screen saver is on),
 "performance": {"dpi": [x, y], "dpi_stage": n, "dpi_stages": [[x, y], ...], "poll_rate": hz,
   "idle_time": seconds, "low_battery_threshold": percent},
 "bindings": {"enabled": bool, "bindings": {source: binding}, "sends": {control: code}}}.
A profile can also keep the app's sound effects, as "sound": {"surround", "eq", "crossfeed"}
(see sound_effects.SoundEffects.snapshot).
The last profile applied is kept in ~/.config/razerctrl/profile-state.json.
"""

import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from .power import check_idle_time, check_low_battery

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "razerctrl"
NAME_PATTERN = re.compile(r"^[\w\- .]{1,64}$")
PARTS = ("lighting", "performance", "bindings")
MAX_PROFILES = 100
ZONE_NAMES = {
    "matrix": "Lighting",
    "logo": "Logo",
    "scroll": "Scroll wheel",
    # An Alienware desktop's case lights.
    "head": "Alien head",
    "ring": "Front ring",
    "lettering": "Lettering",
}
LOOK_KEYS = ("lighting", "brightness", "screensaver_off")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def check_name(name):
    name = str(name).strip()
    if not NAME_PATTERN.match(name) or name.startswith("."):
        raise ValueError(
            "A profile name can have letters, digits, spaces, dots, dashes and underscores "
            "(up to 64 characters)"
        )
    return name


class ProfileStore:
    def __init__(self, directory=None, state_path=None):
        self.dir = Path(directory or CONFIG_DIR / "profiles")
        self.state_path = Path(state_path or CONFIG_DIR / "profile-state.json")

    def _path(self, name):
        return self.dir / f"{check_name(name)}.json"

    def list(self):
        if not self.dir.is_dir():
            return []
        profiles = []
        for path in self.dir.glob("*.json"):
            if path.name.startswith("."):
                continue
            try:
                data = json.loads(path.read_text())
                if isinstance(data, dict) and isinstance(data.get("devices"), list):
                    data["name"] = path.stem
                    profiles.append(data)
            except Exception as e:
                logger.warning("Ignoring unreadable profile %s: %s", path, e)
        return sorted(profiles, key=lambda p: p["name"].casefold())

    def get(self, name):
        path = self._path(name)
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            return None
        if not isinstance(data, dict) or not isinstance(data.get("devices"), list):
            raise ValueError(f"The profile file {path} isn't one this app wrote")
        data["name"] = path.stem
        return data

    def write(self, profile):
        path = self._path(profile["name"])
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(json.dumps(profile, indent=2))
        tmp.replace(path)

    def delete(self, name):
        path = self._path(name)
        if not path.exists():
            return False
        path.unlink()
        active = self.active()
        if active and active["name"] == path.stem:
            self.state_path.unlink(missing_ok=True)
        return True

    def active(self):
        """The last profile applied ({"name", "applied"}), while it still exists."""
        try:
            data = json.loads(self.state_path.read_text())
            name = check_name(data["name"])
        except Exception:
            return None
        if not self._path(name).exists():
            return None
        return {"name": name, "applied": data.get("applied")}

    def set_active(self, name):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"name": name, "applied": _now()}))
        tmp.replace(self.state_path)


class ProfileManager:
    """Captures profiles from the connected devices and applies them back.

    razer: the OpenRazer (or mock) service; remaps: the RemapManager; list_devices: returns the
    connected devices as /api/devices does; remap_enabled: whether the remapper may be used;
    lighting_for(serial): the service that reads and sets a device's lighting (the app's own for
    the keyboards it lights, else razer); device_state(serial): the device's state as
    /api/device gives it; sound(): the app's sound effects (SoundEffects), or None.
    """

    def __init__(
        self,
        store,
        razer,
        remaps,
        list_devices,
        remap_enabled,
        lighting_for=None,
        device_state=None,
        sound=None,
    ):
        self.store = store
        self.razer = razer
        self.remaps = remaps
        self.list_devices = list_devices
        self.remap_enabled = remap_enabled
        self.lighting_for = lighting_for or (lambda serial: razer)
        self.device_state = device_state or razer.get_device_state
        self.sound = sound or (lambda: None)
        self.lock = threading.Lock()

    # ---- saving ------------------------------------------------------------------------

    def capture(self, name, selection, replace=False, sound=False):
        """Save the chosen settings of the chosen devices as profile `name`.

        selection: {device_id: {"lighting": bool, "performance": bool, "bindings": bool}}.
        sound: also keep the sound effects. With replace, an existing profile is overwritten;
        its devices that aren't connected now are kept as they were.
        """
        name = check_name(name)
        if not isinstance(selection, dict):
            raise ValueError("Pick the devices to save")
        with self.lock:
            existing = self.store.get(name)
            if existing and not replace:
                raise FileExistsError(f"There is already a profile called “{name}”")
            if not existing and len(self.store.list()) >= MAX_PROFILES:
                raise ValueError(f"You can have at most {MAX_PROFILES} profiles")

            devices = {d["id"]: d for d in self.list_devices()}
            entries = []
            for device_id, parts in selection.items():
                if not isinstance(parts, dict) or not any(parts.get(p) for p in PARTS):
                    continue
                device = devices.get(device_id)
                if device is None:
                    raise ValueError(f"{device_id} isn't connected any more")
                entry = self._capture_device(device, parts)
                if entry:
                    entries.append(entry)
            effects = self.sound() if sound else None
            if not entries and not effects:
                raise ValueError(
                    "Nothing to save: pick at least one connected device and a setting it has"
                )
            if existing:
                saved_ids = {e["id"] for e in entries}
                for entry in existing["devices"]:
                    if (
                        isinstance(entry, dict)
                        and entry.get("id") not in saved_ids
                        and self._match(entry, devices.values()) is None
                    ):
                        entries.append(entry)  # not connected: keep what was saved
            profile = {"version": 1, "name": name, "saved": _now(), "devices": entries}
            if effects:
                profile["sound"] = effects.snapshot()
            self.store.write(profile)
            return profile

    def _capture_device(self, device, parts):
        caps = device.get("capabilities", {})
        entry = {
            "id": device["id"],
            "remap_id": device.get("remap_id"),
            "vid_pid": device.get("vid_pid"),
            "name": device["name"],
            "type": device.get("type"),
            "notes": [],
        }
        razer_device = not str(device["id"]).startswith("input:")
        want_lighting = parts.get("lighting") and caps.get("has_lighting")
        want_performance = parts.get("performance") and razer_device
        state = (self.device_state(device["id"]) or {}) if want_lighting or want_performance else {}

        if want_lighting:
            lighting = {}
            service = self.lighting_for(device["id"])
            for zone, setting in (service.get_lighting(device["id"]) or {}).items():
                if "effect" in setting:
                    lighting[zone] = setting
                else:
                    entry["notes"].append(
                        f"{ZONE_NAMES.get(zone, zone.title())} shows an effect the app can't set "
                        f"({setting.get('unsupported')}), so it isn't saved."
                    )
            if lighting:
                entry["lighting"] = lighting
            if caps.get("has_brightness") and isinstance(state.get("brightness"), (int, float)):
                entry["brightness"] = round(state["brightness"])
            screensaver_off = state.get("lights_off_with_screensaver")
            if caps.get("has_screensaver_off") and isinstance(screensaver_off, bool):
                entry["screensaver_off"] = screensaver_off

        if want_performance:
            performance = {}
            if caps.get("has_dpi") and state.get("dpi"):
                performance["dpi"] = [int(v) for v in state["dpi"][:2]]
            stages = state.get("dpi_stages")
            if caps.get("has_dpi_stages") and stages and stages.get("active"):
                performance["dpi_stage"] = int(stages["active"])
                if stages.get("stages"):
                    performance["dpi_stages"] = [[int(v) for v in s[:2]] for s in stages["stages"]]
            if caps.get("has_poll_rate") and state.get("poll_rate"):
                performance["poll_rate"] = int(state["poll_rate"])
            # The power settings, if they're values the app can set back.
            for key, check, cap, what in (
                ("idle_time", check_idle_time, "has_idle_time", "The sleep timer is at {} seconds"),
                (
                    "low_battery_threshold",
                    check_low_battery,
                    "has_low_battery_threshold",
                    "The low-battery warning is at {}%",
                ),
            ):
                if caps.get(cap) and state.get(key) is not None:
                    try:
                        performance[key] = check(state[key])
                    except ValueError:
                        entry["notes"].append(
                            what.format(state[key])
                            + ", which the app can't set, so it isn't saved."
                        )
            if performance:
                entry["performance"] = performance

        if parts.get("bindings") and self.remap_enabled and caps.get("has_remap"):
            remap_id = device.get("remap_id")
            if remap_id:
                remap = self.remaps.state(remap_id)
                entry["bindings"] = {
                    "enabled": bool(remap["enabled"]),
                    "bindings": dict(remap["bindings"]),
                }
                # Bindings of controls that send another code than usual are keyed by it.
                if remap.get("sends"):
                    entry["bindings"]["sends"] = dict(remap["sends"])

        if not any(key in entry for key in LOOK_KEYS + ("performance", "bindings")):
            return None
        if not entry["notes"]:
            del entry["notes"]
        return entry

    # ---- applying ----------------------------------------------------------------------

    @staticmethod
    def _match(entry, devices):
        """The connected device a saved entry is for: the same serial, else the same USB ID."""
        devices = list(devices)
        for device in devices:
            if device["id"] == entry.get("id"):
                return device
        for key in ("remap_id", "vid_pid"):
            if entry.get(key):
                for device in devices:
                    if device.get(key) == entry[key]:
                        return device
        return None

    def apply(self, name):
        """Put a profile's settings back on its devices that are connected.

        Returns {"name", "applied": bool, "results": [{"id", "name", "status", "done",
        "problems"}]}, with status "applied", "partial", "failed" or "skipped" (not connected).
        """
        with self.lock:
            profile = self.store.get(check_name(name))
            if profile is None:
                raise LookupError("Profile not found")
            devices = self.list_devices()
            results = []
            for entry in profile["devices"]:
                if not isinstance(entry, dict):
                    continue
                device = self._match(entry, devices)
                label = entry.get("name") or entry.get("id") or "A device"
                if device is None:
                    results.append(
                        {
                            "id": None,
                            "name": label,
                            "status": "skipped",
                            "done": [],
                            "problems": ["Not connected, so it was left out."],
                        }
                    )
                    continue
                done, problems = self._apply_device(entry, device)
                status = "applied" if not problems else "partial" if done else "failed"
                results.append(
                    {
                        "id": device["id"],
                        "name": device["name"],
                        "status": status,
                        "done": done,
                        "problems": problems,
                    }
                )
            if isinstance(profile.get("sound"), dict):
                results.append(self._apply_sound(profile["sound"]))
            applied = any(r["status"] in ("applied", "partial") for r in results)
            if applied:
                self.store.set_active(profile["name"])
            return {"name": profile["name"], "applied": applied, "results": results}

    def _apply_sound(self, saved):
        result = {"id": "sound", "name": "Sound effects", "done": [], "problems": []}
        effects = self.sound()
        if effects is None:
            result.update(status="failed", problems=["Sound effects aren't available here."])
            return result
        try:
            result["problems"] = effects.restore(saved)
        except Exception as e:  # a bad value or a chain that won't start; the rest still applies
            result.update(status="failed", problems=[str(e)])
            return result
        on = [
            label
            for key, label in (
                ("surround", "surround"),
                ("eq", "equalizer"),
                ("crossfeed", "crossfeed"),
            )
            if (saved.get(key) or {}).get("enabled")
        ]
        result["done"] = [f"{', '.join(on)} on" if on else "effects off"]
        result["status"] = "partial" if result["problems"] else "applied"
        return result

    def _apply_device(self, entry, device):
        done, problems = [], []
        serial = device["id"]
        caps = device.get("capabilities", {})

        def attempt(label, fn, *args):
            try:
                if fn(*args) is False:
                    problems.append(f"{label}: the device refused the change.")
                    return False
                return True
            except (ValueError, LookupError, RuntimeError) as e:
                problems.append(f"{label}: {e}")
            except Exception as e:
                logger.error("Applying %s to %s failed: %s", label, serial, e)
                problems.append(f"{label}: {e}")
            return False

        if any(key in entry for key in LOOK_KEYS) and not caps.get("has_lighting"):
            # E.g. the K587 off its USB cable: say why once, not once per setting.
            note = caps.get("lighting_note") or "this device's lighting can't be set right now."
            problems.append(f"Lighting: {note}")
        else:
            self._apply_look(entry, serial, caps, attempt, done, problems)

        perf = entry.get("performance")
        if isinstance(perf, dict) and perf:
            ok = True
            # The stages first: switching stage also sets the DPI, which the saved DPI then
            # overrides if it was set apart from the stages.
            stages = perf.get("dpi_stages")
            if perf.get("dpi_stage") or isinstance(stages, list):
                ok &= attempt(
                    "DPI stages",
                    self.razer.set_performance,
                    serial,
                    None,
                    None,
                    None,
                    int(perf["dpi_stage"]) if perf.get("dpi_stage") else None,
                    stages if isinstance(stages, list) else None,
                )
            dpi = perf.get("dpi")
            if isinstance(dpi, list) and len(dpi) == 2:
                ok &= attempt(
                    "DPI", self.razer.set_performance, serial, int(dpi[0]), int(dpi[1]), None
                )
            if perf.get("poll_rate"):
                ok &= attempt(
                    "Polling rate",
                    self.razer.set_performance,
                    serial,
                    None,
                    None,
                    int(perf["poll_rate"]),
                )
            if ok and any(k in perf for k in ("dpi", "dpi_stage", "dpi_stages", "poll_rate")):
                done.append("performance")
            idle, low = perf.get("idle_time"), perf.get("low_battery_threshold")
            if idle is not None or low is not None:
                if attempt(
                    "Power settings",
                    self.razer.set_power,
                    serial,
                    None if idle is None else int(idle),
                    None if low is None else int(low),
                ):
                    done.append("power")

        bindings = entry.get("bindings")
        if isinstance(bindings, dict):
            remap_id = device.get("remap_id")
            if not (self.remap_enabled and caps.get("has_remap") and remap_id):
                problems.append("Bindings: remapping isn't available for this device right now.")
            elif attempt(
                "Bindings",
                self.remaps.update,
                remap_id,
                bool(bindings.get("enabled")),
                dict(bindings.get("bindings") or {}),
                # A profile saved before "sends" existed keeps the device's current ones.
                *([dict(bindings["sends"])] if isinstance(bindings.get("sends"), dict) else []),
            ):
                done.append("bindings")

        return done, problems

    def _apply_look(self, entry, serial, caps, attempt, done, problems):
        """Put back a device's lighting, brightness and lights-off-while-locked setting."""
        service = self.lighting_for(serial)
        lighting = entry.get("lighting")
        if isinstance(lighting, dict) and lighting:
            ok = 0
            for zone, s in lighting.items():
                if not isinstance(s, dict):
                    continue
                if s.get("effect") == "custom":
                    ok += attempt("Per-key colours", service.set_frame, serial, s.get("frame"))
                    continue
                ok += attempt(
                    ZONE_NAMES.get(zone, zone.title()),
                    service.set_lighting,
                    serial,
                    zone,
                    str(s.get("effect", "")),
                    str(s.get("colour_hex", "#ffffff")),
                    int(s.get("speed", 2)),
                    str(s.get("direction", "right")),
                )
            if ok:
                done.append("lighting")

        if isinstance(entry.get("brightness"), (int, float)):
            if not caps.get("has_brightness"):
                problems.append("Brightness: this device has no brightness control.")
            elif attempt("Brightness", service.set_brightness, serial, entry["brightness"]):
                done.append("brightness")

        if isinstance(entry.get("screensaver_off"), bool):
            if not (caps.get("has_screensaver_off") and hasattr(service, "set_screensaver_off")):
                problems.append("Lights off while locked: this device has no such setting.")
            elif attempt(
                "Lights off while locked",
                service.set_screensaver_off,
                serial,
                entry["screensaver_off"],
            ):
                done.append("lights off while locked")
