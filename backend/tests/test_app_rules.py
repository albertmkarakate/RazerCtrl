import json
import os
import time

import pytest

from src.app_rules import AppRules, SystemLink, check_rule, check_rules
from src.gpu_lact import MockLactLink
from src.power_modes import MockLink, PowerModes
from src.thermal_modes import MockThermalModes

FINALS = [
    "/home/u/.local/share/Steam/steamrt64/reaper",
    "SteamLaunch",
    "AppId=2073850",
    "--",
    "/home/u/.local/share/Steam/steamapps/common/The Finals/Discovery.exe",
]


class Link:
    def __init__(self):
        self.running = []
        self.games = 0
        self.asked = 0
        self.steam = [{"appid": 2073850, "name": "THE FINALS"}]

    def processes(self, gpu_only=False):
        self.asked += 1
        return [({args[0].split("/")[-1].split("\\")[-1], "comm"}, args) for args in self.running]

    def gamemode_games(self):
        return self.games

    def steam_games(self):
        return self.steam


class Gpu:
    """LACT's profile holds, through the mock lactd."""

    def __init__(self):
        self.lact = MockLactLink()
        self.lact.profiles = {"Fast": {}}
        self.lact.current = "Desk GPU"
        self.calls = []

    def hold_profile(self, name):
        self.calls.append(name)
        return self.lact.hold(name)

    def release_profile(self, cookie):
        self.lact.release(cookie)


class World:
    """Everything a rule can change, recorded."""

    def __init__(self, tmp_path, persist=True):
        self.link = Link()
        self.power_link = MockLink("balanced")
        self.power = PowerModes(self.power_link, root=tmp_path)
        self.applied = []
        self.active = "Desk"
        self.profiles = {"Desk", "Gaming", "Quiet"}
        self.modes = {
            "k587": {"enabled": False, "block": ["alt_tab", "meta"]},
            "tartarus": {"enabled": True, "block": ["meta"]},
        }
        self.gpu = Gpu()
        self.thermal = MockThermalModes()
        self.path = tmp_path / "app_rules.json"
        self.persist = persist

    def apply(self, name):
        if name not in self.profiles:
            raise LookupError("Profile not found")
        self.applied.append(name)
        self.active = name
        return {"name": name, "applied": True}

    def set_mode(self, key, gm):
        self.modes[key] = dict(gm)

    def rules(self, gpu=True, thermal=True):
        return AppRules(
            self.power,
            self.apply,
            lambda: self.active,
            lambda: list(self.modes),
            lambda key: dict(self.modes[key]),
            self.set_mode,
            gpu=self.gpu if gpu else None,
            thermal=self.thermal if thermal else None,
            link=self.link,
            path=self.path,
            persist=self.persist,
        )


def finals_rule(**extra):
    rule = {
        "id": "finals",
        "when": {"kind": "steam", "appid": 2073850, "name": "THE FINALS"},
        "power": "performance",
        "profile": "Gaming",
        "game_mode": True,
        "gpu_profile": "Fast",
    }
    rule.update(extra)
    return rule


def test_rules_are_checked():
    assert check_rule(
        {"when": {"kind": "program", "name": "Z:\\Games\\Game.exe"}, "power": "performance"}
    )["when"] == {"kind": "program", "name": "Game.exe"}
    rule = check_rule({"id": "a", "when": {"kind": "gamemode"}, "game_mode": True})
    assert rule == {
        "id": "a",
        "enabled": True,
        "when": {"kind": "gamemode"},
        "power": None,
        "thermal": None,
        "profile": None,
        "back_profile": None,
        "game_mode": True,
        "gpu_profile": None,
    }
    bad = [
        ({"when": {"kind": "program", "name": "x"}}, "something to do"),
        ({"when": {"kind": "program", "name": ""}, "game_mode": True}, "Name the program"),
        ({"when": {"kind": "steam", "appid": "1"}, "game_mode": True}, "app id"),
        ({"when": {"kind": "window"}, "game_mode": True}, "starts with"),
        ({"when": {"kind": "gamemode"}, "power": "balanced"}, "performance or power-saver"),
        ({"when": {"kind": "gamemode"}, "thermal": "custom"}, "thermal mode can be"),
        ({"when": {"kind": "gamemode"}, "profile": "../x"}, "profile name"),
        ({"when": {"kind": "gamemode"}, "game_mode": "yes"}, "true or false"),
        ({"id": "a b", "when": {"kind": "gamemode"}, "game_mode": True}, "Bad rule id"),
    ]
    for rule, message in bad:
        with pytest.raises(ValueError, match=message):
            check_rule(rule)
    with pytest.raises(ValueError, match="same id"):
        check_rules([finals_rule(), finals_rule()])
    with pytest.raises(ValueError, match="list"):
        check_rules({"rules": []})


