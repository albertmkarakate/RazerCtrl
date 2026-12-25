"""App rules: settings that follow a program or game while it runs.

A rule says what to watch for and what to do while it runs:
- when: a program, by its process name (a Windows game under Proton counts, by its .exe); a Steam
  game, by its app id (Steam starts each game under `reaper SteamLaunch AppId=N`); or any game
  started with Feral's GameMode or CachyOS's game-performance;
- power: hold Performance or Power saver (power-profiles-daemon ends the hold if Ctrl stops);
- thermal: set the firmware's thermal mode (Quiet, Balanced…), and put back the one before when
  the game ends, unless it was changed meanwhile. Unlike the holds it isn't undone if Ctrl stops
  mid-game: the rule puts it back when Ctrl next sees the game has closed;
- profile: apply a Ctrl profile, and when the game ends apply back_profile or, without one, the
  profile that was active before;
- game_mode: turn on Game mode on every keyboard and keypad the remapper can reach;
- gpu_profile: hold a LACT GPU profile (LACT puts back the one before when the hold ends, or if
  Ctrl stops).

The watcher looks every few seconds. One rule runs at a time, the first in the list that matches;
when it stops matching, what it changed is put back. Rules, and what a running rule changed, are
kept in app_rules.json so a restart mid-game still puts things back.
"""

import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path

from .power_modes import HOLDABLE, PowerModeError
from .thermal_modes import LABELS as THERMAL_LABELS
from .thermal_modes import OFFERED as THERMAL_MODES
from .profiles import check_name

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "razerctrl"
CHECK_SECONDS = 3
MAX_RULES = 50
KINDS = ("program", "steam", "gamemode")
GAMEMODE = "com.feralinteractive.GameMode"
STEAM_ROOTS = (
    ".local/share/Steam",
    ".steam/steam",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",
)
# Steam's own tools aren't games.
STEAM_TOOLS = re.compile(r"^(Proton|Steam Linux Runtime|Steamworks Common|SteamVR Performance)")
# Background programs nobody makes a rule for, left out of the "running now" list.
QUIET = {
    "systemd",
    "(sd-pam)",
    "sh",
    "bash",
    "zsh",
    "fish",
    "sudo",
    "login",
    "ssh-agent",
    "gpg-agent",
    "Xwayland",
    "kwin_wayland",
    "kwin_wayland_wrapper",
    "ksmserver",
    "kded6",
    "kaccess",
    "kactivitymanagerd",
    "xembedsniproxy",
    "gmenudbusmenuproxy",
    "wireplumber",
    "pipewire",
    "pipewire-pulse",
    "wineserver",
    "wine64-preloader",
    "wine-preloader",
    "winedevice.exe",
    "services.exe",
    "plugplay.exe",
    "explorer.exe",
    "rpcss.exe",
    "svchost.exe",
    "tabtip.exe",
    "start.exe",
    "conhost.exe",
    "steam.exe",
    "rundll32.exe",
    "reaper",
    "pv-adverb",
    "srt-bwrap",
    "steam-runtime-launcher-service",
    "steamwebhelper",
    "fossilize_replay",
    "xalia.exe",
    "disclaimer",
    "python",
    "python3",
    "node",
    "esbuild",
    "npm",
}
QUIET_PREFIXES = (
    "xdg-",
    "at-spi",
    "gvfs",
    "dbus-",
    "systemd",
    "org_kde",
    "baloo",
    "plasma_",
    "startplasma",
    "kioworker",
    "kio_",
    "polkit",
    "evolution-",
    "gsd-",
    "ibus-",
)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def program_name(arg):
    """The file name of a program path, Linux or Windows ("C:\\Games\\Game.exe" → "Game.exe")."""
    return re.split(r"[\\/]", arg)[-1].strip()


def shown_name(args):
    """A process's program name for the picker. Chromium-based apps rewrite their command line
    into one argument ("chrome --type=zygote ..."), so that's cut at the first option."""
    first = args[0].split(" --")[0] if len(args) == 1 else args[0]
    return program_name(first)


