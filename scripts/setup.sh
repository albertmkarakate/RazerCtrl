#!/usr/bin/env bash
# Set up RazerCtrl for local development: Python venv for the backend + frontend npm deps.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# --system-site-packages lets the venv import the distro's python-openrazer,
# dbus-python and evdev, which are not reliably installable from pip.
echo "==> Creating Python venv in .venv"
python3 -m venv --system-site-packages .venv

echo "==> Installing backend requirements"
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r backend/requirements.txt

if .venv/bin/python -c "import openrazer.client" 2>/dev/null; then
  echo "==> OpenRazer client found: real hardware control enabled"
else
  echo "!!  python-openrazer not found: backend will run with MOCK devices."
  echo "    Install openrazer for your distro (see https://openrazer.github.io/#download)."
fi

echo "==> Installing npm dependencies"
npm install --silent
npm install --silent --prefix frontend

echo "==> Done. Start the app with: npm run dev"
