#!/bin/bash

# RazerCtrl Installer for Linux

echo "Starting RazerCtrl installation..."

# 1. Check for system dependencies
echo "Checking system dependencies..."
if command -v apt-get &> /dev/null; then
    sudo apt-get update
    sudo apt-get install -y openrazer-meta python3-evdev python3-pip nodejs npm
elif command -v pacman &> /dev/null; then
    sudo pacman -Syu --noconfirm openrazer-meta python-evdev python-pip nodejs npm
else
    echo "Unsupported package manager. Please install openrazer-meta, python-evdev, python3-pip, nodejs, and npm manually."
fi

# 2. Add user to groups
echo "Adding user to plugdev and input groups..."
sudo gpasswd -a $USER plugdev
sudo gpasswd -a $USER input

# 3-4. Python venv + npm dependencies, then build the frontend
echo "Installing RazerCtrl dependencies..."
bash scripts/setup.sh
echo "Building frontend..."
npm run build

# 5. Create systemd user service
echo "Setting up systemd user service..."
mkdir -p ~/.config/systemd/user/
cat <<EOF > ~/.config/systemd/user/razerctrl-backend.service
[Unit]
Description=RazerCtrl Backend API
After=network.target

[Service]
Type=simple
WorkingDirectory=$(pwd)
ExecStart=$(pwd)/.venv/bin/python $(pwd)/backend/run.py
Environment=RAZERCTRL_RELOAD=0
Restart=always

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable razerctrl-backend.service

echo "--------------------------------------------------"
echo "RazerCtrl installation complete!"
echo "Please REBOOT your system for group changes to take effect."
echo "After reboot, start the backend with:"
echo "systemctl --user start razerctrl-backend"
echo "then open http://localhost:8000"
echo "--------------------------------------------------"