def check_rule(rule):
    """A clean copy of a rule, or ValueError saying what's wrong."""
    if not isinstance(rule, dict):
        raise ValueError("A rule must be an object")
    when = rule.get("when")
    if not isinstance(when, dict) or when.get("kind") not in KINDS:
        raise ValueError("A rule starts with a program, a Steam game or any game")
    kind = when["kind"]
    if kind == "program":
        name = program_name(str(when.get("name") or ""))
        if not name or len(name) > 255:
            raise ValueError("Name the program, as its process is called (e.g. Discovery.exe)")
        when = {"kind": kind, "name": name}
    elif kind == "steam":
        appid = when.get("appid")
        if isinstance(appid, bool) or not isinstance(appid, int) or appid <= 0:
            raise ValueError("A Steam game needs its app id")
        title = str(when.get("name") or f"Steam game {appid}")[:200]
        when = {"kind": kind, "appid": appid, "name": title}
    else:
        when = {"kind": kind}
    power = rule.get("power")
    if power is not None and power not in HOLDABLE:
        raise ValueError("The power mode can be performance or power-saver")
    thermal = rule.get("thermal")
    if thermal in ("",):
        thermal = None
    if thermal is not None and thermal not in THERMAL_MODES:
        raise ValueError(f"The thermal mode can be {', '.join(THERMAL_MODES)}")
    profile = rule.get("profile")
    back = rule.get("back_profile")
    profile = None if profile in (None, "") else check_name(profile)
    back = None if back in (None, "") else check_name(back)
    gpu = rule.get("gpu_profile")
    if gpu in ("",):
        gpu = None
    if gpu is not None and (not isinstance(gpu, str) or len(gpu) > 100):
        raise ValueError("A GPU profile is named as LACT names it")
    game_mode = rule.get("game_mode", False)
    if not isinstance(game_mode, bool):
        raise ValueError("game_mode is true or false")
    enabled = rule.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("enabled is true or false")
    if not (power or thermal or profile or game_mode or gpu):
        raise ValueError(
            "A rule needs something to do: a power mode, a thermal mode, a profile, Game mode or"
            " a GPU profile"
        )
    rule_id = str(rule.get("id") or secrets.token_hex(4))
    if not re.fullmatch(r"[0-9a-zA-Z_-]{1,32}", rule_id):
        raise ValueError("Bad rule id")
    return {
        "id": rule_id,
        "enabled": enabled,
        "when": when,
        "power": power,
        "thermal": thermal,
        "profile": profile,
        "back_profile": back,
        "game_mode": game_mode,
        "gpu_profile": gpu,
    }


def check_rules(rules):
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise ValueError(f"Rules are a list of up to {MAX_RULES}")
    clean = [check_rule(r) for r in rules]
    if len({r["id"] for r in clean}) != len(clean):
        raise ValueError("Two rules have the same id")
    return clean


def label(when):
    if when["kind"] == "program":
        return when["name"]
    if when["kind"] == "steam":
        return when["name"]
    return "A game with GameMode or game-performance"


