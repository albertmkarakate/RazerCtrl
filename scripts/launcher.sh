#!/usr/bin/env bash
# Opens the app in a window of its own, and puts it in the app menu. No sudo needed.
#
#   npm run open              open the app's window, starting the app first if it isn't running
#   npm run launcher          add the app to the app menu
#   npm run launcher:remove   take it off the app menu
#
# The window is an app window of Chrome, Chromium, Brave, Edge or Vivaldi: the default browser if
# it's one of them, else the first one installed (RAZERCTRL_BROWSER names another command). Without
# any of them the app opens in a tab of the default browser.
# RAZERCTRL_HOST, RAZERCTRL_PORT and RAZERCTRL_BROWSER, if set when the launcher is added, are kept
# in it.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DESKTOP_FILE="$DATA/applications/razerctrl.desktop"
ICON_THEME="$DATA/icons/hicolor"
ICON_FILE="$ICON_THEME/scalable/apps/razerctrl.svg"
ICON_SOURCE="$ROOT/frontend/public/razerctrl.svg"
SERVICE=razerctrl-backend.service
# When neither the service nor anything else runs the app, the launcher starts it in this unit,
# which runs until you log out.
APP_UNIT=razerctrl-app.service
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/razerctrl/app.log"
PORT="${RAZERCTRL_PORT:-8000}"
# Where to reach the app from this computer.
CHECK_HOST="${RAZERCTRL_HOST:-127.0.0.1}"
case "$CHECK_HOST" in
    0.0.0.0 | ::) CHECK_HOST=127.0.0.1 ;;
esac
case "$CHECK_HOST" in
    # The address the README gives, so the window shares settings kept in the browser with it.
    127.0.0.1 | localhost) ADDRESS="localhost:$PORT" ;;
    *:*) ADDRESS="[$CHECK_HOST]:$PORT" ;;
    *) ADDRESS="$CHECK_HOST:$PORT" ;;
esac
URL="http://$ADDRESS/"

# Chromium-based browsers open a page as an app window: no tabs or address bar, and its own entry
# in the task bar. Each line: the browser's desktop file, its command (flatpak:ID for a Flatpak),
# and how it starts the class of an app window, which is <that>-<host>__-<profile> (Flatpaks put
# <ID>.flextop. in front). The app menu entry gives that class so the task bar matches the window
# to it.
BROWSERS=(
    "google-chrome.desktop google-chrome-stable chrome"
    "google-chrome.desktop google-chrome chrome"
    "com.google.Chrome.desktop flatpak:com.google.Chrome chrome"
    "chromium.desktop chromium chrome"
    "chromium-browser.desktop chromium-browser chrome"
    "org.chromium.Chromium.desktop flatpak:org.chromium.Chromium chrome"
    "io.github.ungoogled_software.ungoogled_chromium.desktop flatpak:io.github.ungoogled_software.ungoogled_chromium chrome"
    "brave-browser.desktop brave brave"
    "brave-browser.desktop brave-browser brave"
    "com.brave.Browser.desktop flatpak:com.brave.Browser brave"
    "microsoft-edge.desktop microsoft-edge-stable msedge"
    "microsoft-edge.desktop microsoft-edge msedge"
    "com.microsoft.Edge.desktop flatpak:com.microsoft.Edge msedge"
    "vivaldi-stable.desktop vivaldi-stable vivaldi"
    "com.vivaldi.Vivaldi.desktop flatpak:com.vivaldi.Vivaldi vivaldi"
)
# The browser profile the window opens in, so its class is always the same.
PROFILE=Default

NOTIFY=0

fail() {
    echo "!!  $*" >&2
    # Opened from the app menu there's no terminal to show this in.
    if [ "$NOTIFY" = 1 ] && command -v notify-send >/dev/null 2>&1; then
        notify-send --app-name=Ctrl --icon=razerctrl "The Ctrl app didn't open" "$*" 2>/dev/null ||
            true
    fi
    exit 1
}

port_taken() {
    (exec 3<>"/dev/tcp/$CHECK_HOST/$PORT") 2>/dev/null
}

# Is the app answering? Checks what /api/health says, so another program on the port doesn't count.
running() {
    (
        exec 3<>"/dev/tcp/$CHECK_HOST/$PORT" || exit 1
        printf 'GET /api/health HTTP/1.0\r\nHost: %s\r\n\r\n' "$ADDRESS" >&3
        reply=""
        IFS= read -r -d '' -t 3 reply <&3 || true
        [[ $reply == HTTP/1.[01]\ 200* && $reply == *'"daemon"'* ]]
    ) 2>/dev/null
}

