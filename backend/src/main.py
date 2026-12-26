import base64
import binascii
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Optional

from . import input_devices, system_check
from .app_rules import AppRules
from .battery_rules import BatteryRules
from .device_actions import DeviceActions
from .engine import Engine
from .engine.drivers.alienware_lighting import AlienwareLighting
from .engine.drivers.gamesir_lighting import GameSirLighting
from .engine.drivers.keyboard_lighting import KeyboardLighting
from .engine.drivers.openrazer_stub import OpenRazerService as MockOpenRazerService
from .engine.services import service_parts
from .gpu_lact import Gpu, GpuError, MockLactLink
from .macros import MacroStore
from .profiles import ProfileManager, ProfileStore
from .request_guard import RequestGuard, is_local_bind
from .power_modes import MockLink as MockPowerLink, PowerModeError, PowerModes
from .thermal_modes import MockThermalModes, ThermalError, ThermalModes
from .mock_remapper import MockRemapManager
from .remapper import RemapManager
from .audio import Audio, AudioError, FakeAudio
from .sound_effects import EffectsError, SoundEffects
from .sound_quality import FakeQuality, QualityError, SoundQuality
from .system_stats import SystemStats

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

FORCE_MOCK = os.environ.get("RAZERCTRL_MOCK", "").lower() in ("1", "true", "yes")
try:
    if FORCE_MOCK:
        raise ImportError("RAZERCTRL_MOCK is set")
    from .engine.drivers.openrazer_service import OpenRazerService
except Exception as e:
    logger.warning(
        "OpenRazer unavailable (%s) - using MOCK devices. Hardware will NOT be changed.", e
    )
    OpenRazerService = MockOpenRazerService

# Remapping changes what real keyboards and mice send, so forced mock mode has a mock remapper
# instead, which only keeps the mock devices' bindings (mock_remapper.py). Both check bindings
# against python-evdev's key names.
REMAP_ENABLED = input_devices.available()
macro_store = MacroStore()


def _razer_connections():
    """(remap key, USB ID) of each connected Razer device, so a remap follows its device to
    another connection (a mouse from its cable to its dongle) while the app isn't open."""
    return [(input_devices.razer_key(name), usb_id) for name, usb_id in razer.connections()]


if FORCE_MOCK:
    remap_manager = MockRemapManager(
        macros=macro_store, connected=lambda: {d["remap_id"] for d in engine.get_devices()}
    )
else:
    remap_manager = RemapManager(macros=macro_store, discover=_razer_connections)
if REMAP_ENABLED:
    # A device whose bindings use an edited macro restarts with the new version.
    macro_store.listeners.append(remap_manager.refresh)


@asynccontextmanager
async def lifespan(_app):
    engine.start()
    battery_rules.start()
    # Before app rules, which may change it: the mode picked on the PC page, if a restart lost it.
    thermal_modes.restore()
    app_rules.start()
    yield
    battery_rules.shutdown()
    app_rules.shutdown()
    engine.shutdown()


app = FastAPI(title="Ctrl API", lifespan=lifespan)

# Only pages served from this machine may call the API: it can remap the keyboard.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?",
    allow_methods=["*"],
    allow_headers=["*"],
)
# CORS alone doesn't stop other websites sending requests or opening WebSockets to localhost.
# Added last, so it runs first.
app.add_middleware(
    RequestGuard, any_host=not is_local_bind(os.environ.get("RAZERCTRL_HOST", "127.0.0.1"))
)

try:
    razer = OpenRazerService()
except Exception as e:
    logger.warning("Could not start OpenRazer service (%s) - using MOCK devices.", e)
    razer = MockOpenRazerService()

BACKEND_MODE = "mock" if razer.mock else "openrazer"
logger.info("Device backend: %s", BACKEND_MODE)

