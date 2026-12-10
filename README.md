# 🟢 NeonDesk Control (NeonSuite)

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![React 19](https://img.shields.io/badge/react-19-61dafb.svg)](https://reactjs.org/)
[![Vite](https://img.shields.io/badge/vite-6.2-646cff.svg)](https://vitejs.dev/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![OpenRazer](https://img.shields.io/badge/driver-OpenRazer-green.svg)](https://openrazer.github.io/)

A high-fidelity, open-source Linux desktop suite for professional configuration of Razer peripherals and hardware ecosystems. NeonDesk combines a premium, neon-accented React interface with a high-performance FastAPI backend to provide total control over your desk setup.

---

## ✨ Features

- 🖱️ **Device Ecosystem**: Automatic detection and management of Razer mice, keyboards, and headsets via OpenRazer.
- 🌈 **Chroma Studio**: Advanced multi-layer lighting editor with real-time hardware synchronization.
- ⚡ **Performance Tuning**: Granular DPI adjustment (with custom stages) and high-frequency polling rate control.
- ⌨️ **Key Remapping**: Bind any key, button or wheel to keys, combos, media and mouse actions; applied by the built-in evdev/uinput remapper, also for non-Razer devices such as the Redragon K587 PRO.
- ⏺️ **Macro Engine**: Real-time keystroke recording with a visual timeline editor.
- 📁 **Profile Management**: Cloud-ready JSON profile system for game-specific configurations.
- 🌐 **Remote Node Sync**: Synchronize lighting across multiple machines on your local network.

---

## 🏗️ Architecture

NeonDesk is built with a modern, decoupled architecture:

- **Frontend**: React 19 + Vite + Tailwind CSS (Industrial Dark Aesthetic)
- **Backend**: Python 3.8+ FastAPI (Asynchronous Hardware Interface)
- **Hardware Layer**: OpenRazer D-Bus API
- **Input Layer**: python-evdev + uinput (built-in remapper, `backend/src/remapper.py`)

---

## 🚀 Getting Started

### Prerequisites

Before installing, ensure you have the following drivers installed on your system:

1. **OpenRazer**: [Installation Guide](https://openrazer.github.io/#download)
2. **python-evdev**: your distro's `python-evdev` / `python3-evdev` package (key remapping)

### Quick Installation (Recommended)

Run the universal installer to set up dependencies, groups, and system services automatically:

```bash
git clone https://github.com/your-username/neondesk-control.git
cd neondesk-control
chmod +x install.sh
./install.sh
```

> **Note**: A system reboot is required after the first installation to apply user group changes (`plugdev` and `input`).

---

## 🛠️ Manual Installation

If you prefer to set up the environment manually, follow the steps for your distribution:

### 1. Install System Dependencies

#### **Arch Linux / CachyOS**
```bash
sudo pacman -S openrazer-meta python-evdev python-pip nodejs npm
sudo gpasswd -a $USER plugdev
sudo gpasswd -a $USER input
```

#### **Fedora**
```bash
sudo dnf install openrazer-meta python3-evdev python3-pip nodejs npm
sudo gpasswd -a $USER plugdev
sudo gpasswd -a $USER input
```

#### **Debian / Ubuntu**
```bash
sudo apt update
sudo apt install openrazer-meta python3-evdev python3-pip nodejs npm
sudo gpasswd -a $USER plugdev
sudo gpasswd -a $USER input
```

### 2. Set Up & Run

```bash
npm run setup   # creates .venv (with access to system openrazer) + installs npm deps
npm start       # builds the UI and runs the whole app at http://localhost:8000
```

- `npm start` runs one process: the backend serves the API and the built UI from the same address.
  `npm run serve` skips the build. The installer's systemd service (`razerctrl-backend`) does the same.
- `npm run dev` is for working on the code: backend on 127.0.0.1:8000 (reloads on changes) and the
  UI with hot reload on http://localhost:5173.
- The header shows **OpenRazer · N devices** when it is talking to real hardware.
- `npm run dev:mock` runs against fake devices (no hardware changes).
- If `python-openrazer` is missing, the backend logs a warning and falls back to mock devices.
- The app listens on localhost only. Set `RAZERCTRL_HOST=0.0.0.0` to expose it on your network, and
  `RAZERCTRL_PORT` to use another port.

### Key remapping

In a device's **Customize** tab, pick a control and choose a key, combo or action, then switch on
**Apply to device**. The backend grabs only that device's input and sends your bindings instead;
everything you didn't bind works as usual.

- Works for connected Razer devices, the Redragon K587 PRO (Bluetooth or USB) and Xbox-style
  controllers (Xbox pads and the many pads that use the same driver, such as GameSir).
- Saved in `~/.config/razerctrl/remaps.json` and restored when the backend starts.
- **Left Ctrl + Left Alt + Backspace** on a remapped keyboard switches all remapping off; stopping the
  backend releases every device too.
- Controls a device handles itself (DPI buttons, the K587's G-keys and Fn) are shown dashed and can't
  be remapped. Macros, DPI/profile and app-launch actions aren't sent yet.
- **Controller page**: bind pad buttons, triggers and the d-pad to keys, mouse buttons or other pad
  buttons (e.g. swap A and B), and turn a stick into a mouse pointer, scroll wheel, WASD or arrow
  keys. **View + Menu + Home** together switches all remapping off. While a controller is remapped,
  rumble is off, and games may list a second controller (the real one stays silent). Steam Input
  reads controllers itself and adds its own virtual pad; if a game reacts twice, turn Steam Input
  off for that game.
- Needs read access to `/dev/input/event*` and write access to `/dev/uinput` (the `input` group). If
  `/dev/uinput` is root-only on your distro, add a udev rule:
  `KERNEL=="uinput", GROUP="input", MODE="0660"`.

---

## 📡 Remote Node Sync

NeonDesk supports multi-device synchronization. You can run a lightweight receiver on other machines to act as remote lighting nodes.

1. **On the Remote Node**:
   ```bash
   pip install flask openrazer-python
   # Run the receiver
   razerctrl-remote
   ```
2. **In NeonDesk**:
   Navigate to **Studio**, enter the remote node's IP in the Inspector, and toggle **External Sync**.

---

## ❓ Troubleshooting

- **Device not detected**: Ensure `openrazer-daemon` is running and your user is in the `plugdev` group.
- **Permissions Error**: Run `sudo gpasswd -a $USER plugdev` and reboot.
- **UI says "Backend offline"**: start it with `npm run dev` (or `systemctl --user status razerctrl-backend` if installed as a service).
- **UI says "Mock devices"**: the backend can't import `openrazer`. Install `python-openrazer` and re-run `npm run setup`.

---

## 🤝 Contributing

Contributions are what make the open-source community such an amazing place to learn, inspire, and create. Any contributions you make are **greatly appreciated**.

1. Fork the Project
2. Create your Feature Branch (`git checkout -b feature/AmazingFeature`)
3. Commit your Changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the Branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

---

## 📄 License

Distributed under the MIT License. See `LICENSE` for more information.

---

<p align="center">Built with ❤️ for the Linux Gaming Community</p>
