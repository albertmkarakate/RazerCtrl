from ...dpi import check_stages
from ...frames import check_frame
from ...power import check_idle_time, check_low_battery
from ..driver import Driver
from .gamesir_lighting import LIGHTS_OFF_MINUTES, REPORT_RATES, RUMBLE_LEVELS, check_settings
from .gamesir_lighting import NOTES as GAMESIR_NOTES


class OpenRazerService(Driver):
    """Mock service for testing without hardware or the OpenRazer daemon."""

    id = "razer"
    name = "Razer devices"
    mock = True

    def __init__(self):
        self.manager = None
        self._mock_devices = [
            {
                "id": "viper-mock-001",
                "name": "Razer Viper Ultimate",
                "type": "mouse",
                "vid_pid": "1532:007c",
                "firmware": "v1.00",
                "capabilities": {
                    "has_lighting": True,
                    "has_dpi": True,
                    "has_dpi_stages": True,
                    "has_poll_rate": True,
                    "has_matrix": True,
                    "has_brightness": True,
                    "has_battery": True,
                    "has_idle_time": True,
                    "has_low_battery_threshold": True,
                    "max_dpi": 20000,
                    "poll_rates": [125, 500, 1000],
                    "effects": ["static", "spectrum", "breath", "none"],
                    "zones": ["matrix"],
                    "matrix": None,
                },
            },
            {
                "id": "blackwidow-mock-001",
                "name": "Razer BlackWidow V3 Pro",
                "type": "keyboard",
                "vid_pid": "1532:0241",
                "firmware": "v1.00",
                "capabilities": {
                    "has_lighting": True,
                    "has_dpi": False,
                    "has_dpi_stages": False,
                    "has_poll_rate": False,
                    "has_matrix": True,
                    "has_brightness": True,
                    "has_battery": False,
                    "has_idle_time": False,
                    "has_low_battery_threshold": False,
                    "max_dpi": None,
                    "poll_rates": [],
                    "effects": [
                        "static",
                        "spectrum",
                        "wave",
                        "breath",
                        "reactive",
                        "starlight",
                        "ripple",
                        "none",
                    ],
                    "zones": ["matrix"],
                    "matrix": [6, 22],
                },
            },
            {
                "id": "tartarus-mock-001",
                "name": "Razer Tartarus V2",
                "type": "keypad",
                "vid_pid": "1532:022b",
                "firmware": "v1.00",
                "capabilities": {
                    "has_lighting": True,
                    "has_dpi": False,
                    "has_dpi_stages": False,
                    "has_poll_rate": False,
                    "has_matrix": True,
                    "has_brightness": True,
                    "has_battery": False,
                    "has_idle_time": False,
                    "has_low_battery_threshold": False,
                    "max_dpi": None,
                    "poll_rates": [],
                    "effects": [
                        "static",
                        "spectrum",
                        "wave",
                        "breath",
                        "breath_random",
                        "reactive",
                        "starlight",
                        "starlight_random",
                        "ripple",
                        "none",
                    ],
                    "zones": ["matrix"],
                    "matrix": [4, 6],
                },
            },
            {
                # Not a Razer device: in the real app its lighting is the app's own
                # (keyboard_lighting.py). Here it stands in for it so the UI can be tried.
                "id": "redragon-mock-001",
                "name": "Redragon K587 PRO",
                "type": "keyboard",
                "vid_pid": "258a:010c",
                "firmware": None,
                "connection": "USB",
                "catalog_id": "redragon-k587-pro",
                "remap_id": "redragon-k587-pro",
                "capabilities": {
                    "has_lighting": True,
                    "has_dpi": False,
                    "has_dpi_stages": False,
                    "has_poll_rate": False,
                    "has_matrix": True,
                    "has_brightness": True,
                    "has_battery": False,
                    "has_idle_time": False,
                    "has_low_battery_threshold": False,
                    "has_screensaver_off": True,
                    "max_dpi": None,
                    "poll_rates": [],
                    "effects": ["static", "spectrum", "wave", "breath", "none", "onboard"],
                    "zones": ["matrix"],
                    "matrix": [6, 21],
                },
            },
            {
                # Not a Razer device either: an Alienware desktop's case lighting, which the real
                # app drives itself (alienware_lighting.py). "matrix" is every zone ("All").
                "id": "alienware-mock-001",
                "name": "Alienware Aurora R10",
                "type": "pc",
                "vid_pid": "187c:0550",
                "firmware": "1.1.7",
                "connection": "Internal USB",
                "catalog_id": "alienware-aurora-r10",
                "remap_id": None,
                "capabilities": {
                    "has_lighting": True,
                    "has_dpi": False,
                    "has_dpi_stages": False,
                    "has_poll_rate": False,
                    "has_matrix": False,
                    "has_brightness": True,
                    "has_battery": False,
                    "has_idle_time": False,
                    "has_low_battery_threshold": False,
                    "has_screensaver_off": True,
                    "max_dpi": None,
                    "poll_rates": [],
                    "effects": ["static", "breath", "spectrum", "none", "onboard"],
                    "zones": ["matrix", "head", "ring", "lettering"],
                    "zone_effects": {
                        "matrix": ["static", "breath", "spectrum", "none", "onboard"],
                        "head": ["static", "breath", "spectrum", "none"],
                        "ring": ["static", "breath", "spectrum", "none"],
                        "lettering": ["static", "breath", "spectrum", "none"],
                    },
                    "matrix": None,
                },
            },
            {
                # Not a Razer device either: a GameSir T4 Kaleid, whose lighting the real app saves
                # on the controller (gamesir_lighting.py). It keeps the real one's remap key.
                "id": "gamesir-mock-001",
                "name": "GameSir T4 Kaleid",
                "type": "controller",
                "vid_pid": "3537:1004",
                "firmware": None,
                "connection": "USB",
                "catalog_id": "xbox-controller",
                "remap_id": "3537:1004",
                "capabilities": {
                    "has_lighting": True,
                    "has_dpi": False,
                    "has_dpi_stages": False,
                    "has_poll_rate": False,
                    "has_matrix": False,
                    "has_brightness": True,
                    "has_battery": False,
                    "has_idle_time": False,
                    "has_low_battery_threshold": False,
                    "max_dpi": None,
                    "poll_rates": [],
                    "effects": ["static", "breath", "spectrum", "wave", "none", "onboard"],
                    "zones": ["matrix", "left", "right", "logo"],
                    "zone_effects": {
                        "matrix": ["static", "breath", "spectrum", "wave", "none", "onboard"],
                        "left": ["static", "breath", "spectrum", "wave", "none"],
                        "right": ["static", "breath", "spectrum", "wave", "none"],
                        "logo": ["static", "breath", "spectrum", "wave", "none"],
                    },
                    "matrix": None,
                    "lighting_note": GAMESIR_NOTES["ok"],
                    "has_controller_settings": True,
                    "report_rates": list(REPORT_RATES),
                    "rumble_levels": list(RUMBLE_LEVELS),
                    "lights_off_minutes": list(LIGHTS_OFF_MINUTES),
                },
            },
        ]
        self._state = {
            "viper-mock-001": {
                "battery": 85,
                "charging": False,
                "idle_time": 300,
                "low_battery_threshold": 10,
                "dpi": [1600, 1600],
                "poll_rate": 1000,
                "brightness": 75,
                "dpi_stages": {
                    "active": 2,
                    "stages": [
                        [800, 800],
                        [1600, 1600],
                        [3200, 3200],
                        [6400, 6400],
                        [12000, 12000],
                    ],
                },
            },
            "blackwidow-mock-001": {"battery": None, "charging": None, "brightness": 75},
            "tartarus-mock-001": {
                "battery": None,
                "charging": None,
                "brightness": 100,
                "profile_leds": {"red": False, "green": False, "blue": True},
            },
            "redragon-mock-001": {
                "battery": None,
                "charging": None,
                "brightness": 100,
                "lights_off_with_screensaver": True,
            },
            "gamesir-mock-001": {
                "battery": None,
                "charging": None,
                "brightness": 100,
                # As the real T4 Kaleid came: 250 Hz, rumble 60%, lights asleep after 10 min.
                "controller": {
                    "report_rate": 250,
                    "rumble": [60, 60],
                    "lights_off": 10,
                    "known": True,
                    "read_at": None,
                    "pending": False,
                    "status": "ok",
                },
            },
            "alienware-mock-001": {
                "battery": None,
                "charging": None,
                "brightness": 100,
                "lights_off_with_screensaver": False,
            },
        }
        self._lighting = {
            "viper-mock-001": {
                "matrix": {
                    "effect": "static",
                    "colour_hex": "#44d62c",
                    "speed": 2,
                    "direction": "right",
                }
            },
            "blackwidow-mock-001": {
                "matrix": {
                    "effect": "spectrum",
                    "colour_hex": "#ffffff",
                    "speed": 2,
                    "direction": "right",
                }
            },
            "tartarus-mock-001": {
                "matrix": {
                    "effect": "static",
                    "colour_hex": "#44d62c",
                    "speed": 2,
                    "direction": "right",
                }
            },
        }
        self._lighting["redragon-mock-001"] = {
            "matrix": {
                "effect": "onboard",
                "colour_hex": "#00ff41",
                "speed": 2,
                "direction": "right",
            }
        }
        self._lighting["gamesir-mock-001"] = {
            "matrix": {
                "effect": "onboard",
                "colour_hex": "#00ff41",
                "speed": 2,
                "direction": "right",
            }
        }
        self._lighting["alienware-mock-001"] = {
            "matrix": {
                "effect": "onboard",
                "colour_hex": "#00ff41",
                "speed": 2,
                "direction": "right",
            }
        }
        # Per-key colours drawn on each device, while no effect has replaced them.
        self._frames = {}

    def check_daemon(self):
        return True

    def refresh(self):
        return True

    def get_devices(self):
        return self._mock_devices

    def connections(self):
        return [(d["name"], d["vid_pid"]) for d in self._mock_devices]

    def _find(self, serial):
        for dev in self._mock_devices:
            if dev["id"] == serial:
                return dev
        raise LookupError("Device not found")

    def get_device_state(self, serial):
        try:
            dev = self._find(serial)
        except LookupError:
            return None
        return {
            "serial": serial,
            "name": dev["name"],
            "type": dev["type"],
            "firmware": dev["firmware"],
            **self._state[serial],
        }

    def get_lighting(self, serial):
        try:
            self._find(serial)
        except LookupError:
            return None
        lighting = {zone: dict(s) for zone, s in self._lighting[serial].items()}
        if serial in self._frames:
            lighting["matrix"] = {
                "effect": "custom",
                "frame": [list(r) for r in self._frames[serial]],
            }
        return lighting

    def set_frame(self, serial, frame):
        dev = self._find(serial)
        size = dev["capabilities"].get("matrix")
        if not size:
            raise ValueError(f"{dev['name']} has no per-key lighting")
        self._frames[serial] = check_frame(frame, *size)
        return True

    def restore_frames(self):
        return []

    def set_lighting(self, serial, zone, effect, colour_hex, speed, direction):
        dev = self._find(serial)
        if effect not in dev["capabilities"]["effects"]:
            raise ValueError(f"{dev['name']} does not support the '{effect}' effect")
        self._lighting[serial][zone or "matrix"] = {
            "effect": effect,
            "colour_hex": colour_hex,
            "speed": max(1, min(int(speed), 3)),
            "direction": "left" if direction in ("left", "up") else "right",
        }
        if (zone or "matrix") == "matrix":
            self._frames.pop(serial, None)
        return True

    def set_power(self, serial, idle_time=None, low_battery_threshold=None):
        device = self._find(serial)
        caps = device["capabilities"]
        if idle_time is None and low_battery_threshold is None:
            raise ValueError("Nothing to change: give a sleep timer or a low-battery level")
        if idle_time is not None:
            if not caps.get("has_idle_time"):
                raise ValueError(f"{device['name']} has no sleep timer")
            idle_time = check_idle_time(idle_time)
        if low_battery_threshold is not None:
            if not caps.get("has_low_battery_threshold"):
                raise ValueError(f"{device['name']} has no low-battery level")
            low_battery_threshold = check_low_battery(low_battery_threshold)
        if idle_time is not None:
            self._state[serial]["idle_time"] = idle_time
        if low_battery_threshold is not None:
            self._state[serial]["low_battery_threshold"] = low_battery_threshold
        return True

    def set_screensaver_off(self, serial, enabled):
        device = self._find(serial)
        if not device["capabilities"].get("has_screensaver_off"):
            raise ValueError(f"{device['name']} has no such setting")
        self._state[serial]["lights_off_with_screensaver"] = bool(enabled)
        return True

    def set_smart_reel(self, serial, enabled):
        device = self._find(serial)
        if "smart_reel" not in self._state[serial]:
            raise ValueError(f"{device['name']} has no Smart Reel")
        self._state[serial]["smart_reel"] = bool(enabled)
        return True

    def set_controller_settings(self, serial, report_rate=None, rumble=None, lights_off=None):
        """The mock GameSir's settings, checked as the real one's are and kept in memory."""
        state = self._state[serial] if serial in self._state else None
        self._find(serial)
        if not state or "controller" not in state:
            raise ValueError("This device has no such settings")
        wants = check_settings(report_rate, rumble, lights_off)
        if not wants:
            raise ValueError("Nothing to change")
        state["controller"] = dict(state["controller"], **wants)
        return state["controller"]

    def read_controller_settings(self, serial):
        state = self._state.get(serial)
        self._find(serial)
        if not state or "controller" not in state:
            raise ValueError("This device has no such settings")
        return state["controller"]

    def set_brightness(self, serial, brightness):
        self._find(serial)
        self._state[serial]["brightness"] = max(0, min(int(brightness), 100))
        return True

    def set_performance(self, serial, dpi_x, dpi_y, poll_rate, dpi_stage=None, dpi_stages=None):
        device = self._find(serial)
        state = self._state[serial]
        if dpi_x is not None or dpi_y is not None:
            state["dpi"] = [dpi_x or dpi_y, dpi_y or dpi_x]
        if dpi_stage is not None or dpi_stages is not None:
            if "dpi_stages" not in state:
                raise ValueError(f"{device['name']} does not support DPI stages")
            current = state["dpi_stages"]
            stages = current["stages"]
            if dpi_stages is not None:
                stages = check_stages(dpi_stages, device["capabilities"]["max_dpi"])
            if dpi_stage is None:
                dpi_stage = min(current["active"], len(stages))
            if not 1 <= dpi_stage <= len(stages):
                raise ValueError(f"DPI stage must be between 1 and {len(stages)}")
            state["dpi_stages"] = {"active": dpi_stage, "stages": [list(v) for v in stages]}
            state["dpi"] = list(stages[dpi_stage - 1])
        if poll_rate is not None:
            state["poll_rate"] = poll_rate
        return True
