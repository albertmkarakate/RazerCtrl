"""The Ctrl Engine (engine/): which driver gets a device, and what it says about its parts. The
drivers' own tests are in test_keyboard_lighting.py, test_alienware_lighting.py,
test_gamesir_lighting.py and test_frames.py."""

import pytest

from backend.src import input_devices
from backend.src.engine import Driver, Engine
from backend.src.engine.driver import IDLE, MOCK, OFF, OK, PROBLEM
from backend.src.engine.services import service_parts
from backend.tests.client import api_client


class Lamp(Driver):
    """A driver that finds its own devices."""

    id = "lamps"
    name = "Lamps"

    def __init__(self, present=True, status=(OK, "Shining.")):
        self.present = present
        self._state = status
        self.calls = []

    def handles(self, device_id):
        return device_id.startswith("lamp:")

    def get_devices(self):
        entry = {"id": "lamp:1", "name": "Desk lamp", "type": "lamp", "capabilities": {}}
        return [entry] if self.present else []

    def get_device_state(self, device_id):
        return {"serial": device_id, "brightness": 7} if self.present else None

    def get_lighting(self, device_id):
        if not self.present:
            raise LookupError("Device not found")
        return {"matrix": {"effect": "static"}}

    def set_brightness(self, device_id, brightness):
        self.calls.append((device_id, brightness))
        return True

    def status(self):
        return self._state

    def start(self):
        self.calls.append("start")

    def shutdown(self):
        self.calls.append("shutdown")


class Pad(Driver):
    """A driver that adds lights to a controller the kernel's input devices show."""

    id = "pads"
    name = "Pads"

    def handles(self, device_id):
        return device_id == "input:1111:2222"

    def capabilities_for(self, device):
        return {"has_lighting": True, "zones": [device["name"]]}

    def state(self, device_id):
        return {"brightness": 50}


class Razer(Driver):
    id = "razer"
    name = "Razer devices"
    service = "OpenRazer"

    def __init__(self, running=True):
        self.running = running

    def get_devices(self):
        if not self.running:
            raise RuntimeError("openrazer daemon not running")
        return [
            {
                "id": "PM1",
                "name": "Razer Basilisk V3 Pro",
                "type": "mouse",
                "vid_pid": "1532:00aa",
                "capabilities": {},
            }
        ]

    def get_device_state(self, device_id):
        return {"serial": device_id, "battery": 80} if device_id == "PM1" else None

    def set_performance(self, device_id, *args, **kwargs):
        return (device_id, args, kwargs)

    def status(self):
        return (OK, "Running.") if self.running else (PROBLEM, "Not running.")


class Remapper:
    def __init__(self):
        self.calls = []
        self.on = True

    def start(self):
        self.calls.append("start")

    def shutdown(self):
        self.calls.append("shutdown")

    def learn(self, key, vid_pid):
        self.calls.append((key, vid_pid))


def controller(name, ids):
    return {
        "id": f"input:{ids}",
        "name": name,
        "type": "controller",
        "vid_pid": ids,
        "remap_id": ids,
        "capabilities": {"has_lighting": False, "has_remap": True},
    }


@pytest.fixture
def inputs(monkeypatch):
    """A controller with a driver, one without, and the Razer mouse, as the kernel shows them."""
    found = [controller("Glow pad", "1111:2222"), controller("Plain pad", "3333:4444")]
    monkeypatch.setattr(input_devices, "list_devices", lambda: found)
    monkeypatch.setattr(
        input_devices,
        "get_device_state",
        lambda device_id: next(({"name": d["name"]} for d in found if d["id"] == device_id), None),
    )
    monkeypatch.setattr(input_devices, "present_ids", lambda: {(0x1532, 0x00AA)})
    return found


def by_id(items):
    return {item["id"]: item for item in items}


def test_devices_come_from_every_driver(inputs):
    remapper = Remapper()
    engine = Engine([Lamp(), Pad()], Razer(), remapper)
    devices = engine.get_devices()
    assert [d["id"] for d in devices] == ["PM1", "input:1111:2222", "input:3333:4444", "lamp:1"]
    found = by_id(devices)
    # The mouse is remapped by model, and the remapper learns the connection it's on.
    assert found["PM1"]["capabilities"]["has_remap"]
    assert remapper.calls == [(found["PM1"]["remap_id"], "1532:00aa")]
    # Only the controller with a driver gets lights.
    assert found["input:1111:2222"]["capabilities"] == {
        "has_lighting": True,
        "has_remap": True,
        "zones": ["Glow pad"],
    }
    assert not found["input:3333:4444"]["capabilities"]["has_lighting"]


def test_each_call_goes_to_the_devices_driver(inputs):
    lamp, razer = Lamp(), Razer()
    engine = Engine([lamp, Pad()], razer, Remapper())
    assert engine.driver_for("lamp:1") is lamp and engine.driver_for("PM1") is razer
    assert engine.set_brightness("lamp:1", 30) and lamp.calls == [("lamp:1", 30)]
    call = engine.set_performance("PM1", None, None, None, dpi_stage=2)
    assert call == ("PM1", (None, None, None), {"dpi_stage": 2})
    assert engine.get_device_state("lamp:1")["brightness"] == 7
    assert engine.get_device_state("PM1")["battery"] == 80
    # What the input scan knows, with what the driver adds.
    assert engine.get_device_state("input:1111:2222") == {"name": "Glow pad", "brightness": 50}
    assert engine.get_device_state("input:3333:4444") == {"name": "Plain pad"}
    assert engine.get_device_state("input:9999:9999") is None


