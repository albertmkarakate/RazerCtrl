"""scripts/launcher.sh (`npm run launcher`, `npm run open`), with stand-ins for systemctl,
systemd-run, flatpak, the browsers and the notifications that only note what they're asked. The menu
entry goes to a throwaway folder, and "RazerCtrl" is a small web server that answers /api/health."""

import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "launcher.sh"
ICON = ROOT / "frontend" / "public" / "razerctrl.svg"
HEALTH = {"status": "ok", "mode": "mock", "daemon": True}
# What the launcher may use from the computer: no real browser, systemd or flatpak gets in.
TOOLS = ["bash", "cp", "dirname", "mkdir", "nohup", "rm", "seq", "sleep"]

LOGGER = """#!/usr/bin/env bash
echo "${0##*/} $*${CHROME_DESKTOP:+ CHROME_DESKTOP=$CHROME_DESKTOP}" >> "$CALLS"
"""
FAKES = {
    "systemctl": """#!/usr/bin/env bash
echo "systemctl $*" >> "$CALLS"
case "$*" in
    *show-environment*) exit "${FAKE_NO_SYSTEMD:-0}" ;;
    "--user cat razerctrl-backend.service") [ -n "${FAKE_SERVICE:-}" ] ;;
    *is-active*) exit "${FAKE_APP_ACTIVE:-3}" ;;
    "--user start razerctrl-backend.service") "$START_SERVER" ;;
esac
""",
    # The real ones start the command and return; so do these (the stand-in for RazerCtrl's
    # python starts the server in the background).
    "systemd-run": '#!/usr/bin/env bash\necho "systemd-run $*" >> "$CALLS"\n"${@: -2}"\n',
    "setsid": '#!/usr/bin/env bash\necho "setsid $*" >> "$CALLS"\n[ "$1" = -f ] && shift\n"$@"\n',
    "flatpak": """#!/usr/bin/env bash
echo "flatpak $*${CHROME_DESKTOP:+ CHROME_DESKTOP=$CHROME_DESKTOP}" >> "$CALLS"
if [ "$1" = info ]; then [[ " ${FAKE_FLATPAKS:-} " == *" $2 "* ]]; fi
""",
    "xdg-mime": '#!/usr/bin/env bash\necho "${FAKE_DEFAULT_BROWSER:-}"\n',
    "npm": """#!/usr/bin/env bash
echo "npm $*" >> "$CALLS"
[ -z "${FAKE_BUILD_FAILS:-}" ] || exit 1
mkdir -p "${@: -1}/dist" && echo built > "${@: -1}/dist/index.html"
""",
    "notify-send": LOGGER,
    "xdg-open": LOGGER,
}
SERVER = f"""import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({HEALTH!r}).encode())

    def log_message(self, *args):
        pass


HTTPServer(("127.0.0.1", int(sys.argv[1])), Health).serve_forever()
"""


class Health(BaseHTTPRequestHandler):
    body = HEALTH

    def do_GET(self):
        self.send_response(200 if self.path == "/api/health" else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(self.body).encode())

    def log_message(self, *args):
        pass


class Other(Health):
    """Another program on the port, with an /api/health of its own."""

    body = {"status": "ok"}