def test_a_steam_game_starts_and_ends_its_rule(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    rules.put([finals_rule()])
    assert rules.state()["status"] == {"active": False}  # not running yet

    world.link.running = [FINALS]
    rules.check()
    status = rules.state()["status"]
    assert status["active"] and status["label"] == "THE FINALS"
    assert status["done"] == [
        "profile “Gaming”",
        "Performance mode",
        "Game mode",
        "GPU profile “Fast”",
    ]
    assert status["problems"] == []
    assert world.applied == ["Gaming"]
    assert world.power.state()["profile"] == "performance"
    assert world.power.state()["holds"][0]["reason"] == "THE FINALS (Ctrl app rule)"
    # Game mode went on where it was off; the Tartarus already had it on, and keeps its own keys.
    assert world.modes["k587"] == {"enabled": True, "block": ["alt_tab", "meta"]}
    assert world.gpu.lact.current == "Fast"

    rules.check()  # still running: nothing is done again
    assert world.applied == ["Gaming"] and len(world.gpu.calls) == 1

    world.link.running = []
    rules.check()
    status = rules.state()["status"]
    assert not status["active"] and status["reason"] == "THE FINALS closed"
    assert status["restored"] == ["GPU profile", "Game mode off", "power mode", "profile “Desk”"]
    assert world.applied == ["Gaming", "Desk"]
    assert world.power.state()["profile"] == "balanced" and world.power.state()["holds"] == []
    assert world.modes["k587"]["enabled"] is False
    assert world.modes["tartarus"]["enabled"] is True  # it was on before: left alone
    assert world.gpu.lact.current == "Desk GPU" and world.gpu.lact.holds == {}


def test_a_program_by_its_windows_name(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    rules.put(
        [{"id": "p", "when": {"kind": "program", "name": "discovery.EXE"}, "power": "power-saver"}]
    )
    world.link.running = [["Z:\\home\\u\\Games\\Discovery.exe", "-dx12"]]
    rules.check()
    assert rules.state()["status"]["done"] == ["Power saver mode"]
    assert world.power.state()["profile"] == "power-saver"


def test_any_game_with_gamemode_or_game_performance(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    rules.put([{"id": "g", "when": {"kind": "gamemode"}, "game_mode": True}])
    rules.check()
    assert not rules.state()["status"]["active"]

    world.link.games = 1
    rules.check()
    assert rules.state()["status"]["active"]
    world.link.games = 0
    rules.check()
    assert not rules.state()["status"]["active"]

    # CachyOS's game-performance holds Performance through power-profiles-daemon.
    cookie = world.power_link.hold("performance", "Launched with CachyOS game-performance utility")
    rules.check()
    assert rules.state()["status"]["label"] == "A game with GameMode or game-performance"
    world.power_link.release(cookie)
    rules.check()
    assert not rules.state()["status"]["active"]


def test_the_first_rule_that_matches_runs(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    rules.put(
        [
            {
                "id": "a",
                "enabled": False,
                "when": {"kind": "program", "name": "a"},
                "profile": "Quiet",
            },
            {"id": "b", "when": {"kind": "program", "name": "b"}, "profile": "Quiet"},
            {"id": "c", "when": {"kind": "program", "name": "c"}, "profile": "Gaming"},
        ]
    )
    world.link.running = [["/usr/bin/a"], ["/usr/bin/c"]]
    rules.check()
    assert rules.state()["status"]["rule"] == "c"  # a is off
    world.link.running = [["/usr/bin/b"], ["/usr/bin/c"]]
    rules.check()
    status = rules.state()["status"]
    assert status["rule"] == "b" and status["active"]
    # c's profile was put back first (it found Desk active), then b applied its own.
    assert world.applied == ["Gaming", "Desk", "Quiet"]


def test_back_profile_and_problems(tmp_path):
    world = World(tmp_path)
    rules = world.rules(gpu=False)
    rules.put([finals_rule(back_profile="Quiet", profile="Gone", game_mode=False)])
    world.link.running = [FINALS]
    rules.check()
    status = rules.state()["status"]
    assert status["done"] == ["Performance mode"]
    assert status["problems"] == [
        "Profile “Gone”: Profile not found",
        "GPU profile: LACT isn't set up",
    ]
    world.link.running = []
    rules.check()
    assert world.applied == ["Quiet"]
    assert rules.state()["status"]["restored"] == ["power mode", "profile “Quiet”"]


def test_a_restart_mid_game_carries_on(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    rules.put([finals_rule()])
    world.link.running = [FINALS]
    rules.check()
    rules.shutdown()
    # Ctrl stopping ends its holds: power-profiles-daemon and LACT see its connections close.
    world.power_link.holds.clear()
    world.gpu.lact.release(1)
    assert world.gpu.lact.current == "Desk GPU"

    again = world.rules()
    assert again.state()["status"]["active"]
    again.check()  # still running: the holds are taken again, nothing else redone
    assert world.power.state()["profile"] == "performance"
    assert world.gpu.lact.current == "Fast" and world.gpu.calls == ["Fast", "Fast"]
    assert world.applied == ["Gaming"]
    again.check()
    assert world.gpu.calls == ["Fast", "Fast"]
    world.link.running = []
    again.check()
    assert world.applied == ["Gaming", "Desk"] and world.power.state()["holds"] == []
    assert world.modes["k587"]["enabled"] is False
    assert json.loads(world.path.read_text())["status"]["active"] is False


def test_a_thermal_mode_follows_the_game(tmp_path):
    world = World(tmp_path)
    world.thermal.profile = "custom"  # fans set by hand: put back as they were
    rules = world.rules()
    rule = {"id": "t", "when": {"kind": "program", "name": "Discovery.exe"}, "thermal": "quiet"}
    rules.put([rule])
    world.link.running = [["Z:\\home\\u\\Games\\Discovery.exe"]]
    rules.check()
    status = rules.state()["status"]
    assert world.thermal.profile == "quiet" and status["done"] == ["Quiet thermal mode"]
    # A restart mid-game remembers what to put back.
    rules.shutdown()
    again = world.rules()
    again.check()
    assert world.thermal.profile == "quiet"
    world.link.running = []
    again.check()
    status = again.state()["status"]
    assert world.thermal.profile == "custom" and status["restored"] == ["thermal mode"]

    # Already in that mode: nothing to put back.
    world.thermal.profile = "quiet"
    world.link.running = [["Discovery.exe"]]
    again.check()
    world.thermal.profile = "balanced"  # changed by hand while it ran: left alone
    world.link.running = []
    again.check()
    assert world.thermal.profile == "balanced" and again.state()["status"]["restored"] == []

    # Changed while it ran, by hand or by a restart's Custom: left alone.
    for meanwhile in ("balanced-performance", "custom"):
        world.thermal.profile = "balanced"
        world.link.running = [["Discovery.exe"]]
        again.check()
        assert world.thermal.profile == "quiet"
        world.thermal.profile = meanwhile
        world.link.running = []
        again.check()
        assert world.thermal.profile == meanwhile and again.state()["status"]["restored"] == []

    # A computer without modes: said, nothing else fails.
    none = world.rules(thermal=False)
    world.link.running = [["Discovery.exe"]]
    none.check()
    assert none.state()["status"]["problems"] == [
        "Quiet thermal mode: this computer's firmware offers no thermal modes"
    ]


def test_changing_a_running_rule_ends_it(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    rules.put([finals_rule()])
    world.link.running = [FINALS]
    rules.check()
    state = rules.put([finals_rule(power=None)])
    status = state["status"]
    # Ended and started again with the new settings, since the game still runs.
    assert status["active"] and "Performance mode" not in status["done"]
    assert world.power.state()["holds"] == []
    rules.put([])
    assert not rules.state()["status"]["active"]
    assert rules.state()["status"]["reason"] == "the rule was changed"


def test_nothing_is_read_without_a_rule_on(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    rules.check()
    rules.put([finals_rule(enabled=False)])
    assert world.link.asked == 0


def test_damaged_file_and_mock_mode(tmp_path):
    world = World(tmp_path)
    world.path.write_text(json.dumps({"rules": [finals_rule(), {"when": 1}], "status": "x"}))
    rules = world.rules()
    assert [r["id"] for r in rules.state()["rules"]] == ["finals"]
    assert rules.state()["status"] == {"active": False}

    memory = World(tmp_path / "m", persist=False)
    rules = memory.rules()
    rules.put([finals_rule()])
    assert not memory.path.exists()


def test_apps_lists_programs_and_steam_games(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    world.link.running = [
        FINALS,
        ["/usr/bin/kwin_wayland"],
        ["/usr/lib/firefox/firefox"],
        ["xdg-portal"],
    ]
    world.link.running.append(["Z:\\home\\u\\Games\\Discovery.exe"])
    world.link.running.append(["chrome --type=zygote --no-sandbox"])
    world.link.running.append(["npm run dev"])
    world.link.running.append(["C:\\Games\\The Witcher 3.exe"])
    apps = rules.apps()
    assert apps["running"] == ["chrome", "Discovery.exe", "firefox", "The Witcher 3.exe"]
    assert apps["steam"] == [{"appid": 2073850, "name": "THE FINALS"}]


def test_system_link_reads_proc_and_steam(tmp_path):
    proc = tmp_path / "proc"
    for pid, cmdline, comm in [
        ("10", b"/usr/bin/game\0--fast\0", "game"),
        ("11", b"", "kthread"),
        ("self", b"x\0", "x"),
    ]:
        (proc / pid).mkdir(parents=True)
        (proc / pid / "cmdline").write_bytes(cmdline)
        (proc / pid / "comm").write_text(comm + "\n")
    home = tmp_path / "home"
    steam = home / ".local/share/Steam/steamapps"
    other = tmp_path / "games/steamapps"
    steam.mkdir(parents=True)
    other.mkdir(parents=True)
    (steam / "libraryfolders.vdf").write_text(
        f'"libraryfolders"\n{{\n "0"\n {{\n  "path"  "{home}/.local/share/Steam"\n }}\n'
        f' "1"\n {{\n  "path"  "{tmp_path}/games"\n }}\n}}\n'
    )
    for folder, n, appid, name in [
        (steam, 1, 2073850, "THE FINALS"),
        (other, 2, 1493710, "Proton Experimental"),
        (other, 3, 228980, "Steamworks Common Redistributables"),
        (other, 4, 447040, "Watch_Dogs 2"),
    ]:
        manifest = f'"AppState"\n{{\n "appid" "{appid}"\n "name" "{name}"\n}}\n'
        (folder / f"appmanifest_{n}.acf").write_text(manifest)

    link = SystemLink(proc=proc, home=home)
    assert link.processes() == [({"game"}, ["/usr/bin/game", "--fast"])]
    assert link.steam_games() == [
        {"appid": 2073850, "name": "THE FINALS"},
        {"appid": 447040, "name": "Watch_Dogs 2"},
    ]
    assert os.getuid() == (proc / "10").stat().st_uid


def test_the_loop(tmp_path):
    world = World(tmp_path)
    rules = world.rules()
    rules.interval = 0.01
    rules.put([finals_rule()])
    world.link.running = [FINALS]
    rules.start()
    try:
        for _ in range(200):
            if rules.state()["status"].get("active"):
                break
            time.sleep(0.01)
        assert rules.state()["status"]["active"]
    finally:
        rules.shutdown()