# Every device goes through the engine, which picks its driver. The drivers of the app's own are
# off in forced mock mode, like remapping: they change real devices.
engine = Engine(
    [
        AlienwareLighting(enabled=not FORCE_MOCK),
        GameSirLighting(enabled=not FORCE_MOCK),
        KeyboardLighting(enabled=not FORCE_MOCK),
    ],
    razer,
    remap_manager,
    remap=REMAP_ENABLED,
    mock=FORCE_MOCK,
)

profile_store = ProfileStore()
profile_manager = ProfileManager(
    profile_store,
    engine,
    remap_manager,
    engine.get_devices,
    REMAP_ENABLED,
    sound=lambda: effects,
)
# Bindings that change a device (DPI, lighting, profiles) are done by these.
remap_manager.actions = DeviceActions(engine, profile_manager)


class LightingRequest(BaseModel):
    serial: str
    zone: str = "matrix"
    effect: str
    colour_hex: str = "#00ff41"
    speed: int = 2
    direction: str = "right"


class FrameRequest(BaseModel):
    # One "#rrggbb" colour per LED of the device's matrix: rows of columns.
    frame: List[List[str]]


class PerformanceRequest(BaseModel):
    serial: str
    dpi_x: Optional[int] = None
    dpi_y: Optional[int] = None
    poll_rate: Optional[int] = None
    dpi_stage: Optional[int] = None
    # Edited stages, [[x, y], ...]; dpi_stage then picks the active one.
    dpi_stages: Optional[List[List[int]]] = None


class BrightnessRequest(BaseModel):
    serial: str
    brightness: int


class ScreensaverRequest(BaseModel):
    serial: str
    # Keep the device's lights off while the screen saver (or lock screen) is on.
    enabled: bool


class PowerRequest(BaseModel):
    serial: str
    # Seconds without use before a wireless device sleeps (60-900), and the battery percent at
    # which it blinks to warn it's low (5-25). Either can be left out.
    idle_time: Optional[int] = None
    low_battery_threshold: Optional[int] = None


class DeviceRequest(BaseModel):
    serial: str


class ControllerSettingsRequest(BaseModel):
    serial: str
    # Any of: the report rate (Hz), rumble strength [left, right] (%), and minutes before the
    # lights sleep (0: never).
    report_rate: Optional[int] = None
    rumble: Optional[List[int]] = None
    lights_off: Optional[int] = None


class RemapUpdate(BaseModel):
    enabled: bool
    bindings: Dict[str, str]
    # Control id -> the code it really sends (found with /detect); None keeps the saved ones.
    sends: Optional[Dict[str, str]] = None


class RemapSwitch(BaseModel):
    on: bool


class DetectRequest(BaseModel):
    # How long to wait for a control to be pressed.
    seconds: float = Field(default=5.0, ge=0.5, le=15.0)


class MacroBody(BaseModel):
    name: str
    repeat: str = "once"
    steps: List[Dict[str, Any]]


class ProfileCreate(BaseModel):
    name: str
    # device id -> {"lighting": bool, "performance": bool, "bindings": bool}
    devices: Dict[str, Dict[str, bool]]
    # Overwrite an existing profile ("Update with current settings").
    replace: bool = False
    # Also keep the sound effects (surround, equalizer, crossfeed).
    sound: bool = False


@app.get("/api/health")
async def health():
    daemon = razer.check_daemon()
    return {"status": "ok", "mode": BACKEND_MODE, "daemon": daemon}


@app.get("/api/system/checks")
def system_checks():
    """Is this machine set up for the app? Each check comes with a fix. (Runs in a thread.)"""
    running = BACKEND_MODE == "openrazer" and bool(razer.check_daemon())
    version = None
    if running:
        try:
            version = razer.manager.daemon_version
        except Exception:
            pass
    return {"checks": system_check.run_checks(BACKEND_MODE, FORCE_MOCK, running, version)}


system_stats = SystemStats()
# Mock mode mustn't change the real sound either: it gets a made-up setup.
audio = FakeAudio() if FORCE_MOCK else Audio()
effects = SoundEffects(mock=FORCE_MOCK)
quality = FakeQuality() if FORCE_MOCK else SoundQuality(audio.sinks)


