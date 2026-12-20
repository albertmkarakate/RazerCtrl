#!/usr/bin/env bash
# Runs the app as a systemd user service, so it starts when you log in and keeps running
# without a terminal. No sudo needed.
#
#   npm run service          build the app, install the service and (re)start it
#   npm run service:remove   stop the service and remove it
#   scripts/service.sh enable   install the service without starting it (install.sh uses this:
#                               the service starts at the next login, once new groups apply)
#
# RAZERCTRL_HOST and RAZERCTRL_PORT, if set, are kept in the service.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT=razerctrl-backend.service
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
PORT="${RAZERCTRL_PORT:-8000}"
# Where to reach the backend from this computer.
CHECK_HOST="${RAZERCTRL_HOST:-127.0.0.1}"
case "$CHECK_HOST" in
    0.0.0.0 | ::) CHECK_HOST=127.0.0.1 ;;
esac

fail() {
    echo "!!  $*" >&2
    exit 1
}

# systemd expands % in unit files: write it as %%.
esc() {
    printf '%s' "${1//%/%%}"
}

write_unit() {
    echo "==> Installing the razerctrl-backend user service"
    mkdir -p "$UNIT_DIR"
    {
        echo "[Unit]"
        echo "Description=Ctrl app (http://localhost:$PORT)"
        echo "After=openrazer-daemon.service"
        echo
        echo "[Service]"
        echo "Type=simple"
        echo "WorkingDirectory=$(esc "$ROOT")"
        echo "ExecStart=\"$(esc "$ROOT")/.venv/bin/python\" \"$(esc "$ROOT")/backend/run.py\""
        echo "Environment=RAZERCTRL_RELOAD=0"
        if [ -n "${RAZERCTRL_HOST:-}" ]; then echo "Environment=\"RAZERCTRL_HOST=$(esc "$RAZERCTRL_HOST")\""; fi
        if [ -n "${RAZERCTRL_PORT:-}" ]; then echo "Environment=\"RAZERCTRL_PORT=$(esc "$RAZERCTRL_PORT")\""; fi
        echo "Restart=always"
        echo "RestartSec=3"
        echo
        echo "[Install]"
        echo "WantedBy=default.target"
    } >"$UNIT_DIR/$UNIT"
    systemctl --user daemon-reload
    systemctl --user enable "$UNIT"
}

need_systemd() {
    systemctl --user show-environment >/dev/null 2>&1 ||
        fail "There's no systemd user session here, so the Ctrl app can't run as a service. Start it with: npm start"
}

port_taken() {
    (exec 3<>"/dev/tcp/$CHECK_HOST/$PORT") 2>/dev/null
}

healthy() {
    "$ROOT/.venv/bin/python" - "http://$CHECK_HOST:$PORT/api/health" <<'EOF' 2>/dev/null
import sys
import urllib.request

with urllib.request.urlopen(sys.argv[1], timeout=2) as response:
    sys.exit(0 if response.status == 200 else 1)
EOF
}

start() {
    need_systemd
    # Something else on the port (`npm run dev`, `npm start`) would keep the service from starting.
    if port_taken && ! systemctl --user is-active --quiet "$UNIT"; then
        fail "Something is already using port $PORT, probably the Ctrl app started with npm run dev or npm start. Stop it, then run npm run service again."
    fi
    [ -x "$ROOT/.venv/bin/python" ] && [ -d "$ROOT/frontend/node_modules" ] ||
        fail "The Ctrl app isn't set up yet. Run npm run setup first."

    echo "==> Building the app"
    npm run --silent build --prefix "$ROOT/frontend" >/dev/null
    write_unit
    echo "==> Starting it"
    systemctl --user restart "$UNIT"
    for _ in $(seq 40); do
        if healthy; then
            echo "--------------------------------------------------"
            echo "The Ctrl app runs at http://localhost:$PORT and starts when you log in."
            echo "Stop it for now:   systemctl --user stop razerctrl-backend"
            echo "Remove it:         npm run service:remove"
            echo "--------------------------------------------------"
            return
        fi
        sleep 0.5
    done
    systemctl --user status --no-pager --lines=20 "$UNIT" >&2 || true
    fail "The service didn't answer on port $PORT within 20 seconds. Its log: journalctl --user -u razerctrl-backend"
}

remove() {
    need_systemd
    echo "==> Stopping and removing the razerctrl-backend user service"
    systemctl --user disable --now "$UNIT" 2>/dev/null || true
    rm -f "$UNIT_DIR/$UNIT"
    systemctl --user daemon-reload
    systemctl --user reset-failed "$UNIT" 2>/dev/null || true
    echo "The Ctrl app no longer starts when you log in. Start it by hand with: npm start"
}

case "${1:-start}" in
    start) start ;;
    enable)
        need_systemd
        write_unit
        ;;
    remove) remove ;;
    *) fail "Usage: scripts/service.sh [start|enable|remove]" ;;
esac