class SystemLink:
    """What's running: this user's processes, and whether a game asked for GameMode."""

    def __init__(self, proc="/proc", home=None):
        self.proc = Path(proc)
        self.home = Path(home) if home else Path.home()
        self._bus = None

    def processes(self, gpu_only=False):
        """[(names, args)] for this user's processes: names holds the program's file name and
        the kernel's short name for it. gpu_only: just those with the GPU open (games and
        windowed apps do; background services don't)."""
        uid = os.getuid()
        found = []
        for entry in self.proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid != uid:
                    continue
                raw = (entry / "cmdline").read_bytes()
                comm = (entry / "comm").read_text().strip()
            except OSError:
                continue
            args = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
            if not args or (gpu_only and not self._uses_gpu(entry)):
                continue
            found.append(({program_name(args[0]), comm}, args))
        return found

    @staticmethod
    def _uses_gpu(entry):
        try:
            with os.scandir(entry / "fd") as fds:
                for fd in fds:
                    try:
                        if os.readlink(fd.path).startswith("/dev/dri/"):
                            return True
                    except OSError:
                        continue
        except OSError:
            pass
        return False

    def gamemode_games(self):
        """How many games GameMode is running for (0 when it isn't running: it isn't started)."""
        try:
            import dbus

            if self._bus is None:
                self._bus = dbus.SessionBus()
            if not self._bus.name_has_owner(GAMEMODE):
                return 0
            obj = self._bus.get_object(GAMEMODE, "/com/feralinteractive/GameMode")
            props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
            return int(props.Get(GAMEMODE, "ClientCount"))
        except Exception:
            self._bus = None
            return 0

    def steam_games(self):
        """[{appid, name}] of the installed Steam games, from each library's app manifests."""
        libraries = []
        for root in STEAM_ROOTS:
            vdf = self.home / root / "steamapps" / "libraryfolders.vdf"
            try:
                text = vdf.read_text(errors="replace")
            except OSError:
                continue
            libraries += [Path(p) for p in re.findall(r'"path"\s+"([^"]+)"', text)]
        games = {}
        for library in dict.fromkeys(libraries):
            try:
                manifests = sorted((library / "steamapps").glob("appmanifest_*.acf"))
            except OSError:
                continue
            for manifest in manifests:
                try:
                    text = manifest.read_text(errors="replace")
                except OSError:
                    continue
                appid = re.search(r'"appid"\s+"(\d+)"', text)
                name = re.search(r'"name"\s+"([^"]*)"', text)
                if appid and name and not STEAM_TOOLS.match(name.group(1)):
                    games[int(appid.group(1))] = name.group(1)
        return [
            {"appid": a, "name": n} for a, n in sorted(games.items(), key=lambda g: g[1].lower())
        ]


def matches(when, processes, any_game):
    kind = when["kind"]
    if kind == "gamemode":
        return any_game
    if kind == "steam":
        tag = f"AppId={when['appid']}"
        return any("SteamLaunch" in args and tag in args for _, args in processes)
    wanted = when["name"].lower()
    return any(wanted in {n.lower() for n in names} for names, _ in processes)