class AudioChange(BaseModel):
    volume: Optional[int] = None
    muted: Optional[bool] = None
    default: Optional[bool] = None
    device: Optional[str] = None


@app.get("/api/audio")
def get_audio():
    """Outputs, inputs and the apps playing or recording, from PipeWire or PulseAudio."""
    try:
        return audio.state()
    except AudioError as e:
        return {"available": False, "error": str(e)}


# ---- Sound effects and output quality (before the catch-all audio route below) -------------


class SurroundChange(BaseModel):
    enabled: Optional[bool] = None
    hrir: Optional[str] = None


class EqChange(BaseModel):
    enabled: Optional[bool] = None
    preset: Optional[str] = None
    gains: Optional[list[float]] = None


class CrossfeedChange(BaseModel):
    enabled: Optional[bool] = None
    strength: Optional[str] = None


class EffectsChange(BaseModel):
    output: Optional[str] = None
    surround: Optional[SurroundChange] = None
    eq: Optional[EqChange] = None
    crossfeed: Optional[CrossfeedChange] = None


class PresetSave(BaseModel):
    name: str


class CorrectionUpload(BaseModel):
    name: str = Field(default="", max_length=200)
    text: str = Field(max_length=100_000)


class HrirUpload(BaseModel):
    name: str = Field(max_length=200)
    # Base64 of a WAV file of up to 8 MB.
    data: str = Field(max_length=12 * 2**20)


class QualityChange(BaseModel):
    match: bool
    rates: Optional[list[int]] = None


def _effects_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except EffectsError as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.get("/api/audio/effects")
def get_effects():
    """The app's own sound effects: surround, equalizer and crossfeed, and what's on."""
    return effects.state()


@app.put("/api/audio/effects")
def change_effects(body: EffectsChange):
    """Turn effects on or off and set them; band gains change live."""
    parts = {}
    for key in body.model_fields_set:
        value = getattr(body, key)
        parts[key] = value.model_dump(exclude_unset=True) if isinstance(value, BaseModel) else value
    return _effects_call(effects.change, **parts)


@app.post("/api/audio/effects/presets")
def save_effects_preset(body: PresetSave):
    """Save the equalizer's bands as a preset of your own."""
    return _effects_call(effects.save_preset, body.name)


@app.delete("/api/audio/effects/presets/{name}")
def delete_effects_preset(name: str):
    return _effects_call(effects.delete_preset, name)


@app.put("/api/audio/effects/correction")
def set_effects_correction(body: CorrectionUpload):
    """Headphone correction from an AutoEQ ParametricEQ.txt or Equalizer APO file's text."""
    return _effects_call(effects.set_correction, body.text, body.name)


@app.delete("/api/audio/effects/correction")
def clear_effects_correction():
    return _effects_call(effects.clear_correction)


@app.post("/api/audio/effects/hrir")
def add_effects_hrir(body: HrirUpload):
    """Add a HeSuVi impulse response (.wav) for surround."""
    try:
        data = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="The file didn't arrive whole")
    return _effects_call(effects.add_hrir, body.name, data)


@app.post("/api/audio/effects/others/{unit}/off")
def turn_off_other_effect(unit: str):
    """Turn off another app's surround effect (a user service), so sound isn't processed
    twice."""
    return _effects_call(effects.turn_off_other, unit)


