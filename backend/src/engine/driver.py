"""What every driver in the Ctrl Engine has in common.

A driver is one way of reaching devices: raw HID for the Redragon, the Alienware and the GameSir,
the OpenRazer daemon for Razer's. The engine asks each driver which devices it handles, so the
rest of the app never needs to know which one is behind a device.

Two kinds of devices:

- those the driver finds itself (Razer's, the Alienware case lights): get_devices() lists them and
  get_device_state() gives their whole state;
- those the kernel's input devices show (keyboards and controllers, "input:..." ids), which are
  there to remap with or without a driver: capabilities_for() and state() give what the driver
  adds to them.

What a driver doesn't override, its devices don't have: the setters below refuse with a ValueError
(HTTP 400). Errors are the same everywhere: LookupError when the device isn't there (404),
ValueError for a wrong value or a missing feature (400), RuntimeError when what the driver needs
isn't running (503).
"""

NO_SETTING = "This device has no such setting"

# How a part of the engine is doing, for the System page.
OK = "ok"  # working
IDLE = "idle"  # nothing of its kind is connected
OFF = "off"  # optional, and not turned on
PROBLEM = "problem"  # needs fixing: the detail says what
MOCK = "mock"  # made-up devices


class Driver:
    id = ""
    name = ""  # what it drives, as the System page shows it
    # The separate program it goes through, if any; None when the app reaches the device itself.
    service = None
    # False in mock mode, for the drivers that would reach real hardware.
    enabled = True
    mock = False

    # ---- its devices -----------------------------------------------------------------------

    def handles(self, device_id):
        return False

    def get_devices(self):
        """The devices it finds itself."""
        return []

    def get_device_state(self, device_id):
        """The whole state of a device it finds itself; None if it isn't there."""
        return None

    def capabilities_for(self, device):
        """What it adds to the capabilities of an input device it handles."""
        return {}

    def state(self, device_id):
        """What it adds to the state of an input device it handles."""
        return {}

    def status(self):
        """(OK, IDLE, OFF, PROBLEM or MOCK, a sentence for the System page)."""
        return OK, ""

    # ---- running -----------------------------------------------------------------------------

    def start(self):
        pass

    def shutdown(self):
        pass

    # ---- settings ------------------------------------------------------------------------------

    def get_lighting(self, device_id):
        return {}

    def set_lighting(self, device_id, zone, effect, colour_hex, speed, direction):
        raise ValueError(NO_SETTING)

    def set_frame(self, device_id, frame):
        raise ValueError(NO_SETTING)

    def set_brightness(self, device_id, brightness):
        raise ValueError(NO_SETTING)

    def set_screensaver_off(self, device_id, enabled):
        raise ValueError(NO_SETTING)

    def set_performance(self, device_id, dpi_x, dpi_y, poll_rate, dpi_stage=None, dpi_stages=None):
        raise ValueError(NO_SETTING)

    def set_power(self, device_id, idle_time=None, low_battery_threshold=None):
        raise ValueError(NO_SETTING)

    def set_smart_reel(self, device_id, enabled):
        raise ValueError(NO_SETTING)

    def set_controller_settings(self, device_id, report_rate=None, rumble=None, lights_off=None):
        raise ValueError(NO_SETTING)

    def read_controller_settings(self, device_id):
        raise ValueError(NO_SETTING)
