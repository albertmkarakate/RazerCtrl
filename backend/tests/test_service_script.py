"""scripts/service.sh (`npm run service`), against a stand-in for systemctl that only notes what
it's asked. Nothing is installed or started: the service file goes to a throwaway folder."""

import os
import pathlib
import shutil
import socket
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "service.sh"
FAKE_SYSTEMCTL = """#!/usr/bin/env bash
echo "$*" >> "$SYSTEMCTL_LOG"
case "$*" in
    *show-environment*) exit "${FAKE_NO_SYSTEMD:-0}" ;;
    *is-active*) exit "${FAKE_ACTIVE:-3}" ;;
esac
exit 0
"""


@pytest.fixture
def run(tmp_path):
    """run(command, script=..., **env): the script's result, with .calls (what systemctl got)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "systemctl").write_text(FAKE_SYSTEMCTL)
    (bin_dir / "systemctl").chmod(0o755)
    log = tmp_path / "systemctl.log"

    def run(*args, script=SCRIPT, **env):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("RAZERCTRL_")}
        clean.update(
            PATH=f"{bin_dir}:{os.environ['PATH']}",
            SYSTEMCTL_LOG=str(log),
            XDG_CONFIG_HOME=str(tmp_path / "config"),
            **env,
        )
        result = subprocess.run(
            ["bash", str(script), *args], env=clean, capture_output=True, text=True, timeout=60
        )
        result.calls = log.read_text().splitlines() if log.exists() else []
        log.unlink(missing_ok=True)
        return result

    run.unit = tmp_path / "config" / "systemd" / "user" / "razerctrl-backend.service"
    return run


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_enable_installs_the_service_without_starting_it(run):
    result = run("enable")
    assert result.returncode == 0, result.stderr
    assert result.calls == [
        "--user show-environment",
        "--user daemon-reload",
        "--user enable razerctrl-backend.service",
    ]
    unit = run.unit.read_text()
    assert f"WorkingDirectory={ROOT}\n" in unit
    assert f'ExecStart="{ROOT}/.venv/bin/python" "{ROOT}/backend/run.py"\n' in unit
    assert "Environment=RAZERCTRL_RELOAD=0\n" in unit
    assert "Description=RazerCtrl (http://localhost:8000)\n" in unit
    assert "WantedBy=default.target\n" in unit
    assert "RAZERCTRL_PORT" not in unit and "RAZERCTRL_HOST" not in unit


def test_the_service_keeps_host_and_port(run):
    assert run("enable", RAZERCTRL_HOST="0.0.0.0", RAZERCTRL_PORT="8123").returncode == 0
    unit = run.unit.read_text()
    assert 'Environment="RAZERCTRL_HOST=0.0.0.0"\n' in unit
    assert 'Environment="RAZERCTRL_PORT=8123"\n' in unit
    assert "Description=RazerCtrl (http://localhost:8123)\n" in unit


def test_folders_with_spaces_and_percent_signs(run, tmp_path):
    # systemd expands % in unit files, so it's written as %%.
    app = tmp_path / "my apps 100%" / "RazerCtrl"
    (app / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, app / "scripts")
    assert run("enable", script=app / "scripts" / "service.sh").returncode == 0
    escaped = str(app).replace("%", "%%")
    unit = run.unit.read_text()
    assert f"WorkingDirectory={escaped}\n" in unit
    assert f'ExecStart="{escaped}/.venv/bin/python" "{escaped}/backend/run.py"\n' in unit


def test_start_refuses_while_something_else_uses_the_port(run):
    with socket.socket() as server:  # e.g. `npm run dev`
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        result = run("start", RAZERCTRL_PORT=str(port))
    assert result.returncode == 1
    assert f"already using port {port}" in result.stderr
    assert result.calls == [
        "--user show-environment",
        "--user is-active --quiet razerctrl-backend.service",
    ]
    assert not run.unit.exists()


def test_start_needs_the_app_set_up(run, tmp_path):
    app = tmp_path / "RazerCtrl"
    (app / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, app / "scripts")
    result = run("start", script=app / "scripts" / "service.sh", RAZERCTRL_PORT=str(free_port()))
    assert result.returncode == 1
    assert "npm run setup" in result.stderr
    assert not run.unit.exists()


def test_start_needs_systemd(run):
    result = run("start", FAKE_NO_SYSTEMD="1")
    assert result.returncode == 1
    assert "no systemd user session" in result.stderr
    assert not run.unit.exists()


def test_remove(run):
    assert run("enable").returncode == 0
    result = run("remove")
    assert result.returncode == 0, result.stderr
    assert "--user disable --now razerctrl-backend.service" in result.calls
    assert "--user daemon-reload" in result.calls
    assert not run.unit.exists()


def test_unknown_command(run):
    result = run("restart")
    assert result.returncode == 1
    assert "Usage" in result.stderr