def test_the_remapper_shows_when_its_switched_off(inputs):
    remapper = Remapper()
    engine = Engine([Lamp(), Pad()], Razer(), remapper)
    assert engine.parts()[-1]["state"] == "ok"
    remapper.on = False
    part = engine.parts()[-1]
    assert (part["id"], part["state"]) == ("remapper", "off") and "Switched off" in part["detail"]


def test_what_a_driver_lacks_is_refused():
    engine = Engine([Lamp(), Pad()], Razer(), Remapper())
    for refused in (
        lambda: engine.set_lighting("lamp:1", "matrix", "static", "#ffffff", 2, "right"),
        lambda: engine.set_frame("lamp:1", [["#ffffff"]]),
        lambda: engine.set_screensaver_off("lamp:1", True),
        lambda: engine.set_performance("lamp:1", 800, 800, None),
        lambda: engine.set_power("lamp:1", idle_time=300),
        lambda: engine.set_smart_reel("lamp:1", True),
        lambda: engine.set_controller_settings("lamp:1", 1000, None, None),
        lambda: engine.read_controller_settings("lamp:1"),
        lambda: engine.set_brightness("input:1111:2222", 10),
    ):
        with pytest.raises(ValueError, match="no such setting"):
            refused()


def test_lighting_is_none_for_a_device_that_has_none_or_is_gone(inputs):
    engine = Engine([Lamp()], Razer(), Remapper())
    assert engine.get_lighting("lamp:1") == {"matrix": {"effect": "static"}}
    assert engine.get_lighting("input:3333:4444") is None  # a controller no driver knows
    engine.others[0].present = False
    assert engine.get_lighting("lamp:1") is None
    engine.others[0].present, engine.others[0].enabled = True, False
    assert engine.get_lighting("lamp:1") is None


def test_it_starts_and_stops_everything():
    lamp, remapper = Lamp(), Remapper()
    engine = Engine([lamp], Razer(), remapper)
    engine.start()
    engine.shutdown()
    assert lamp.calls == remapper.calls == ["start", "shutdown"]
    remapper = Remapper()
    engine = Engine([], Razer(), remapper, remap=False)
    engine.start()
    assert remapper.calls == []


def test_forced_mock_mode_lists_nothing_real(inputs):
    engine = Engine([Pad()], Razer(), Remapper(), mock=True)
    assert [d["id"] for d in engine.get_devices()] == ["PM1"]
    assert engine.get_device_state("input:1111:2222") is None


def test_the_parts_name_their_devices(inputs):
    parts = by_id(Engine([Lamp(), Pad()], Razer(), Remapper()).parts())
    assert list(parts) == ["razer", "pads", "lamps", "remapper"]
    assert parts["razer"] == {
        "id": "razer",
        "name": "Razer devices",
        "service": "OpenRazer",
        "state": OK,
        "detail": "Running.",
        "devices": ["Razer Basilisk V3 Pro"],  # not the pad no driver knows
    }
    assert parts["pads"]["devices"] == ["Glow pad"] and parts["pads"]["service"] is None
    assert parts["remapper"]["devices"] == ["Razer Basilisk V3 Pro", "Glow pad", "Plain pad"]


def test_the_parts_without_devices_or_openrazer(inputs):
    lamp = Lamp(present=False)
    parts = by_id(Engine([lamp], Razer(running=False), Remapper()).parts())
    assert parts["razer"]["state"] == PROBLEM and parts["razer"]["devices"] == []
    assert parts["lamps"]["state"] == IDLE
    assert parts["remapper"]["devices"] == ["Glow pad", "Plain pad"]
    # A problem stays one, whether or not it has devices.
    lamp._state = (PROBLEM, "No access.")
    parts = by_id(Engine([lamp], Razer(), Remapper(), remap=False).parts())
    assert parts["lamps"]["detail"] == "No access." and parts["lamps"]["state"] == PROBLEM
    assert parts["remapper"]["state"] == PROBLEM and parts["remapper"]["devices"] == []


class Source:
    def __init__(self, state):
        self._state = state

    def state(self):
        if isinstance(self._state, Exception):
            raise self._state
        return self._state


def test_the_separate_programs():
    sound = {"available": True, "problem": None, "error": None, "running": True}
    good = [
        Source({"available": True, "name": "Radeon"}),
        Source({"available": True, "error": None}),
        Source({"available": True, "writable": True}),
        Source(sound),
    ]
    parts = by_id(service_parts(*good))
    assert [p["state"] for p in parts.values()] == [OK] * 4
    assert parts["gpu"]["devices"] == ["Radeon"] and parts["gpu"]["service"] == "LACT"

    parts = by_id(
        service_parts(
            Source({"available": False, "error": "LACT isn't running"}),
            Source({"available": False, "error": "No daemon"}),
            Source({"available": True, "writable": False}),
            Source(dict(sound, running=False)),
        )
    )
    assert [p["state"] for p in parts.values()] == [OFF, OFF, PROBLEM, OFF]
    assert parts["gpu"]["detail"] == "LACT isn't running"

    # One that can't be read doesn't hide the others.
    parts = by_id(service_parts(Source(OSError("boom")), *good[1:]))
    assert parts["gpu"]["state"] == PROBLEM and "boom" in parts["gpu"]["detail"]
    assert parts["sound"]["state"] == OK


def test_the_engine_route_in_mock_mode():
    with api_client() as client:
        body = client.get("/api/engine").json()
    parts = by_id(body["parts"])
    assert body["mode"] == "mock"
    assert list(parts)[0] == "razer" and list(parts)[-4:] == ["gpu", "power", "thermal", "sound"]
    assert parts["razer"]["state"] == MOCK and "Razer Viper Ultimate" in parts["razer"]["devices"]
    assert parts["alienware"]["state"] == OFF