@app.get("/api/audio/quality")
def get_quality():
    """Each output's formats and rates, and whether PipeWire may switch rates."""
    try:
        return quality.state()
    except (AudioError, QualityError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.put("/api/audio/quality")
def change_quality(body: QualityChange):
    try:
        return quality.set_match(body.match, body.rates)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except (AudioError, QualityError) as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.put("/api/audio/{kind}/{item_id:path}")
def change_audio(kind: str, item_id: str, body: AudioChange):
    """Set the volume, mute, default device or routing of an output, input or app."""
    try:
        return audio.change(kind, item_id, **body.model_dump())
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AudioError as e:
        raise HTTPException(status_code=503, detail=str(e))


# Plain handlers (run in a thread): the first reading waits a moment to measure CPU load.
@app.get("/api/system/stats")
def get_system_stats():
    """Live temperatures, load, fans, memory and power profile of this computer."""
    return system_stats.snapshot()


@app.get("/api/engine")
def get_engine():
    """The parts of the engine for the System page: each driver with its devices, the remapper,
    and the separate programs the app works through. (Runs in a thread.)"""
    return {
        "parts": engine.parts() + service_parts(gpu, power_modes, thermal_modes, effects),
        "mode": BACKEND_MODE,
    }


@app.get("/api/system/info")
def get_system_info():
    """The signed-in user, host name and operating system, for the sidebar."""
    return system_stats.info()


@app.get("/api/devices")
async def get_devices():
    try:
        return engine.get_devices()
    except RuntimeError as e:
        logger.warning(f"Device fetch failed: {e}")
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.error(f"Unexpected error fetching devices: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@app.get("/api/device/{serial}")
async def get_device(serial: str):
    try:
        state = engine.get_device_state(serial)
        if not state:
            raise HTTPException(status_code=404, detail="Device not found")
        return state
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching device {serial}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@app.get("/api/lighting/{serial}")
def get_lighting(serial: str):
    """What each lighting zone shows now: {zone: {effect, colour_hex, speed, direction}},
    {"matrix": {effect: "custom", frame}} for per-key colours, or {zone: {unsupported: name}}
    for an effect the app can't set. (Runs in a thread.)"""
    try:
        lighting = engine.get_lighting(serial)
    except Exception as e:
        logger.error(f"Error reading lighting of {serial}: {e}")
        raise HTTPException(status_code=500, detail="Couldn't read the device's lighting")
    if lighting is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return lighting


def _device_call(action: str, fn, *args):
    """Run a device write and translate service errors into HTTP errors."""
    try:
        if not fn(*args):
            raise HTTPException(status_code=400, detail=f"Device rejected {action} change")
        return {"status": "success"}
    except HTTPException:
        raise
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.error(f"Error setting {action}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to set {action}: {e}")


@app.post("/api/lighting")
async def set_lighting(request: LightingRequest):
    return _device_call(
        "lighting",
        engine.set_lighting,
        request.serial,
        request.zone,
        request.effect,
        request.colour_hex,
        request.speed,
        request.direction,
    )


@app.put("/api/lighting/{serial}/frame")
def set_frame(serial: str, request: FrameRequest):
    """Give each LED its own colour (per-key lighting). (Runs in a thread.)"""
    return _device_call("per-key lighting", engine.set_frame, serial, request.frame)


@app.post("/api/brightness")
async def set_brightness(request: BrightnessRequest):
    return _device_call("brightness", engine.set_brightness, request.serial, request.brightness)


@app.post("/api/lighting/screensaver")
async def set_screensaver_off(request: ScreensaverRequest):
    """Whether the device's lights go off while the screen saver is on."""
    return _device_call(
        "screen saver lighting", engine.set_screensaver_off, request.serial, request.enabled
    )


# ---- A controller's own settings (the GameSir T4 Kaleid's) ---------------------------------


@app.post("/api/controller/settings")
def set_controller_settings(request: ControllerSettingsRequest):
    """Change a controller's report rate, rumble strength or lights' sleep timer. The GameSir
    saves them a moment later, leaving XInput mode for about two seconds."""
    return _device_call(
        "controller settings",
        engine.set_controller_settings,
        request.serial,
        request.report_rate,
        request.rumble,
        request.lights_off,
    )


@app.post("/api/controller/settings/read")
def read_controller_settings(request: DeviceRequest):
    """Read a controller's settings from it (the GameSir leaves XInput mode for two seconds)."""
    return _device_call(
        "reading controller settings", engine.read_controller_settings, request.serial
    )


# ---- Battery rules: save power when a wireless mouse runs low -------------------------------

battery_rules = BatteryRules(
    engine.get_devices,
    engine.get_device_state,
    set_poll_rate=lambda serial, hz: engine.set_performance(serial, None, None, hz),
    set_brightness=engine.set_brightness,
    set_idle_time=lambda serial, seconds: engine.set_power(serial, idle_time=seconds),
    apply_profile=lambda name: profile_manager.apply(name),
    # Mock mode keeps them in memory, like the mock devices' own settings.
    persist=not FORCE_MOCK,
)


power_modes = PowerModes(MockPowerLink() if FORCE_MOCK else None)
thermal_modes = MockThermalModes() if FORCE_MOCK else ThermalModes()
# The graphics card through LACT's daemon, which the user turns on (`systemctl enable lactd`).
gpu = Gpu(MockLactLink() if FORCE_MOCK else None)


def _keyboards():
    """Remap keys of the keyboards and keypads the remapper can reach, for app rules' Game
    mode."""
    if not REMAP_ENABLED:
        return []
    try:
        devices = engine.get_devices()
    except RuntimeError:
        return []
    return [
        d["remap_id"]
        for d in devices
        if d.get("type") in ("keyboard", "keypad")
        and d["capabilities"].get("has_remap")
        and d.get("remap_id")
    ]


app_rules = AppRules(
    power_modes,
    apply_profile=lambda name: profile_manager.apply(name),
    active_profile=lambda: (profile_store.active() or {}).get("name"),
    keyboards=_keyboards,
    game_mode=lambda key: remap_manager.state(key)["game_mode"],
    set_game_mode=lambda key, game_mode: remap_manager.set_game_mode(key, game_mode),
    gpu=gpu,
    thermal=thermal_modes,
    persist=not FORCE_MOCK,
)


class PowerModeRequest(BaseModel):
    profile: str


class AppRulesRequest(BaseModel):
    rules: List[Dict[str, Any]]


@app.get("/api/power-mode")
def get_power_mode():
    """The power mode (power-profiles-daemon), what's holding it, and the CPU's settings."""
    return power_modes.state()


@app.put("/api/power-mode")
def put_power_mode(request: PowerModeRequest):
    """Choose Power saver, Balanced or Performance. This ends every hold, as in KDE's applet."""
    try:
        return power_modes.set(request.profile)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PowerModeError as e:
        raise HTTPException(status_code=503, detail=str(e))


class ThermalModeRequest(BaseModel):
    profile: str


@app.get("/api/thermal-mode")
def get_thermal_mode():
    """The firmware's thermal mode (the kernel's platform profile), its choices and whether Ctrl
    may change it."""
    return thermal_modes.state()


@app.put("/api/thermal-mode")
def put_thermal_mode(request: ThermalModeRequest):
    """Set the firmware's thermal mode (Quiet, Balanced…), kept for after a restart."""
    try:
        thermal_modes.set(request.profile, remember=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ThermalError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return thermal_modes.state()


class GpuSettingsRequest(BaseModel):
    # Any of: power_cap (W, null: the card's default), performance_level (auto, low, high),
    # power_profile (an index from the card's list, null: the driver's choice), fan
    # ({"mode": "auto"}, {"mode": "static", "percent"} or {"mode": "curve", "curve": [5 %]}),
    # and with overdrive on, core_clock and memory_clock (the highest, MHz) and voltage_offset
    # (mV, 0 or lower); null for the card's own.
    changes: Dict[str, Any]


class GpuConfirmRequest(BaseModel):
    keep: bool


class GpuProfileRequest(BaseModel):
    name: Optional[str] = None


def _gpu_call(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except GpuError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.get("/api/gpu")
def get_gpu():
    """The graphics card through LACT: readings, settings, profiles, and whether a change is
    waiting to be kept."""
    return gpu.state()


@app.post("/api/gpu/settings")
def set_gpu_settings(request: GpuSettingsRequest):
    """Change the card's settings. LACT puts them back after `revert_in` seconds unless they're
    kept with /api/gpu/confirm."""
    return _gpu_call(gpu.set, request.changes)


@app.post("/api/gpu/confirm")
def confirm_gpu_settings(request: GpuConfirmRequest):
    """Keep the change just made, or undo it now."""
    _gpu_call(gpu.confirm, request.keep)
    return gpu.state()


@app.put("/api/gpu/profile")
def set_gpu_profile(request: GpuProfileRequest):
    """Switch LACT's GPU profile (null: its default settings)."""
    _gpu_call(gpu.set_profile, request.name)
    return gpu.state()


@app.post("/api/gpu/profiles")
def create_gpu_profile(request: GpuProfileRequest):
    """Add a GPU profile, starting from the default settings, and switch to it."""
    _gpu_call(gpu.create_profile, request.name)
    return gpu.state()


@app.delete("/api/gpu/profiles/{name}")
def delete_gpu_profile(name: str):
    _gpu_call(gpu.delete_profile, name)
    return gpu.state()


@app.get("/api/app-rules")
def get_app_rules():
    """The app rules, and the one running now or the last that ran."""
    return app_rules.state()


@app.put("/api/app-rules")
def put_app_rules(request: AppRulesRequest):
    """Save the whole list of app rules; they're checked at once, then every few seconds."""
    try:
        return app_rules.put(request.rules)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/app-rules/apps")
def get_app_rule_apps():
    """Programs running now and the installed Steam games, for picking what a rule watches."""
    return app_rules.apps()


@app.get("/api/battery-rules/{serial}")
def get_battery_rule(serial: str):
    """A wireless device's battery saver rule, and whether the saver is on."""
    return _profile_call(battery_rules.get, serial)


@app.put("/api/battery-rules/{serial}")
def put_battery_rule(serial: str, rule: Dict[str, Any]):
    """Save a device's battery saver rule; it's checked at once, then every minute."""
    return _profile_call(battery_rules.put, serial, rule)


@app.post("/api/power")
async def set_power(request: PowerRequest):
    return _device_call(
        "power",
        engine.set_power,
        request.serial,
        request.idle_time,
        request.low_battery_threshold,
    )


@app.post("/api/performance")
async def set_performance(request: PerformanceRequest):
    return _device_call(
        "performance",
        engine.set_performance,
        request.serial,
        request.dpi_x,
        request.dpi_y,
        request.poll_rate,
        request.dpi_stage,
        request.dpi_stages,
    )


REMAP_UNAVAILABLE = "Remapping is unavailable (python-evdev is not installed)"


def _remap_key(remap_id: str) -> str:
    if not REMAP_ENABLED:
        raise HTTPException(status_code=503, detail=REMAP_UNAVAILABLE)
    remap_id = remap_id.lower()
    try:
        input_devices.check_key(remap_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Unknown device: expected a remap_id")
    return remap_id


# Plain (non-async) handlers: FastAPI runs them in a worker thread, so starting a
# remap (which waits for held keys to be released) never blocks other requests.
@app.get("/api/remap")
def get_remapping():
    return remap_manager.overview()


@app.put("/api/remap")
def put_remapping(request: RemapSwitch):
    """The switch for all remapping. Off, every device is let go; its bindings are kept."""
    if not REMAP_ENABLED:
        raise HTTPException(status_code=503, detail=REMAP_UNAVAILABLE)
    try:
        return remap_manager.set_on(request.on)
    except OSError as e:
        logger.error(f"Saving the remapping switch failed: {e}")
        now = "on" if request.on else "off"
        raise HTTPException(
            status_code=500,
            detail=f"Remapping is {now}, but that couldn't be saved for the next start: {e}",
        )


@app.get("/api/remap/{remap_id}")
def get_remap(remap_id: str):
    return remap_manager.state(_remap_key(remap_id))


@app.put("/api/remap/{remap_id}")
def put_remap(remap_id: str, request: RemapUpdate):
    key = _remap_key(remap_id)
    try:
        return remap_manager.update(key, request.enabled, request.bindings, request.sends)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        logger.error(f"Saving remap for {key} failed: {e}")
        raise HTTPException(status_code=500, detail=f"Could not save the remap: {e}")


@app.put("/api/remap/{remap_id}/game-mode")
def put_game_mode(remap_id: str, game_mode: Dict[str, Any]):
    """A keyboard's Game mode: block the Windows key, Alt+Tab and Alt+F4 while you play."""
    key = _remap_key(remap_id)
    try:
        return remap_manager.set_game_mode(key, game_mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        logger.error(f"Saving Game mode for {key} failed: {e}")
        raise HTTPException(status_code=500, detail=f"Could not save Game mode: {e}")


# Listens to the device, without grabbing it or sending it anything, until one of its controls
# is pressed: what it sends can differ from its usual code when the vendor's software stored a
# mapping on the device itself.
@app.post("/api/remap/{remap_id}/detect")
def detect_control(remap_id: str, request: DetectRequest):
    key = _remap_key(remap_id)
    try:
        return remap_manager.detect(key, request.seconds)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except OSError as e:
        logger.error(f"Listening to {key} failed: {e}")
        raise HTTPException(status_code=500, detail=f"Could not listen to the device: {e}")


# Macros are saved here and played only by the remapper, when a control bound to one is
# pressed. There is no route that plays a macro.
@app.get("/api/macros")
def list_macros():
    return {"macros": macro_store.list()}


def _macro_call(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except KeyError:
        raise HTTPException(status_code=404, detail="No such macro")
    except OSError as e:
        logger.error(f"Saving macros failed: {e}")
        raise HTTPException(status_code=500, detail=f"Could not save the macro: {e}")


@app.post("/api/macros")
def create_macro(body: MacroBody):
    return _macro_call(macro_store.create, body.model_dump())


@app.put("/api/macros/{macro_id}")
def update_macro(macro_id: str, body: MacroBody):
    return _macro_call(macro_store.update, macro_id, body.model_dump())


@app.delete("/api/macros/{macro_id}")
def delete_macro(macro_id: str):
    _macro_call(macro_store.delete, macro_id)
    return {"deleted": macro_id}


def _profile_call(fn, *args):
    try:
        return fn(*args)
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except OSError as e:
        logger.error(f"Profile storage failed: {e}")
        raise HTTPException(status_code=500, detail=f"Could not read or write the profile: {e}")


# A profile is captured from the devices as they are now and applied back through the same
# checked setters as the device pages, so the API never takes settings to write as-is.
# Plain handlers: applying bindings may wait for held keys to be released.
@app.get("/api/profiles")
def list_profiles():
    return _profile_call(
        lambda: {"active": profile_store.active(), "profiles": profile_store.list()}
    )


@app.get("/api/profiles/{name}")
def get_profile(name: str):
    profile = _profile_call(profile_store.get, name)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


@app.post("/api/profiles")
def save_profile(body: ProfileCreate):
    return _profile_call(profile_manager.capture, body.name, body.devices, body.replace, body.sound)


@app.post("/api/profiles/{name}/apply")
def apply_profile(name: str):
    return _profile_call(profile_manager.apply, name)


@app.delete("/api/profiles/{name}")
def delete_profile(name: str):
    if not _profile_call(profile_store.delete, name):
        raise HTTPException(status_code=404, detail="Profile not found")
    return {"deleted": name}


# The built UI (`npm run build`), served from the same address as the API so one process runs
# the whole app. Registered last: every /api and /ws route above takes precedence.
FRONTEND_DIST = Path(
    os.environ.get(
        "RAZERCTRL_FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"
    )
).resolve()

if (FRONTEND_DIST / "index.html").is_file():
    if (FRONTEND_DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str):
        if path.startswith(("api/", "ws/")):
            raise HTTPException(status_code=404, detail="Not found")
        file = (FRONTEND_DIST / path).resolve()
        if path and file.is_file() and file.is_relative_to(FRONTEND_DIST):
            return FileResponse(file)
        # Any other path is a page of the single-page app.
        return FileResponse(FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})

    logger.info("Serving the UI from %s", FRONTEND_DIST)
else:
    logger.info("No built UI at %s - run `npm run build` to serve it from here", FRONTEND_DIST)
