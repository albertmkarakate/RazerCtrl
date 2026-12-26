# 🟢 Ctrl

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![React 19](https://img.shields.io/badge/react-19-61dafb.svg)](https://reactjs.org/)
[![Vite](https://img.shields.io/badge/vite-6.2-646cff.svg)](https://vitejs.dev/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![OpenRazer](https://img.shields.io/badge/driver-OpenRazer-green.svg)](https://openrazer.github.io/)

**Ctrl** is a high-fidelity, open-source Linux desktop suite for professional configuration of your gaming gear: Razer peripherals through OpenRazer, plus a Redragon keyboard, a GameSir controller and an Alienware desktop's case lights. It combines a premium, neon-accented React interface with a high-performance FastAPI backend to provide total control over your desk setup.

---

## ✨ Features

- 🖱️ **Device Ecosystem**: Automatic detection and management of Razer mice, keyboards, and headsets via OpenRazer.
- 🌈 **Chroma Studio**: Pick an effect, colour, speed and direction for one device, one zone or all of them, with a live preview, brightness, presets and Live Sync. Studio and each device's Lighting tab open on what the device shows now. **Per-key** gives each LED its own colour (the Tartarus V2's keys, the Basilisk V3 Pro's wheel, logo and underglow, or any device with an LED matrix): paint them on a grid or on the device's photo. The Ctrl app remembers them in `~/.config/razerctrl/frames.json` and draws them again when the device is plugged back in or the OpenRazer daemon restarts.
- 🟥 **Redragon K587 PRO lighting** (on its USB cable): the Ctrl app drives its lights itself: Static, Breathing, Spectrum, Wave, Off and Per-key colours, with brightness, from the Lighting tab or Chroma Studio. **Built-in** hands them back to the keyboard's own effect (the one its Fn keys pick), which it also returns to whenever the Ctrl app isn't running. Its lights can go off while the screen saver or lock screen is on. M1, G2 and G3 keep the colours the keyboard gives them (macros and colours set in Redragon's Windows software stay on the keyboard). Stored in `~/.config/razerctrl/keyboard_lighting.json`.
- 🖥️ **Alienware case lighting** (Aurora R10): the **PC** page sets the alien head, the front ring and the lettering on the side, together or each on its own: Static, Breathing, Spectrum and Off, with brightness, from there or Chroma Studio. **Built-in** plays the look stored in the PC (the one set in Alienware Command Center), which is also what it shows at power-on, since the Ctrl app never writes to the PC's lighting memory: it sends its look again when the app starts and after the PC wakes from sleep. The lights can go off while the screen saver or lock screen is on. Stored in `~/.config/razerctrl/alienware_lighting.json`. Other Alienware models are listed but left alone until their lights are mapped.
- 🎮 **GameSir T4 Kaleid lighting** (USB, in XInput mode): the **Controller** page sets the strips down both sides and the logo, together or each on its own: Static, Breathing, Spectrum, Wave and Off, with brightness and speed shared by all of them, from there or Chroma Studio. It works the way GameSir's own app does: the controller keeps the look itself, so it shows on any PC or console. Saving a change disconnects the controller for about two seconds, so the Ctrl app saves it a moment after your last change (and only the bytes that changed), never on its own. **Built-in** puts back the lights the controller had before the Ctrl app first changed them. Stored in `~/.config/razerctrl/gamesir_lighting.json`.
- ⚡ **Performance Tuning**: Granular DPI adjustment, with up to five DPI stages you can add, remove and set, and high-frequency polling rate control. A wireless mouse's sleep timer (1 to 15 minutes) and the battery level at which it blinks to warn it's low (5% to 25%).
  - **Battery saver** (wireless mice): when the battery drops to a level you pick and it isn't charging, the Ctrl app lowers the polling rate, dims or turns off the lights, shortens the sleep timer or applies a profile, and puts them back (or applies another profile) once it's charging or back above a second level, at least 10 points higher. It checks every minute, with the app's window closed too. Stored in `~/.config/razerctrl/battery_rules.json`.
  - **Game mode** (keyboards and keypads): stops the Windows key, Alt+Tab and Alt+F4 (any of them) while you play, through the remapper, whether the keyboard's remapping is on or not. Left Ctrl + Left Alt + Backspace turns it off.
  - **GameSir T4 Kaleid**: its report rate (250, 500 or 1000 Hz), rumble strength for each side, and when its lights go to sleep, saved on the controller like its lighting.
- 🖥️ **PC performance** (the **PC** page's Performance tab, with the detailed system monitor on top):
  - **Power mode**: Power saver, Balanced or Performance through power-profiles-daemon, the same modes as your desktop's power applet (no password). It shows what is holding a mode (the Ctrl app, `game-performance`…) and the CPU's driver, governor, energy preference and boost.
  - **Thermal mode** (an Alienware's firmware modes, such as Quiet, Balanced and Balanced performance, or any computer whose firmware has them and power-profiles-daemon leaves alone): set through the kernel's platform profile. The mode you pick is kept: if the firmware goes back to Custom, as the Aurora R10 can after a restart, the app puts it back when it starts. A udev rule lets the `input` group change it (the installer adds it, and the System page gives it). On models whose driver doesn't list them, such as the Aurora R10, ask for them with `echo 'options alienware_wmi force_platform_profile=1 force_hwmon=1' | sudo tee /etc/modprobe.d/alienware-wmi.conf`, then restart or reload `alienware_wmi`; this also gives the dashboard the case fans' speeds. Delete the file again if no modes appear.
  - **Graphics card** (AMD, through [LACT](https://github.com/ilya-zlobintsev/LACT)): clocks, power, temperatures and fan; the power limit, performance level (Auto, Low, High), the driver's power profile, the fan (automatic, a fixed speed or a 5-point curve) and, with overclocking on in the driver, the highest core and memory clocks and a lower core voltage, in GPU profiles. LACT puts every change back after a few seconds unless you keep it, so a setting that hangs the screen undoes itself. Needs LACT's service: `sudo systemctl enable --now lactd` (your user must be in its admin group, `wheel` by default). See [Overclocking](#overclocking-amd) to turn the clock and voltage settings on.
  - **App rules**: while a program, a Steam game or any game started with GameMode or `game-performance` runs, switch to Performance or Power saver, set the thermal mode, apply a profile, turn on keyboards' Game mode and pick a GPU profile, and put it all back when it closes. The first rule that matches runs; they're checked every 3 seconds, with the app's window closed too. Power modes and GPU profiles are *held*, so they end by themselves if the Ctrl app stops. Stored in `~/.config/razerctrl/app_rules.json`.
- ⌨️ **Key Remapping**: Bind any key, button or wheel to keys, combos, typed text, media and mouse actions, or to DPI, lighting and profile actions; applied by the built-in evdev/uinput remapper, also for non-Razer devices such as the Redragon K587 PRO.
- ⏺️ **Macros**: Record key presses and pauses, edit them, and bind a macro to a key on a remapped device.
- 🌡️ **System Monitor**: The dashboard shows live CPU and GPU temperature and load, memory, fans, the power profile and every drive with its free space and temperature, read from the kernel's sensors. Pick Basic, Standard or Detailed (adding every core, clocks, swap, network and drive speeds), or your own set, and which drives and cards show, on the System page's Dashboard tab.
- 🔊 **Audio**: Volume and mute for every output, microphone and app, the default devices, and which output each app plays through, via PipeWire or PulseAudio (`pactl`).
- 🎧 **Sound effects** (PipeWire): on the Audio page's Effects tab. **Surround 7.1** for headphones from any HeSuVi impulse file (7 or 14 channels; the ones from Decky's Virtual Surround Sound plugin are found by themselves): send a game to "Ctrl Surround 7.1" and set its audio to 7.1. A 10-band **equalizer** with presets and your own, which changes live, and headphone correction from an AutoEQ (Equalizer APO / ParametricEQ) file; it lowers the volume first by the curve's highest point, so boosts don't clip. **Crossfeed** for headphones. They run in PipeWire as the user service `razerctrl-sound.service`, so they keep working with the app closed, and turn off cleanly, putting your output back. The **Quality** tab shows the formats and sample rates each output's hardware takes, and lets PipeWire play music at its own rate where the DAC allows. Settings are in `~/.config/razerctrl/sound/`.
- 📁 **Profiles**: Save your devices' lighting (the K587 PRO's, an Alienware's case lights and a GameSir T4 Kaleid's too), brightness, DPI and DPI stages, polling rate, a wireless mouse's sleep timer and low-battery warning, button bindings and the sound effects, and switch between setups in one click from the top bar's profile menu, which also starts a new one, or on the Profiles page. Stored in `~/.config/razerctrl/profiles/`.

---

## 🏗️ Architecture

The Ctrl app is built with a modern, decoupled architecture:

- **Frontend**: React 19 + Vite + Tailwind CSS (Industrial Dark Aesthetic)
- **Backend**: Python 3.8+ FastAPI (Asynchronous Hardware Interface)
- **Ctrl Engine** (`backend/src/engine/`): finds every device, reads it and sets it through that device's driver, so the rest of the app never needs to know which driver that is. Its drivers are in `engine/drivers/`: OpenRazer's D-Bus API for Razer devices, and raw HID of its own for the Redragon K587 PRO, Alienware case lights and the GameSir T4 Kaleid. The System page's **Engine** tab shows each one, its devices and whether it's working.
- **Input Layer**: python-evdev + uinput (built-in remapper, `backend/src/remapper.py`), started and stopped by the engine

---

## 🚀 Getting Started

### Prerequisites

Before installing, ensure you have the following drivers installed on your system:

1. **OpenRazer**: [Installation Guide](https://openrazer.github.io/#download)
2. **python-evdev**: your distro's `python-evdev` / `python3-evdev` package (key remapping)

### Quick Installation (Recommended)

Run the universal installer to set up dependencies, groups, and system services automatically:

```bash
git clone https://github.com/albertmkarakate/RazerCtrl.git
cd RazerCtrl
chmod +x install.sh
./install.sh
```

The installer:

- installs OpenRazer, python-evdev, Node.js and npm (Arch/CachyOS, Debian/Ubuntu; on Fedora it points you to OpenRazer's repository), plus your kernel's headers on Arch so the Razer drivers can build;
- adds you to OpenRazer's group (`openrazer`, or `plugdev` on older releases) and to `input`;
- lets the `input` group use `/dev/uinput`, which remapping needs, and loads it at boot;
- sets up a `razerctrl-backend` user service that runs the app at http://localhost:8000 when you log in;
- adds the Ctrl app to your app menu: it opens in a window of its own.

> **Note**: Log out and back in (or reboot) after the first installation so the group changes apply. Then open the **System** page: it checks the drivers, groups and permissions and tells you how to fix anything that's missing.

---

## 🛠️ Manual Installation

If you prefer to set up the environment manually, follow the steps for your distribution:

### 1. Install System Dependencies

#### **Arch Linux / CachyOS**
```bash
sudo pacman -S --needed openrazer-daemon openrazer-driver-dkms python-openrazer python-evdev python-pip nodejs npm
sudo pacman -S --needed "$(cat /usr/lib/modules/$(uname -r)/pkgbase)-headers"   # for the drivers
```

#### **Fedora**
Add [OpenRazer's Fedora repository](https://openrazer.github.io/#fedora), then:
```bash
sudo dnf install openrazer-meta python3-evdev python3-pip nodejs npm
```

#### **Debian / Ubuntu**
```bash
sudo add-apt-repository ppa:openrazer/stable   # Ubuntu only: current OpenRazer packages
sudo apt update
sudo apt install openrazer-meta python3-evdev python3-venv python3-pip nodejs npm
```

Building the app needs Node.js 18 or newer.

#### **Groups and device access (all distributions)**
```bash
# OpenRazer 3.9+ uses the "openrazer" group; older releases use "plugdev"
sudo gpasswd -a $USER openrazer
sudo gpasswd -a $USER input
# Remapping sends input through /dev/uinput
echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' | sudo tee /etc/udev/rules.d/99-razerctrl-uinput.rules
echo uinput | sudo tee /etc/modules-load.d/razerctrl-uinput.conf
# Redragon K587 PRO lighting (on its cable): lets the input group reach its raw HID nodes
echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="258a", ATTRS{idProduct}=="010c", GROUP="input", MODE="0660"' | sudo tee /etc/udev/rules.d/99-razerctrl-keyboards.rules
# Alienware case lighting: the same for its lighting controller (the installer adds it on an Alienware)
echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="187c", ATTRS{idProduct}=="0550", GROUP="input", MODE="0660"' | sudo tee /etc/udev/rules.d/99-razerctrl-alienware.rules
# Alienware thermal mode: lets the input group change it (the installer adds it where the driver offers one)
echo 'ACTION=="add", SUBSYSTEM=="platform-profile", ATTR{name}=="alienware-wmi", RUN+="/bin/chgrp input %S%p/profile", RUN+="/bin/chmod g+w %S%p/profile"' | sudo tee /etc/udev/rules.d/99-razerctrl-thermal.rules
# GameSir T4 Kaleid lighting: the same for the mode it's in while its lighting is saved (the installer adds it when one is plugged in)
echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3537", ATTRS{idProduct}=="9129", GROUP="input", MODE="0660"' | sudo tee /etc/udev/rules.d/99-razerctrl-gamesir.rules
# Remapped controllers in games: lets the input group reach yours over USB. System → Setup shows this
# command with your own controller's IDs (this one is the GameSir T4 Kaleid's)
echo 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="3537", ATTR{idProduct}=="1004", GROUP="input", MODE="0664"' | sudo tee /etc/udev/rules.d/99-razerctrl-controllers.rules
systemctl --user enable openrazer-daemon
```
Then log out and back in.

### 2. Set Up & Run

```bash
npm run setup   # creates .venv (with access to system openrazer) + installs npm deps
npm start       # builds the UI and runs the whole app at http://localhost:8000
npm run service # or: run it as a service that starts when you log in (no sudo)
npm run launcher # add the Ctrl app to the app menu: it opens in a window of its own
```

- `npm start` runs one process: the backend serves the API and the built UI from the same address.
  `npm run serve` skips the build. Both run only while their terminal is open.
- `npm run service` builds the UI and installs the `razerctrl-backend` systemd user service, which
  runs the app at http://localhost:8000 when you log in, without a terminal. It starts it straight
  away, and running it again after an update restarts it with the new code. `npm run service:remove`
  stops and removes it. The installer sets up the same service. The **System** page says whether
  the Ctrl app runs as the service.
- `npm run launcher` adds the Ctrl app to the app menu (no sudo), with its icon; `npm run open` opens
  the same window from a terminal. The window is an app window of Chrome, Chromium, Brave, Edge or
  Vivaldi (native or Flatpak): your default browser if it's one of them, else the first one
  installed. Without any of them the Ctrl app opens in a browser tab. If the Ctrl app isn't running, the
  launcher starts it: the service if it's installed, otherwise a `razerctrl-app` user unit that
  runs until you log out. It keeps `RAZERCTRL_HOST`, `RAZERCTRL_PORT` and `RAZERCTRL_BROWSER` if
  they're set when you add it; run `npm run launcher` again after changing them, moving the folder
  or switching browsers. `npm run launcher:remove` takes it off the menu.
- `npm run dev` is for working on the code: backend on 127.0.0.1:8000 (reloads on changes) and the
  UI with hot reload on http://localhost:5173. It needs port 8000, so stop the service first:
  `systemctl --user stop razerctrl-backend` (`npm run service` starts it again).
- The header shows **OpenRazer · N devices** when it is talking to real hardware.
- `npm run dev:mock` runs against fake devices (no hardware changes). Their bindings can be applied
  on the Customize tab: a mock remapper keeps them until the backend stops, and no keyboard, mouse
  or controller is touched. Detect can't hear a press there, so it reports nothing pressed.
- If `python-openrazer` is missing, the backend logs a warning and falls back to mock devices.
- The app listens on localhost only. Set `RAZERCTRL_HOST=0.0.0.0` to expose it on your network, and
  `RAZERCTRL_PORT` to use another port.
- It refuses requests that pages on other websites send it (fetches, forms, image links and
  WebSockets), including sites that point their own domain at your machine. Opening the app from a
  link still works, and scripts on this machine (curl) are unaffected.

### Key remapping

In a device's **Customize** tab, pick a control and choose a key, combo or action, then switch on
**Apply to device**. The backend grabs only that device's input and sends your bindings instead;
everything you didn't bind works as usual.

- Works for connected Razer devices, the Redragon K587 PRO (Bluetooth, its 2.4 GHz receiver or USB) and Xbox-style
  controllers (Xbox pads and the many pads that use the same driver, such as GameSir).
- Saved in `~/.config/razerctrl/remaps.json` and restored when the backend starts. Razer devices are
  saved by model, so bindings made with a mouse on its cable still apply on its wireless dongle, and
  the other way round.
- The **Remapping** switch in the top bar turns all of it off or on, macros and Game mode included. Off,
  the app holds no device, so games and Steam Input have them as if it weren't there; your bindings are
  kept for when you switch it on again. It's remembered after a restart.
- **Left Ctrl + Left Alt + Backspace** on a remapped keyboard turns that switch off; stopping the
  backend releases every device too.
- Controls a device handles itself (DPI buttons, the K587's G-keys and Fn) are shown dashed and can't
  be remapped.
- Actions that change a device rather than send input:
  - **DPI Up / Down / Cycle** and **Sensitivity Stage 1–5** step through the mouse's DPI stages, and
    **Smart Reel Toggle** switches its free-spinning wheel. On a keyboard or keypad they change your
    Razer mouse.
  - **Brightness Up / Down (Device)**, **Toggle Lighting On/Off** and **Lighting Profile Cycle**
    (static, breathing, spectrum, wave…) change the lights of the device the control is on.
  - **Profile 1–5** applies that profile, in the order of the Profiles page, and **Profile Cycle**
    the next one.
- **Virtual Desktop Left / Right** and **Task View** send your desktop's own shortcut (KDE Plasma and
  GNOME, their default shortcuts). **Type Text** types the text you write as a US keyboard would:
  letters, digits, symbols and spaces, up to 500 characters.
- Opening files and programs, the Game Mode toggle and Hyper-Shift are listed in the picker but can't
  be chosen yet (Game mode itself is on a keyboard's Performance tab).
- Every mouse and keyboard in the app knows what its standard controls send. A control it doesn't
  know yet (such as a mouse's third side button) can be found with **Detect what it sends**: press it once.
  A mouse or keyboard the app has no drawing for gets a standard layout: mouse buttons and wheel, or a
  tenkeyless keyboard.
- **Macros page**: record key presses and releases with the pauses between them, add pauses and mouse
  clicks, and choose whether a macro plays once, repeats while its key is held, or toggles on and off.
  Bind it from Customize → Macros. Macros are saved in `~/.config/razerctrl/macros.json` and play
  only from a key bound to them on a remapped device: the backend has no way to play one on request.
- **Controller page**: bind pad buttons, triggers and the d-pad to keys, mouse buttons or other pad
  buttons (e.g. swap A and B), and turn a stick into a mouse pointer, scroll wheel, WASD or arrow
  keys. **View + Menu + Home** together turns the Remapping switch off. While a controller is remapped,
  rumble still reaches it, and games may list a second controller (the real one stays silent). Many
  games use only the first controller, so the app can put its copy ahead of the real one: this works
  for Xbox-style controllers on a cable or dongle (the `xpad` driver), once the input group may reach
  them over USB (System → Setup has the command). Starting a remap then takes the controller away for a
  second or two. Steam Input
  reads controllers itself and adds its own virtual pad; if a game reacts twice, turn Steam Input
  off for that game.
- Needs read access to `/dev/input/event*` and write access to `/dev/uinput` (the `input` group). If
  `/dev/uinput` is root-only on your distro, add a udev rule:
  `KERNEL=="uinput", GROUP="input", MODE="0660"`.

---

### Overclocking (AMD)

The graphics card's clock and voltage settings (the **PC** page's Performance tab) need LACT's service and *overdrive*, which the amdgpu driver leaves off by default:

1. Add overdrive to the driver's features, leaving the others as they are:
   ```bash
   sh -c 'printf "options amdgpu ppfeaturemask=0x%x\n" $(( $(cat /sys/module/amdgpu/parameters/ppfeaturemask) | 0x4000 ))' | sudo tee /etc/modprobe.d/99-amdgpu-overdrive.conf
   ```
2. Rebuild the boot image, as the driver usually loads from it: `sudo mkinitcpio -P` on Arch, `sudo limine-mkinitcpio` on CachyOS with Limine, `sudo update-initramfs -u` on Debian and Ubuntu, `sudo dracut --force` on Fedora.
3. Restart the computer.

This changes no clocks by itself. To undo it, delete the file, rebuild the boot image and restart.

- **Clocks** are the highest the card may reach, within the range it gives. **Voltage** only goes down, by 150 mV at most: the driver doesn't check that number, so the app never raises it.
- LACT puts a change back after a few seconds unless you keep it, but most bad settings only fail under load. Try yours in a GPU profile of its own, with a game.
- LACT applies what you kept each time the computer starts. If that hangs it, start once with `systemd.mask=lactd.service` added to the kernel options in your boot menu, delete the `max_core_clock`, `max_memory_clock` and `voltage_offset` lines from `/etc/lact/config.yaml`, and restart.

## ❓ Troubleshooting

- **Start with the System page**: it checks the OpenRazer daemon, the Razer drivers, your groups, `/dev/uinput`, a plugged-in Redragon keyboard's, an Alienware's and a GameSir T4 Kaleid's lighting access and Steam Input, and gives a command to fix each problem.
- **Razer devices vanished after a kernel update**: the drivers weren't rebuilt for the new kernel. Install that kernel's headers and run `sudo dkms autoinstall`, then reboot.
- **The System page says a kernel update removed the running kernel's drivers**: updating the kernel package deletes the running kernel's modules from disk. The Razer drivers already loaded keep working until you restart, but one that isn't loaded yet can't load, so a Razer device plugged in since may not work. Restart to start the new kernel; the check says whether the drivers are built for it.
- **Device not detected**: Ensure `openrazer-daemon` is running (`systemctl --user enable --now openrazer-daemon`) and you are in OpenRazer's group (`openrazer`, or `plugdev` on older releases).
- **Remapping says it has no permission**: join the `input` group and give it `/dev/uinput` (see *Groups and device access* above), then log out and back in.
- **UI says "Backend offline"**: start it with `npm start` or `npm run service`. If it's installed as a service, `systemctl --user status razerctrl-backend` says whether it's running, and `journalctl --user -u razerctrl-backend` shows its log.
- **The Ctrl app opens in a browser tab, not a window of its own**: the launcher needs Chrome, Chromium, Brave, Edge or Vivaldi for that; Firefox can't open a page as an app window. To use a browser it doesn't know, set `RAZERCTRL_BROWSER` to its command (it's given `--app=<address>`) and run `npm run launcher` again, or set it for `npm run open`.
- **The Ctrl app doesn't open from the app menu**: it says why in a notification. If the Ctrl app had to be started, its log is in `journalctl --user -u razerctrl-app` (or `-u razerctrl-backend` for the service).
- **UI says "Mock devices"**: the backend can't import `openrazer`. Install `python-openrazer` and re-run `npm run setup`.

---

## 🤝 Contributing

Contributions are what make the open-source community such an amazing place to learn, inspire, and create. Any contributions you make are **greatly appreciated**.

1. Fork the Project
2. Create your Feature Branch (`git checkout -b feature/AmazingFeature`)
3. Commit your Changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the Branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

CI lints the backend and runs its tests, and type-checks, tests and builds the UI. To run the same checks yourself:

```bash
.venv/bin/pip install -r backend/requirements-dev.txt   # once
npm test       # backend and UI tests (npm run test:backend / test:frontend for one)
npm run lint   # UI type check
npm run build  # UI build
```

The backend tests use mock devices and a throwaway config folder, so your settings, sound and devices are left alone. The remapper tests create fake keyboards and controllers with `/dev/uinput` (they're skipped if you can't use it) and only send keys your desktop ignores.

The UI tests (`frontend/src/**/*.test.ts(x)`, with Vitest and Testing Library) never reach a backend: each stubs the requests it expects, and any other request fails it. One opens every page against the answers the backend gives in mock mode, recorded in `frontend/src/test/backend.json`. When the API changes, record them again with `.venv/bin/python scripts/record_ui_fixture.py`.

---

## 📄 License

Distributed under the MIT License. See `LICENSE` for more information.

---

<p align="center">Built with ❤️ for the Linux Gaming Community</p>