@pytest.fixture
def serve():
    """serve(handler=Health) -> the port of a web server answering like RazerCtrl."""
    servers = []

    def serve(handler=Health, port=0):
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_address[1]

    yield serve
    for server in servers:
        server.shutdown()
        server.server_close()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def run(tmp_path):
    """run(command, script=..., **env): the script's result, with .calls (what the stand-ins
    got)."""
    bin_dir, tools = tmp_path / "bin", tmp_path / "tools"
    bin_dir.mkdir()
    tools.mkdir()
    for tool in TOOLS:
        (tools / tool).symlink_to(shutil.which(tool))
    for name, text in FAKES.items():
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    (tmp_path / "server.py").write_text(SERVER)
    pids = tmp_path / "pids"
    start_server = tmp_path / "start-server"
    start_server.write_text(
        f'#!/usr/bin/env bash\nnohup "{sys.executable}" "{tmp_path / "server.py"}" '
        '"$RAZERCTRL_PORT" >/dev/null 2>&1 &\necho $! >> "$PIDS"\n'
    )
    start_server.chmod(0o755)
    calls = tmp_path / "calls.log"

    def run(*args, script=SCRIPT, **env):
        if args[:1] in [(), ("open",)]:
            assert (
                "RAZERCTRL_PORT" in env
            ), "open needs a port of its own, away from a real RazerCtrl"
        clean = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("RAZERCTRL_", "FAKE_", "XDG_")) and k != "CHROME_DESKTOP"
        }
        clean.update(
            PATH=f"{bin_dir}:{tools}",
            HOME=str(tmp_path / "home"),
            XDG_DATA_HOME=str(tmp_path / "data"),
            XDG_STATE_HOME=str(tmp_path / "state"),
            CALLS=str(calls),
            PIDS=str(pids),
            START_SERVER=str(start_server),
            **env,
        )
        result = subprocess.run(
            ["bash", str(script), *args], env=clean, capture_output=True, text=True, timeout=60
        )
        result.calls = calls.read_text().splitlines() if calls.exists() else []
        calls.unlink(missing_ok=True)
        return result

    def browser(name):
        (bin_dir / name).write_text(LOGGER)
        (bin_dir / name).chmod(0o755)

    def app(name="RazerCtrl", built=True, set_up=True):
        """A copy of the app whose python starts the stand-in server."""
        folder = tmp_path / name
        (folder / "scripts").mkdir(parents=True)
        shutil.copy(SCRIPT, folder / "scripts")
        (folder / "frontend" / "public").mkdir(parents=True)
        shutil.copy(ICON, folder / "frontend" / "public")
        if set_up:
            (folder / ".venv" / "bin").mkdir(parents=True)
            shutil.copy(start_server, folder / ".venv" / "bin" / "python")
            (folder / "frontend" / "node_modules").mkdir()
        if built:
            (folder / "frontend" / "dist").mkdir()
            (folder / "frontend" / "dist" / "index.html").write_text("built")
        return folder

    run.browser, run.app = browser, app
    run.entry = tmp_path / "data" / "applications" / "razerctrl.desktop"
    run.icon = tmp_path / "data" / "icons" / "hicolor" / "scalable" / "apps" / "razerctrl.svg"
    run.log = tmp_path / "state" / "razerctrl" / "app.log"
    yield run
    for pid in pids.read_text().split() if pids.exists() else []:
        try:
            os.kill(int(pid), 15)
        except ProcessLookupError:
            pass


def entry(path):
    """The desktop file's keys."""
    lines = path.read_text().splitlines()
    assert lines[0] == "[Desktop Entry]"
    return dict(line.split("=", 1) for line in lines[1:])


def exec_args(value):
    """Splits an Exec value as the desktop entry spec says a launcher does, refusing what it
    doesn't allow."""
    # The file's own escapes come off first; it has only these.
    unescaped, i = "", 0
    while i < len(value):
        if value[i] == "\\":
            unescaped += {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}[value[i + 1]]
            i += 2
        else:
            unescaped += value[i]
            i += 1
    value = unescaped
    args, arg, quoted, i = [], None, False, 0
    while i < len(value):
        c = value[i]
        if c in "`$\\" and not quoted:
            raise ValueError(f"{c} outside quotes in {value}")
        if quoted and c in "`$":
            raise ValueError(f"unescaped {c} in {value}")
        if quoted and c == "\\":
            assert value[i + 1] in '"`$\\', value
            arg += value[i + 1]
            i += 1
        elif c == '"':
            quoted = not quoted
            arg = arg or ""
        elif c == " " and not quoted:
            if arg is not None:
                args.append(arg)
            arg = None
        else:
            arg = (arg or "") + c
        i += 1
    if arg is not None:
        args.append(arg)
    return [a.replace("%%", "%") for a in args]


def browser_calls(result):
    return [c for c in result.calls if not c.startswith(("setsid", "systemctl", "flatpak info"))]


# The menu entry


def test_install_adds_the_menu_entry_and_icon(run):
    result = run("install")
    assert result.returncode == 0, result.stderr
    keys = entry(run.entry)
    assert keys["Type"] == "Application"
    assert keys["Name"] == "RazerCtrl"
    assert keys["Icon"] == "razerctrl"
    assert keys["Terminal"] == "false"
    assert keys["Exec"] == f'bash "{ROOT}/scripts/launcher.sh" open'
    assert run.icon.read_bytes() == ICON.read_bytes()
    # No browser that opens app windows, so no window to match.
    assert keys["StartupNotify"] == "false"
    assert "StartupWMClass" not in keys


def test_the_menu_entry_is_valid(run):
    validate = shutil.which("desktop-file-validate")
    if not validate:
        pytest.skip("desktop-file-validate isn't installed")
    run.browser("brave")
    assert run("install", RAZERCTRL_PORT="8123", RAZERCTRL_HOST="0.0.0.0").returncode == 0
    checked = subprocess.run([validate, str(run.entry)], capture_output=True, text=True)
    assert checked.returncode == 0 and not checked.stdout, checked.stdout


