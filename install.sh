#!/usr/bin/env bash
# The Ctrl app's installer for Linux: system packages, groups and device access, the app's
# dependencies, a systemd user service that starts it when you log in, and an app menu entry.
# Run it from the app's folder as your normal user; it asks for sudo when it needs it.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"
ME="$(id -un)"

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user, not as root: it sets up your own account." >&2
    exit 1
fi

OS_IDS=""
if [ -r /etc/os-release ]; then
    OS_IDS="$(. /etc/os-release && echo "${ID:-} ${ID_LIKE:-}")"
fi

# 1. System packages
echo "==> Installing system packages"
if command -v pacman &>/dev/null; then
    PKGS=(openrazer-daemon openrazer-driver-dkms python-openrazer python-evdev python-pip nodejs npm)
    # DKMS builds the Razer drivers against the running kernel, so it needs that kernel's
    # headers (linux-cachyos-headers for linux-cachyos, and so on).
    PKGBASE="/usr/lib/modules/$(uname -r)/pkgbase"
    if [ -r "$PKGBASE" ]; then
        PKGS+=("$(cat "$PKGBASE")-headers")
    fi
    sudo pacman -Syu --needed "${PKGS[@]}"
elif command -v apt-get &>/dev/null; then
    # Ubuntu's own OpenRazer packages lag behind; the project's PPA has current ones.
    if [[ " $OS_IDS " == *" ubuntu "* ]] && command -v add-apt-repository &>/dev/null; then
        sudo add-apt-repository -y ppa:openrazer/stable
    fi
    sudo apt-get update
    sudo apt-get install -y openrazer-meta python3-evdev python3-venv python3-pip nodejs npm
elif command -v dnf &>/dev/null; then
    sudo dnf install -y python3-evdev python3-pip nodejs npm
    if ! rpm -q openrazer-daemon &>/dev/null; then
        echo "!!  Add OpenRazer's Fedora repository and install openrazer-meta:"
        echo "    https://openrazer.github.io/#fedora"
    fi
else
    echo "!!  Unknown package manager. Install these yourself, then carry on:"
    echo "    OpenRazer (https://openrazer.github.io/#download), python-evdev, Node.js 18+ and npm."
fi

NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
if [ "$NODE_MAJOR" -lt 18 ]; then
    echo "!!  Building the app needs Node.js 18 or newer (found: $(node --version 2>/dev/null || echo none))." >&2
    echo "    Install a newer Node.js (https://nodejs.org/en/download) and run this script again." >&2
    exit 1
fi

# 2. Groups. OpenRazer 3.9+ uses an "openrazer" group, older releases "plugdev": read it from
# the driver's udev rule so it matches what is installed. "input" lets the remapper read
# keyboards, mice and controllers (it can read every keyboard, so add only trusted accounts).
RAZER_GROUP="$(sed -nE 's/.*GROUP:?="([^"]+)".*/\1/p' \
    /etc/udev/rules.d/99-razer.rules /usr/lib/udev/rules.d/99-razer.rules \
    /lib/udev/rules.d/99-razer.rules 2>/dev/null | head -n1 || true)"
if [ -z "$RAZER_GROUP" ]; then
    if getent group openrazer >/dev/null; then RAZER_GROUP=openrazer; else RAZER_GROUP=plugdev; fi
fi
echo "==> Adding $ME to the $RAZER_GROUP and input groups"
for group in "$RAZER_GROUP" input; do
    if ! getent group "$group" >/dev/null; then
        sudo groupadd --system "$group"
    fi
    sudo gpasswd -a "$ME" "$group" >/dev/null
done

# 3. Remapping sends keys through /dev/uinput. Many distributions leave it root-only, so let the
# input group use it, and load the module at every boot.
echo "==> Letting the input group create virtual input devices (/dev/uinput)"
echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' |
    sudo tee /etc/udev/rules.d/99-razerctrl-uinput.rules >/dev/null
echo uinput | sudo tee /etc/modules-load.d/razerctrl-uinput.conf >/dev/null
sudo modprobe uinput
sudo udevadm control --reload
sudo udevadm trigger --action=change --sysname-match=uinput

# An Alienware desktop's case lighting controller (USB 187c:0550) is raw HID, root-only by
# default: let the input group reach it, so the app can set the case lights.
if ls /sys/bus/hid/devices/*:187C:0550.* >/dev/null 2>&1; then
    echo "==> Letting the input group set this Alienware's case lighting (/dev/hidraw)"
    echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="187c", ATTRS{idProduct}=="0550", GROUP="input", MODE="0660"' |
        sudo tee /etc/udev/rules.d/99-razerctrl-alienware.rules >/dev/null
    sudo udevadm control --reload
    sudo udevadm trigger --action=change --subsystem-match=hidraw
fi

# An Alienware's thermal mode (Quiet, Balanced…), where its driver offers one, is root's too:
# let the input group change it, so the app can set it. On models the driver doesn't list (the
# Aurora R10), the README says how to ask for the modes.
if grep -qsx alienware-wmi /sys/class/platform-profile/*/name; then
    echo "==> Letting the input group change this Alienware's thermal mode"
    echo 'ACTION=="add", SUBSYSTEM=="platform-profile", ATTR{name}=="alienware-wmi", RUN+="/bin/chgrp input %S%p/profile", RUN+="/bin/chmod g+w %S%p/profile"' |
        sudo tee /etc/udev/rules.d/99-razerctrl-thermal.rules >/dev/null
    sudo udevadm control --reload
    sudo udevadm trigger --action=add --subsystem-match=platform-profile
fi

# A GameSir T4 Kaleid's lighting is saved through its app mode (USB 3537:9129), raw HID and
# root-only by default. It's only there for a moment while the lighting is saved, so no trigger.
if grep -qsx 3537 /sys/bus/usb/devices/*/idVendor; then
    echo "==> Letting the input group set the GameSir T4 Kaleid's lighting (/dev/hidraw)"
    echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3537", ATTRS{idProduct}=="9129", GROUP="input", MODE="0660"' |
        sudo tee /etc/udev/rules.d/99-razerctrl-gamesir.rules >/dev/null
    sudo udevadm control --reload
fi

# 4. OpenRazer runs as a user service. Enable it now; it starts at your next login, once the
# new groups apply.
if systemctl --user cat openrazer-daemon.service &>/dev/null; then
    echo "==> Enabling the OpenRazer daemon"
    systemctl --user enable openrazer-daemon.service
fi

# 5. Python venv + npm dependencies, then build the UI
echo "==> Installing the Ctrl app's dependencies"
bash scripts/setup.sh
echo "==> Building the app"
npm run build

# 6. systemd user service: runs the backend, which also serves the UI. It starts at your next
# login, once the new groups apply (`npm run service` starts it now).
bash scripts/service.sh enable

# 7. App menu entry that opens the app in a window of its own.
echo "==> Adding the Ctrl app to the app menu"
bash scripts/launcher.sh install >/dev/null

echo "--------------------------------------------------"
echo "The Ctrl app is installed."
echo "Log out and back in (or reboot) so the group changes apply."
echo "The Ctrl app then starts by itself: open it from your app menu, or at http://localhost:8000."
echo "Its System page checks that drivers, groups and permissions are set up."
echo "--------------------------------------------------"