have_systemd() {
    command -v systemd-run >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1
}

start_razerctrl() {
    local log_hint
    if have_systemd && systemctl --user cat "$SERVICE" >/dev/null 2>&1; then
        # Installed with npm run service, but stopped.
        echo "==> Starting the razerctrl-backend service"
        log_hint="journalctl --user -u razerctrl-backend"
        systemctl --user start "$SERVICE" ||
            fail "The razerctrl-backend service didn't start. Its log: $log_hint"
    else
        [ -x "$ROOT/.venv/bin/python" ] && [ -d "$ROOT/frontend/node_modules" ] ||
            fail "The Ctrl app isn't set up yet. Run npm run setup in $ROOT first."
        if [ ! -f "$ROOT/frontend/dist/index.html" ]; then
            echo "==> Building the app"
            npm run --silent build --prefix "$ROOT/frontend" >/dev/null 2>&1 ||
                fail "Building the Ctrl app failed. Run npm run build in $ROOT to see why."
        fi
        echo "==> Starting the Ctrl app"
        if have_systemd; then
            log_hint="journalctl --user -u razerctrl-app"
            # Opened twice in a row: the first one is still starting it.
            if ! systemctl --user is-active --quiet "$APP_UNIT"; then
                systemctl --user reset-failed "$APP_UNIT" >/dev/null 2>&1 || true
                local env=(-E RAZERCTRL_RELOAD=0)
                if [ -n "${RAZERCTRL_HOST:-}" ]; then env+=(-E "RAZERCTRL_HOST=$RAZERCTRL_HOST"); fi
                if [ -n "${RAZERCTRL_PORT:-}" ]; then env+=(-E "RAZERCTRL_PORT=$RAZERCTRL_PORT"); fi
                systemd-run --user --quiet --collect --unit="$APP_UNIT" \
                    --description="Ctrl app (started by its launcher)" \
                    --working-directory="$ROOT" "${env[@]}" \
                    "$ROOT/.venv/bin/python" "$ROOT/backend/run.py" ||
                    fail "The Ctrl app didn't start. Run npm start in $ROOT to see why."
            fi
        else
            log_hint="$LOG"
            mkdir -p "$(dirname "$LOG")"
            (cd "$ROOT" && RAZERCTRL_RELOAD=0 setsid -f "$ROOT/.venv/bin/python" \
                "$ROOT/backend/run.py" >"$LOG" 2>&1 </dev/null)
        fi
    fi
    for _ in $(seq 40); do
        if running; then return; fi
        sleep 0.5
    done
    fail "The Ctrl app didn't answer on port $PORT within 20 seconds. Its log: $log_hint"
}

installed() {
    case "$1" in
        flatpak:*) command -v flatpak >/dev/null 2>&1 && flatpak info "${1#flatpak:}" >/dev/null 2>&1 ;;
        *) command -v "$1" >/dev/null 2>&1 ;;
    esac
}

# The line of BROWSERS for the browser to open the window with, or nothing.
pick_browser() {
    local default entry desktop command _
    default="$(xdg-mime query default x-scheme-handler/https 2>/dev/null || true)"
    for entry in "${BROWSERS[@]}"; do
        read -r desktop command _ <<<"$entry"
        if [ "$desktop" = "$default" ] && installed "$command"; then
            echo "$entry"
            return
        fi
    done
    for entry in "${BROWSERS[@]}"; do
        read -r _ command _ <<<"$entry"
        if installed "$command"; then
            echo "$entry"
            return
        fi
    done
}

# The class the picked browser gives the app's window, or nothing if it isn't known.
window_class() {
    local entry _ command prefix
    [ -z "${RAZERCTRL_BROWSER:-}" ] || return 0
    case "$CHECK_HOST" in *:*) return 0 ;; esac
    entry="$(pick_browser)"
    [ -n "$entry" ] || return 0
    read -r _ command prefix <<<"$entry"
    case "$command" in flatpak:*) prefix="${command#flatpak:}.flextop.$prefix" ;; esac
    # Chrome names an app window after the address's host and path (/), with / turned into _.
    echo "$prefix-${CHECK_HOST/127.0.0.1/localhost}__-$PROFILE"
}

# Runs a command apart from this script, so closing the terminal it was opened from doesn't close it.
detach() {
    if command -v setsid >/dev/null 2>&1; then
        setsid -f "$@" >/dev/null 2>&1 </dev/null
    else
        nohup "$@" >/dev/null 2>&1 </dev/null &
    fi
}

