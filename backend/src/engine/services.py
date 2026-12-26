"""The separate programs the app works through, as the System page shows them beside the engine's
own drivers (Engine.parts). They stay separate because they need root (LACT, for the graphics
card), are shared with the desktop (power-profiles-daemon) or carry the sound (PipeWire). They're
only read here, and each is optional."""

import logging

from .driver import OFF, OK, PROBLEM
from .engine import part

logger = logging.getLogger(__name__)


def _gpu(gpu):
    state = gpu.state()
    if not state["available"]:
        return OFF, state["error"], []
    return OK, "Clocks, power limit and fan.", [state["name"]]


def _power(power_modes):
    state = power_modes.state()
    if not state["available"]:
        return OFF, state["error"], []
    return OK, "Shared with your desktop's power applet.", []


def _thermal(thermal_modes):
    state = thermal_modes.state()
    if not state["available"]:
        return OFF, "This computer's firmware offers no thermal modes.", []
    if not state["writable"]:
        return PROBLEM, "The Ctrl app can't change them yet: the Setup tab has the command.", []
    return OK, "The firmware's own modes.", []


def _sound(effects):
    state = effects.state()
    if not state["available"]:
        return OFF, state["problem"], []
    if state["error"]:
        return PROBLEM, state["error"], []
    if not state["running"]:
        return OFF, "Surround, equalizer and crossfeed are all off.", []
    return OK, "Keeps playing while the Ctrl app restarts.", []


def service_parts(gpu, power_modes, thermal_modes, effects):
    parts = []
    for id_, name, service, read, source in (
        ("gpu", "Graphics card", "LACT", _gpu, gpu),
        ("power", "Power modes", "power-profiles-daemon", _power, power_modes),
        ("thermal", "Thermal modes", "Linux kernel", _thermal, thermal_modes),
        ("sound", "Sound effects", "PipeWire", _sound, effects),
    ):
        try:
            state, detail, devices = read(source)
        except Exception as e:
            logger.warning("Couldn't read the state of %s: %s", service, e)
            state, detail, devices = PROBLEM, f"Couldn't read its state: {e}", []
        parts.append(part(id_, name, service, state, detail, devices))
    return parts