class AppRules:
    """power: PowerModes; profiles: the ProfileManager; active_profile(): the active profile's
    name or None; keyboards(): remap keys of the keyboards and keypads; game_mode(key) and
    set_game_mode(key, gm): the remapper's; gpu: the LACT link, or None."""

    def __init__(
        self,
        power,
        apply_profile,
        active_profile,
        keyboards,
        game_mode,
        set_game_mode,
        gpu=None,
        thermal=None,
        link=None,
        path=None,
        interval=CHECK_SECONDS,
        persist=True,
    ):
        self.power = power
        self.apply_profile = apply_profile
        self.active_profile = active_profile
        self.keyboards = keyboards
        self.game_mode = game_mode
        self.set_game_mode = set_game_mode
        self.gpu = gpu
        self.thermal = thermal
        self.link = link or SystemLink()
        self.path = Path(path or CONFIG_DIR / "app_rules.json")
        self.interval = interval
        self.persist = persist
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._steam = (0.0, [])
        self.rules, self.status = self._load()

    # --- storage ---

    def _load(self):
        if not self.persist:
            return [], {"active": False}
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return [], {"active": False}
        rules = []
        for rule in data.get("rules") or []:
            try:
                rules.append(check_rule(rule))
            except ValueError:
                logger.warning("Dropped a damaged app rule: %r", rule)
        status = data.get("status")
        if not isinstance(status, dict) or not isinstance(status.get("saved"), dict):
            status = {"active": False}
        if status.get("active"):
            # Holds end with the program that took them; they're taken again if still wanted.
            status["saved"].update(hold=None, gpu_hold=None, retake=True)
        return rules, status

    def _save(self):
        if not self.persist:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"rules": self.rules, "status": self.status}, indent=2))
        tmp.replace(self.path)

    # --- API ---

    def state(self):
        with self.lock:
            return {"rules": [dict(r) for r in self.rules], "status": dict(self.status)}

    def put(self, rules):
        clean = check_rules(rules)
        with self.lock:
            running = self.status.get("active") and self._rule(self.status.get("rule"))
            if running and running not in clean:
                self._end("the rule was changed")
            self.rules = clean
            self._save()
        self.check()
        return self.state()

    def apps(self):
        """What a rule can watch for: programs running now and the installed Steam games."""
        names = set()
        for _, args in self.link.processes(gpu_only=True):
            name = shown_name(args)
            # A title with spaces is a program renaming itself ("npm run dev"), unless it's a
            # Windows game's .exe.
            if " " in name and not name.lower().endswith(".exe"):
                continue
            if name and name not in QUIET and not name.startswith(QUIET_PREFIXES):
                names.add(name)
        stamp, games = self._steam
        if time.monotonic() - stamp > 60 or not games:
            games = self.link.steam_games()
            self._steam = (time.monotonic(), games)
        return {"running": sorted(names, key=str.lower), "steam": games}

    # --- the watcher ---

    def _rule(self, rule_id):
        return next((r for r in self.rules if r["id"] == rule_id), None)

    def _any_game(self):
        if self.link.gamemode_games() > 0:
            return True
        try:
            holds = self.power.state().get("holds", [])
        except Exception:
            holds = []
        return any("game-performance" in h.get("reason", "") for h in holds)

    def check(self):
        with self.lock:
            enabled = [r for r in self.rules if r["enabled"]]
            if not enabled and not self.status.get("active"):
                return
        processes = self.link.processes()
        needs_game = any(r["when"]["kind"] == "gamemode" for r in enabled)
        any_game = self._any_game() if needs_game else False
        with self.lock:
            match = next(
                (r for r in self.rules if r["enabled"] and matches(r["when"], processes, any_game)),
                None,
            )
            running = self.status.get("rule") if self.status.get("active") else None
            if running and (match is None or match["id"] != running):
                closed = f"{self.status.get('label') or 'the game'} closed"
                self._end(closed if match is None else "another rule took over")
            if match and not self.status.get("active"):
                self._start(match)
            elif match and self.status["saved"].pop("retake", False):
                args = (match, self.status["saved"], self.status["done"], self.status["problems"])
                if match["power"]:
                    self._hold(*args)
                if match["gpu_profile"]:
                    self._gpu_hold(*args)
                self._save()

    def _hold(self, rule, saved, done, problems):
        name = "Performance" if rule["power"] == "performance" else "Power saver"
        try:
            saved["hold"] = self.power.hold(rule["power"], f"{label(rule['when'])} (Ctrl app rule)")
            if f"{name} mode" not in done:
                done.append(f"{name} mode")
        except (PowerModeError, ValueError) as e:
            problems.append(f"{name} mode: {e}")

    def _thermal(self, rule, saved, done, problems):
        mode = rule["thermal"]
        name = f"{THERMAL_LABELS.get(mode, mode)} thermal mode"
        try:
            state = self.thermal.state() if self.thermal else {"available": False}
            if not state.get("available"):
                problems.append(f"{name}: this computer's firmware offers no thermal modes")
                return
            if state["profile"] != mode:
                self.thermal.set(mode)
                saved["thermal"] = state["profile"]
                saved["thermal_set"] = mode
            done.append(name)
        except Exception as e:
            problems.append(f"{name}: {e}")

    def _gpu_hold(self, rule, saved, done, problems):
        name = rule["gpu_profile"]
        if self.gpu is None:
            problems.append("GPU profile: LACT isn't set up")
            return
        try:
            saved["gpu_hold"] = self.gpu.hold_profile(name)
            if f"GPU profile “{name}”" not in done:
                done.append(f"GPU profile “{name}”")
        except Exception as e:
            problems.append(f"GPU profile “{name}”: {e}")

    def _start(self, rule):
        saved = {"hold": None, "gpu_hold": None, "thermal": None, "game_mode": []}
        done, problems = [], []
        if rule["profile"]:
            saved["profile"] = self.active_profile()
            try:
                result = self.apply_profile(rule["profile"])
                if result.get("applied"):
                    done.append(f"profile “{rule['profile']}”")
                else:
                    problems.append(
                        f"Profile “{rule['profile']}”: none of its devices are connected"
                    )
            except Exception as e:
                problems.append(f"Profile “{rule['profile']}”: {e}")
        if rule["power"]:
            self._hold(rule, saved, done, problems)
        if rule.get("thermal"):
            self._thermal(rule, saved, done, problems)
        if rule["game_mode"]:
            turned = []
            for key in self.keyboards():
                try:
                    gm = self.game_mode(key)
                    if not gm.get("enabled"):
                        self.set_game_mode(key, {"enabled": True, "block": gm.get("block") or []})
                        turned.append(key)
                except Exception as e:
                    problems.append(f"Game mode: {e}")
            saved["game_mode"] = turned
            if turned:
                done.append("Game mode")
        if rule["gpu_profile"]:
            self._gpu_hold(rule, saved, done, problems)
        self.status = {
            "active": True,
            "rule": rule["id"],
            "label": label(rule["when"]),
            "since": _now(),
            "saved": saved,
            "done": done,
            "problems": problems,
        }
        logger.info(
            "App rule for %s started: %s", self.status["label"], ", ".join(done) or "nothing"
        )
        self._save()

    def _end(self, reason):
        saved = self.status.get("saved") or {}
        rule = self._rule(self.status.get("rule")) or {}
        restored, problems = [], []
        if saved.get("gpu_hold") is not None and self.gpu is not None:
            self.gpu.release_profile(saved["gpu_hold"])
            restored.append("GPU profile")
        for key in saved.get("game_mode") or []:
            try:
                gm = self.game_mode(key)
                if gm.get("enabled"):
                    self.set_game_mode(key, {"enabled": False, "block": gm.get("block") or []})
                    if "Game mode off" not in restored:
                        restored.append("Game mode off")
            except Exception as e:
                problems.append(f"Game mode: {e}")
        if saved.get("thermal") and self.thermal is not None:
            try:
                # Left alone if changed meanwhile: picked by hand, or a restart's Custom.
                now = self.thermal.state().get("profile")
                if now == saved.get("thermal_set", now):
                    self.thermal.set(saved["thermal"], any_choice=True)
                    restored.append("thermal mode")
            except Exception as e:
                problems.append(f"Thermal mode: {e}")
        if saved.get("hold") is not None:
            self.power.release(saved["hold"])
            restored.append("power mode")
        back = rule.get("back_profile") or saved.get("profile")
        if rule.get("profile") and back and back != rule.get("profile"):
            try:
                if self.apply_profile(back).get("applied"):
                    restored.append(f"profile “{back}”")
                else:
                    problems.append(f"Profile “{back}”: none of its devices are connected")
            except Exception as e:
                problems.append(f"Profile “{back}”: {e}")
        self.status = {
            "active": False,
            "rule": self.status.get("rule"),
            "label": self.status.get("label"),
            "ended": _now(),
            "reason": reason,
            "restored": restored,
            "problems": problems,
        }
        logger.info("App rule ended (%s): %s", reason, ", ".join(restored) or "nothing to put back")
        self._save()

    def start(self):
        if self._thread:
            return
        self._thread = threading.Thread(target=self._loop, name="app-rules", daemon=True)
        self._thread.start()

    def _loop(self):
        while not self._stop.wait(self.interval):
            try:
                self.check()
            except Exception:
                logger.exception("App rules check failed")

    def shutdown(self):
        """Stop watching. A running rule is kept: its holds end with Ctrl, the remapper's
        Game mode stops with it, and when Ctrl starts again the rule carries on, or ends and
        puts things back if the game has closed meanwhile."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