@pytest.mark.parametrize(
    "default, installed, flatpaks, window",
    [
        # Flatpak Chrome as the default browser (checked against a real one).
        (
            "com.google.Chrome.desktop",
            ["brave"],
            "com.google.Chrome",
            "com.google.Chrome.flextop.chrome-localhost__-Default",
        ),
        # Firefox is the default: the first browser that opens app windows.
        ("firefox.desktop", ["brave", "microsoft-edge-stable"], "", "brave-localhost__-Default"),
        (
            "microsoft-edge.desktop",
            ["brave", "microsoft-edge-stable"],
            "",
            "msedge-localhost__-Default",
        ),
        ("", ["chromium"], "", "chrome-localhost__-Default"),
    ],
)
def test_the_menu_entry_matches_the_window(run, default, installed, flatpaks, window):
    for name in installed:
        run.browser(name)
    result = run("install", FAKE_DEFAULT_BROWSER=default, FAKE_FLATPAKS=flatpaks)
    assert result.returncode == 0, result.stderr
    keys = entry(run.entry)
    assert keys["StartupWMClass"] == window
    assert keys["StartupNotify"] == "true"


def test_the_menu_entry_keeps_host_port_and_browser(run):
    result = run(
        "install",
        RAZERCTRL_HOST="0.0.0.0",
        RAZERCTRL_PORT="8123",
        RAZERCTRL_BROWSER="my-browser --incognito",
    )
    assert result.returncode == 0, result.stderr
    keys = entry(run.entry)
    assert exec_args(keys["Exec"]) == [
        "env",
        "RAZERCTRL_HOST=0.0.0.0",
        "RAZERCTRL_PORT=8123",
        "RAZERCTRL_BROWSER=my-browser --incognito",
        "bash",
        f"{ROOT}/scripts/launcher.sh",
        "open",
    ]
    # Its own browser's window class isn't known.
    assert "StartupWMClass" not in keys


def test_the_menu_entry_for_another_host_and_port(run):
    run.browser("chromium")
    assert run("install", RAZERCTRL_HOST="192.168.1.20", RAZERCTRL_PORT="8123").returncode == 0
    assert entry(run.entry)["StartupWMClass"] == "chrome-192.168.1.20__-Default"


def test_folders_with_awkward_names(run):
    # Quotes, $, `, \ and % all mean something in an Exec line.
    app = run.app(name='my "apps" $HOME `x` 100% back\\slash')
    assert run("install", script=app / "scripts" / "launcher.sh").returncode == 0, app
    keys = entry(run.entry)
    assert exec_args(keys["Exec"]) == ["bash", f"{app}/scripts/launcher.sh", "open"]
    assert "%%" in keys["Exec"]
    validate = shutil.which("desktop-file-validate")
    if validate:
        checked = subprocess.run([validate, str(run.entry)], capture_output=True, text=True)
        assert checked.returncode == 0 and not checked.stdout, checked.stdout


def test_remove(run):
    assert run("install").returncode == 0
    result = run("remove")
    assert result.returncode == 0, result.stderr
    assert not run.entry.exists() and not run.icon.exists()


def test_unknown_command(run):
    result = run("restart")
    assert result.returncode == 1
    assert "Usage" in result.stderr


# Opening the window


def test_open_uses_the_default_browser(run, serve):
    port = serve()
    run.browser("brave")
    result = run(
        "open",
        RAZERCTRL_PORT=str(port),
        FAKE_DEFAULT_BROWSER="com.google.Chrome.desktop",
        FAKE_FLATPAKS="com.google.Chrome",
    )
    assert result.returncode == 0, result.stderr
    assert browser_calls(result) == [
        f"flatpak run com.google.Chrome --profile-directory=Default --app=http://localhost:{port}/"
    ]
    # RazerCtrl was running: nothing was started.
    assert not any(c.startswith(("systemd-run", "systemctl --user start")) for c in result.calls)


def test_open_falls_back_to_a_browser_that_opens_app_windows(run, serve):
    port = serve()
    run.browser("brave")
    run.browser("vivaldi-stable")
    result = run("open", RAZERCTRL_PORT=str(port), FAKE_DEFAULT_BROWSER="firefox.desktop")
    assert result.returncode == 0, result.stderr
    assert browser_calls(result) == [
        f"brave --profile-directory=Default --app=http://localhost:{port}/"
    ]


def test_open_in_a_tab_without_such_a_browser(run, serve):
    port = serve()
    result = run("open", RAZERCTRL_PORT=str(port), FAKE_DEFAULT_BROWSER="firefox.desktop")
    assert result.returncode == 0, result.stderr
    assert browser_calls(result) == [f"xdg-open http://localhost:{port}/"]
    assert "browser tab" in result.stdout


def test_open_with_a_browser_of_your_own(run, serve):
    port = serve()
    run.browser("my-browser")
    result = run("open", RAZERCTRL_PORT=str(port), RAZERCTRL_BROWSER="my-browser --incognito")
    assert result.returncode == 0, result.stderr
    assert browser_calls(result) == [f"my-browser --incognito --app=http://localhost:{port}/"]


