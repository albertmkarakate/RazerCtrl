"""The engine: every device the app knows, behind one set of calls.

It has the calls of a driver (see driver.py), and passes each to the driver that handles the
device. The first driver that says it handles a device gets it; what no driver claims goes to the
Razer driver, whose ids are serial numbers. So a device moves from one driver to another by the
order of the list alone, and profiles, key bindings and the API stay as they are.

The remapper isn't a driver, as it takes any keyboard, mouse or controller whatever sets its
lights, but the engine starts and stops it and marks the devices it can take.
"""

import logging

from .. import input_devices
from .driver import IDLE, MOCK, OFF, OK, PROBLEM

logger = logging.getLogger(__name__)


class Engine:
    """drivers: the drivers of the devices that aren't Razer's, first match first; razer: the
    driver of the rest. remap: whether remapping can work here. mock: forced mock mode, where
    nothing real is listed or changed."""

    def __init__(self, drivers, razer, remapper, remap=True, mock=False):
        self.others = list(drivers)
        self.razer = razer
        self.remapper = remapper
        self.remap = remap
        self.mock = mock

    @property
    def drivers(self):
        return [*self.others, self.razer]

    def driver_for(self, device_id):
        for driver in self.others:
            if driver.handles(device_id):
                return driver
        return self.razer

    # ---- running -----------------------------------------------------------------------------

    def start(self):
        if self.remap:
            self.remapper.start()
        for driver in self.drivers:
            driver.start()

    def shutdown(self):
        self.remapper.shutdown()
        for driver in self.drivers:
            driver.shutdown()

    # ---- devices -------------------------------------------------------------------------------

    def _input_devices(self):
        """Connected non-Razer devices the app knows (none in forced mock mode), with what their
        drivers add."""
        if self.mock:
            return []
        try:
            devices = input_devices.list_devices()
        except Exception as e:
            logger.warning(f"Input device scan failed: {e}")
            return []
        for device in devices:
            driver = self.driver_for(device["id"])
            if driver is not self.razer:
                device["capabilities"].update(driver.capabilities_for(device))
            device["capabilities"]["has_remap"] = self.remap
        return devices

    def _mark_remap(self, devices):
        """Say which of the Razer (or mock) devices can be remapped, and under which key."""
        real = self.remap and not self.razer.mock
        present = input_devices.present_ids() if real else {}
        for device in devices:
            if device.get("type") == "pc":
                # The mock Aurora: case lights, nothing to remap.
                device["capabilities"]["has_remap"] = False
                continue
            try:
                ids = input_devices.parse_vid_pid(device.get("vid_pid") or "")
            except ValueError:
                ids = None
            # The mock remapper takes every mock device. With OpenRazer missing but remapping on,
            # the mock devices aren't there to remap.
            device["capabilities"]["has_remap"] = (self.mock and self.remap) or ids in present
            # By model, so the bindings are the same over a cable, a dongle or Bluetooth. A mock
            # device standing in for a non-Razer one brings the remap key the real one has.
            device["remap_id"] = (
                device.get("remap_id")
                or input_devices.razer_key(device.get("name"))
                or device.get("vid_pid")
            )
            if real and ids:
                self.remapper.learn(device["remap_id"], device["vid_pid"])
        return devices

    def get_devices(self):
        """Every connected device. RuntimeError when the Razer driver's service isn't running."""
        devices = self._mark_remap(self.razer.get_devices())
        devices = devices + self._input_devices()
        for driver in self.others:
            devices = devices + driver.get_devices()
        return devices

    def get_device_state(self, device_id):
        """A device's state as /api/device gives it; None if it isn't connected."""
        driver = self.driver_for(device_id)
        if not device_id.startswith("input:"):
            return driver.get_device_state(device_id)
        state = None if self.mock else input_devices.get_device_state(device_id)
        if state and driver is not self.razer:
            state.update(driver.state(device_id))
        return state

    # ---- settings, each passed to the device's driver --------------------------------------------

    def get_lighting(self, device_id):
        """What each lighting zone shows now; None if the device isn't connected or no driver
        sets its lights."""
        driver = self.driver_for(device_id)
        if not driver.enabled or (driver is self.razer and device_id.startswith("input:")):
            return None
        try:
            return driver.get_lighting(device_id)
        except LookupError:
            return None

    def set_lighting(self, device_id, *args):
        return self.driver_for(device_id).set_lighting(device_id, *args)

    def set_frame(self, device_id, frame):
        return self.driver_for(device_id).set_frame(device_id, frame)

    def set_brightness(self, device_id, brightness):
        return self.driver_for(device_id).set_brightness(device_id, brightness)

    def set_screensaver_off(self, device_id, enabled):
        return self.driver_for(device_id).set_screensaver_off(device_id, enabled)

    def set_performance(self, device_id, *args, **kwargs):
        return self.driver_for(device_id).set_performance(device_id, *args, **kwargs)

    def set_power(self, device_id, *args, **kwargs):
        return self.driver_for(device_id).set_power(device_id, *args, **kwargs)

    def set_smart_reel(self, device_id, enabled):
        return self.driver_for(device_id).set_smart_reel(device_id, enabled)

    def set_controller_settings(self, device_id, *args):
        return self.driver_for(device_id).set_controller_settings(device_id, *args)

    def read_controller_settings(self, device_id):
        return self.driver_for(device_id).read_controller_settings(device_id)

    # ---- how it's doing -----------------------------------------------------------------------

    def parts(self):
        """The drivers and the remapper, with their devices, for the System page."""
        try:
            devices = self.get_devices()
        except Exception as e:
            logger.info(f"Listing the devices for the engine's state failed: {e}")
            # Without the Razer ones: their driver says what's wrong.
            devices = self._input_devices()
            for driver in self.others:
                devices = devices + driver.get_devices()
        parts = []
        for driver in reversed(self.drivers):
            state, detail = OFF, "Off with mock devices."
            if not self.mock:
                state, detail = driver.status()
            if driver.mock:
                state, detail = MOCK, "Made-up devices: nothing real is changed."
            names = [
                d["name"]
                for d in devices
                if self.driver_for(d["id"]) is driver
                # A controller no driver knows is only there to remap.
                and not (driver is self.razer and d["id"].startswith("input:"))
            ]
            if state == OK and not names:
                state, detail = IDLE, "None connected."
            parts.append(part(driver.id, driver.name, driver.service, state, detail, names))
        remapped = [d["name"] for d in devices if d["capabilities"].get("has_remap")]
        if self.remap:
            state, detail = (OK, "Remaps, macros and Game mode.") if remapped else (IDLE, "")
            if not self.remapper.on:
                state, detail = OFF, "Switched off: other programs have your devices to themselves."
        else:
            state, detail = PROBLEM, "python-evdev is missing: see the Setup tab."
        if self.mock and self.remap:
            state = MOCK
        parts.append(part("remapper", "Keys and buttons", None, state, detail, remapped))
        return parts


def part(id_, name, service, state, detail, devices=()):
    return {
        "id": id_,
        "name": name,
        "service": service,
        "state": state,
        "detail": detail,
        "devices": list(devices),
    }
