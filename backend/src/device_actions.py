"""Bindings that change a device instead of sending input: DPI stages, Smart Reel, the
device's lighting and the app's profiles.

The remapper hands them over when a bound control is pressed (RemapManager.run_action), and
they are done one at a time on a thread of their own, so a slow device never holds up input.
DPI and Smart Reel act on the mouse the control is on, or, for a control on a keyboard or
keypad, on the connected mouse that has them. Lighting acts on the control's own device.
"""

import re

BRIGHTNESS_STEP = 10
# The effects Lighting Profile Cycle steps through, those a device has, in this order.
CYCLE_EFFECTS = ("static", "breath", "spectrum", "wave", "reactive", "starlight", "ripple")
STAGE = re.compile(r"^Sensitivity Stage ([1-5])$")
PROFILE = re.compile(r"^Profile ([1-5])$")


class DeviceActions:
    """Called as actions(remap key, action name); returns what it did, or raises LookupError
    or ValueError saying why it couldn't.

    razer: the OpenRazer (or mock) service; lighting_for(id): the service that sets a device's
    lighting; device_state(id): a device's state as /api/device gives it; profiles: the
    ProfileManager; list_devices: the connected devices as /api/devices gives them.
    """

    def __init__(self, razer, lighting_for, device_state, profiles, list_devices):
        self.razer = razer
        self.lighting_for = lighting_for
        self.device_state = device_state
        self.profiles = profiles
        self.list_devices = list_devices
        self.lit = {}  # device id -> its brightness before Toggle Lighting switched it off

    def __call__(self, key, name):
        if name in ("DPI Up", "DPI Down", "DPI Cycle") or STAGE.match(name):
            return self._dpi(key, name)
        if name == "Profile Cycle" or PROFILE.match(name):
            return self._profile(name)
        if name == "Smart Reel Toggle":
            return self._smart_reel(key)
        if name in ("Brightness Up (Device)", "Brightness Down (Device)"):
            return self._brightness(key, BRIGHTNESS_STEP if "Up" in name else -BRIGHTNESS_STEP)
        if name == "Toggle Lighting On/Off":
            return self._toggle_lighting(key)
        if name == "Lighting Profile Cycle":
            return self._cycle_lighting(key)
        raise ValueError(f"Unknown action {name!r}")

    # ---- which device ------------------------------------------------------------------

    def _devices(self, key):
        """The connected devices: the one key names first."""
        devices = self.list_devices()
        return sorted(devices, key=lambda d: d.get("remap_id") != key)

    def _own(self, key):
        for device in self.list_devices():
            if device.get("remap_id") == key:
                return device
        raise LookupError("The device isn't connected")

    def _with(self, key, capability, missing):
        """The control's own device if it has capability, else the first connected one that
        does."""
        for device in self._devices(key):
            if device.get("capabilities", {}).get(capability):
                return device
        raise LookupError(missing)

    # ---- DPI and the wheel ---------------------------------------------------------------

    def _dpi(self, key, name):
        mouse = self._with(key, "has_dpi_stages", "No connected mouse has DPI stages")
        stages = (self.razer.get_device_state(mouse["id"]) or {}).get("dpi_stages")
        if not stages or not stages.get("stages"):
            raise LookupError(f"Couldn't read the DPI stages of the {mouse['name']}")
        count, active = len(stages["stages"]), stages["active"]
        match = STAGE.match(name)
        if match:
            stage = int(match.group(1))
            if stage > count:
                raise ValueError(f"The {mouse['name']} has {count} DPI stages")
        elif name == "DPI Up":
            stage = min(active + 1, count)
        elif name == "DPI Down":
            stage = max(active - 1, 1)
        else:
            stage = active % count + 1
        if stage != active:
            self.razer.set_performance(mouse["id"], None, None, None, dpi_stage=stage)
        x, y = stages["stages"][stage - 1]
        dpi = f"{x}" if x == y else f"{x} × {y}"
        return f"{mouse['name']}: DPI stage {stage} of {count} ({dpi} DPI)"

    def _smart_reel(self, key):
        mouse = self._with(key, "has_smart_reel", "No connected mouse has Smart Reel")
        on = not (self.razer.get_device_state(mouse["id"]) or {}).get("smart_reel")
        self.razer.set_smart_reel(mouse["id"], on)
        return f"{mouse['name']}: Smart Reel {'on' if on else 'off'}"

    # ---- lighting ------------------------------------------------------------------------

    def _lit_device(self, key):
        device = self._own(key)
        if not device.get("capabilities", {}).get("has_brightness"):
            raise LookupError(f"The {device['name']} has no lighting brightness")
        return device

    def _brightness_of(self, device):
        brightness = (self.device_state(device["id"]) or {}).get("brightness")
        if brightness is None:
            raise LookupError(f"Couldn't read the brightness of the {device['name']}")
        return brightness

    def _set_brightness(self, device, brightness):
        self.lighting_for(device["id"]).set_brightness(device["id"], brightness)
        return f"{device['name']}: brightness {brightness}%"

    def _brightness(self, key, step):
        device = self._lit_device(key)
        now = self._brightness_of(device)
        self.lit.pop(device["id"], None)
        return self._set_brightness(device, max(0, min(now + step, 100)))

    def _toggle_lighting(self, key):
        device = self._lit_device(key)
        now = self._brightness_of(device)
        if now > 0:
            self.lit[device["id"]] = now
            return self._set_brightness(device, 0)
        return self._set_brightness(device, self.lit.pop(device["id"], 100))

    def _cycle_lighting(self, key):
        device = self._own(key)
        caps = device.get("capabilities", {})
        zone_effects = caps.get("zone_effects") or {"matrix": caps.get("effects") or []}
        service = self.lighting_for(device["id"])
        lighting = service.get_lighting(device["id"]) or {}
        lead = "matrix" if "matrix" in zone_effects else next(iter(zone_effects), None)
        cycle = [e for e in CYCLE_EFFECTS if e in zone_effects.get(lead, ())]
        if not cycle:
            raise LookupError(f"The {device['name']} has no lighting effects to step through")
        now = lighting.get(lead, {})
        current = now.get("effect")
        effect = cycle[(cycle.index(current) + 1) % len(cycle)] if current in cycle else cycle[0]
        # The other zones follow, where they have the effect, in the colour each shows.
        for zone, effects in zone_effects.items():
            if effect not in effects:
                continue
            look = lighting.get(zone, {})
            colour = look.get("colour_hex") or now.get("colour_hex") or "#44d62c"
            service.set_lighting(
                device["id"],
                zone,
                effect,
                colour,
                look.get("speed", 2),
                look.get("direction", "right"),
            )
        return f"{device['name']}: {effect} lighting"

    # ---- profiles ------------------------------------------------------------------------

    def _profile(self, name):
        names = [p["name"] for p in self.profiles.store.list()]
        if not names:
            raise LookupError("There are no saved profiles")
        match = PROFILE.match(name)
        if match:
            number = int(match.group(1))
            if number > len(names):
                raise LookupError(f"There's no profile {number}: {len(names)} are saved")
            chosen = names[number - 1]
        else:
            active = self.profiles.store.active()
            at = names.index(active["name"]) if active and active["name"] in names else -1
            chosen = names[(at + 1) % len(names)]
        result = self.profiles.apply(chosen)
        if not result["applied"]:
            raise LookupError(f"None of the devices in profile {chosen!r} is connected")
        return f"applied profile {chosen!r}"