def test_open_doesnt_pass_on_another_apps_desktop_name(run, serve):
    # A terminal in VS Code sets CHROME_DESKTOP=code.desktop; Chrome would name the window after it.
    port = serve()
    run.browser("chromium")
    result = run("open", RAZERCTRL_PORT=str(port), CHROME_DESKTOP="code.desktop")
    assert browser_calls(result) == [
        f"chromium --profile-directory=Default --app=http://localhost:{port}/"
    ]


def test_open_starts_the_service(run):
    port = free_port()
    run.browser("chromium")
    result = run("open", RAZERCTRL_PORT=str(port), FAKE_SERVICE="1")
    assert result.returncode == 0, result.stderr
    assert "systemctl --user start razerctrl-backend.service" in result.calls
    assert not any(c.startswith("systemd-run") for c in result.calls)
    assert browser_calls(result) == [
        f"chromium --profile-directory=Default --app=http://localhost:{port}/"
    ]


def test_open_starts_razerctrl_until_you_log_out(run):
    app, port = run.app(name="my apps/RazerCtrl"), free_port()
    run.browser("chromium")
    result = run("open", script=app / "scripts" / "launcher.sh", RAZERCTRL_PORT=str(port))
    assert result.returncode == 0, result.stderr
    started = [c for c in result.calls if c.startswith("systemd-run")]
    assert started == [
        "systemd-run --user --quiet --collect --unit=razerctrl-app.service"
        " --description=RazerCtrl (started by its launcher)"
        f" --working-directory={app} -E RAZERCTRL_RELOAD=0 -E RAZERCTRL_PORT={port}"
        f" {app}/.venv/bin/python {app}/backend/run.py"
    ]
    assert not any(c.startswith("npm") for c in result.calls)
    assert browser_calls(result)[-1] == (
        f"chromium --profile-directory=Default --app=http://localhost:{port}/"
    )


def test_open_waits_for_razerctrl_already_starting(run, serve):
    # Opened twice in a row: the first one's razerctrl-app unit is still starting.
    port = free_port()
    threading.Timer(1, serve, kwargs={"port": port}).start()
    result = run(
        "open",
        script=run.app() / "scripts" / "launcher.sh",
        RAZERCTRL_PORT=str(port),
        FAKE_APP_ACTIVE="0",
    )
    assert result.returncode == 0, result.stderr
    assert not any(c.startswith("systemd-run") for c in result.calls)


def test_open_builds_the_app_first(run):
    app, port = run.app(built=False), free_port()
    result = run("open", script=app / "scripts" / "launcher.sh", RAZERCTRL_PORT=str(port))
    assert result.returncode == 0, result.stderr
    assert f"npm run --silent build --prefix {app}/frontend" in result.calls
    assert (app / "frontend" / "dist" / "index.html").exists()


def test_open_says_when_the_build_fails(run):
    app = run.app(built=False)
    result = run(
        "open",
        script=app / "scripts" / "launcher.sh",
        RAZERCTRL_PORT=str(free_port()),
        FAKE_BUILD_FAILS="1",
    )
    assert result.returncode == 1
    assert "Building RazerCtrl failed" in result.stderr
    assert any(
        c.startswith("notify-send") and "Building RazerCtrl failed" in c for c in result.calls
    )


def test_open_without_systemd(run):
    app, port = run.app(), free_port()
    result = run(
        "open",
        script=app / "scripts" / "launcher.sh",
        RAZERCTRL_PORT=str(port),
        FAKE_NO_SYSTEMD="1",
    )
    assert result.returncode == 0, result.stderr
    assert f"setsid -f {app}/.venv/bin/python {app}/backend/run.py" in result.calls
    assert run.log.exists()


def test_open_needs_the_app_set_up(run):
    app = run.app(set_up=False)
    result = run("open", script=app / "scripts" / "launcher.sh", RAZERCTRL_PORT=str(free_port()))
    assert result.returncode == 1
    assert "npm run setup" in result.stderr
    # Opened from the app menu, a notification is the only place to say so.
    assert [c for c in result.calls if c.startswith("notify-send")] == [
        "notify-send --app-name=RazerCtrl --icon=razerctrl RazerCtrl didn't open"
        f" RazerCtrl isn't set up yet. Run npm run setup in {app} first."
    ]


def test_open_refuses_another_program_on_the_port(run, serve):
    port = serve(Other)
    run.browser("chromium")
    result = run("open", script=run.app() / "scripts" / "launcher.sh", RAZERCTRL_PORT=str(port))
    assert result.returncode == 1
    assert f"Something else is using port {port}" in result.stderr
    assert not any(c.startswith(("chromium", "systemd-run")) for c in result.calls)