open_window() {
    NOTIFY=1
    if ! running; then
        if port_taken; then
            fail "Something else is using port $PORT, so the Ctrl app can't run there. Close it, or set RAZERCTRL_PORT to another port."
        fi
        start_razerctrl
    fi

    local browser entry _ command
    if [ -n "${RAZERCTRL_BROWSER:-}" ]; then
        read -ra browser <<<"$RAZERCTRL_BROWSER"
    else
        browser=()
        entry="$(pick_browser)"
        if [ -n "$entry" ]; then
            read -r _ command _ <<<"$entry"
            case "$command" in
                flatpak:*) browser=(flatpak run "${command#flatpak:}") ;;
                *) browser=("$command") ;;
            esac
            browser+=(--profile-directory="$PROFILE")
        fi
    fi
    # A terminal in an Electron app (VS Code, say) sets this to that app's desktop file. A browser
    # started from there would take it as its own and give the window the wrong class.
    unset CHROME_DESKTOP
    if [ "${#browser[@]}" -gt 0 ]; then
        echo "==> Opening $URL in its own window"
        detach "${browser[@]}" --app="$URL"
    else
        echo "==> Opening $URL in a browser tab (Chrome, Chromium, Brave, Edge or Vivaldi would open it in its own window)"
        detach xdg-open "$URL"
    fi
}

# One argument of a desktop file's Exec line: quoted, with \ " ` $ escaped for the quotes, then
# every \ doubled for the file's own escaping, and % doubled so it isn't a field code.
exec_arg() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//\`/\\\`}"
    s="${s//\$/\\\$}"
    s="\"$s\""
    s="${s//\\/\\\\}"
    printf '%s' "${s//%/%%}"
}

install_launcher() {
    case "$ROOT" in
        *$'\n'*) fail "The app menu can't open the Ctrl app from a folder with a line break in its name: $ROOT" ;;
    esac
    [ -f "$ICON_SOURCE" ] || fail "The Ctrl app's icon is missing: $ICON_SOURCE"

    local cmd="" name
    for name in RAZERCTRL_HOST RAZERCTRL_PORT RAZERCTRL_BROWSER; do
        if [ -n "${!name:-}" ]; then cmd+="$(exec_arg "$name=${!name}") "; fi
    done
    if [ -n "$cmd" ]; then cmd="env $cmd"; fi
    cmd+="bash $(exec_arg "$ROOT/scripts/launcher.sh") open"
    local class
    class="$(window_class)"

    echo "==> Adding the Ctrl app to the app menu"
    mkdir -p "$(dirname "$DESKTOP_FILE")" "$(dirname "$ICON_FILE")"
    cp "$ICON_SOURCE" "$ICON_FILE"
    {
        echo "[Desktop Entry]"
        echo "Type=Application"
        echo "Name=Ctrl"
        echo "GenericName=Device Settings"
        echo "Comment=Lighting, DPI, key remapping and macros for your mouse, keyboard and keypad"
        echo "Exec=$cmd"
        echo "Icon=razerctrl"
        echo "Terminal=false"
        echo "Categories=Settings;HardwareSettings;"
        echo "Keywords=razer;openrazer;mouse;keyboard;keypad;lighting;rgb;chroma;dpi;remap;macro;"
        if [ -n "$class" ]; then
            echo "StartupNotify=true"
            echo "StartupWMClass=$class"
        else
            # Without the window's class the desktop can't tell when it has opened.
            echo "StartupNotify=false"
        fi
    } >"$DESKTOP_FILE"
    refresh_menu
    echo "--------------------------------------------------"
    echo "The Ctrl app is in your app menu. It opens in a window of its own."
    echo "Take it off the menu: npm run launcher:remove"
    echo "--------------------------------------------------"
}

remove_launcher() {
    echo "==> Taking the Ctrl app off the app menu"
    rm -f "$DESKTOP_FILE" "$ICON_FILE"
    refresh_menu
    echo "The Ctrl app is no longer in the app menu. Open it with npm run open, or at $URL"
}

# Desktops notice the new menu entry by themselves; an icon cache needs updating.
refresh_menu() {
    # Only refresh an icon cache that's already there: a new one would hide icons added later.
    if [ -f "$ICON_THEME/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -f -t "$ICON_THEME" 2>/dev/null || true
    fi
}

case "${1:-open}" in
    open) open_window ;;
    install) install_launcher ;;
    remove) remove_launcher ;;
    *) fail "Usage: scripts/launcher.sh [open|install|remove]" ;;
esac
