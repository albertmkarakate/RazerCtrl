import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Dict, Optional

from . import input_devices, system_check
from .openrazer_stub import OpenRazerService as MockOpenRazerService
from .remapper import RemapManager

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

FORCE_MOCK = os.environ.get("RAZERCTRL_MOCK", "").lower() in ("1", "true", "yes")
try:
    if FORCE_MOCK:
        raise ImportError("RAZERCTRL_MOCK is set")
    from .openrazer_service import OpenRazerService
except Exception as e:
    logger.warning(
        "OpenRazer unavailable (%s) - using MOCK devices. Hardware will NOT be changed.", e
    )
    OpenRazerService = MockOpenRazerService

try:
    from .profile_store import ProfileStore
except Exception:
    from .openrazer_stub import ProfileStore

try:
    from .macro_recorder import MacroRecorder
except Exception:
    from .openrazer_stub import MacroRecorder

# Remapping changes what real keyboards and mice send, so it is off in forced mock mode.
REMAP_ENABLED = not FORCE_MOCK and input_devices.available()
remap_manager = RemapManager()


@asynccontextmanager
async def lifespan(_app):
    if REMAP_ENABLED:
        remap_manager.start()
    yield
    remap_manager.shutdown()


app = FastAPI(title="RazerCtrl API", lifespan=lifespan)

# Only pages served from this machine may call the API: it can remap the keyboard.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?",
    allow_methods=["*"],
    allow_headers=["*"],
)

try:
    razer_service = OpenRazerService()
except Exception as e:
    logger.warning("Could not start OpenRazer service (%s) - using MOCK devices.", e)
    razer_service = MockOpenRazerService()

BACKEND_MODE = "mock" if isinstance(razer_service, MockOpenRazerService) else "openrazer"
logger.info("Device backend: %s", BACKEND_MODE)

profile_store = ProfileStore()
macro_recorder: Optional[MacroRecorder] = None
macro_recording_task: Optional[asyncio.Task] = None


class LightingRequest(BaseModel):
    serial: str
    zone: str = "matrix"
    effect: str
    colour_hex: str = "#00ff41"
    speed: int = 2
    direction: str = "right"


class PerformanceRequest(BaseModel):
    serial: str
    dpi_x: Optional[int] = None
    dpi_y: Optional[int] = None
    poll_rate: Optional[int] = None
    dpi_stage: Optional[int] = None


class BrightnessRequest(BaseModel):
    serial: str
    brightness: int


class RemapUpdate(BaseModel):
    enabled: bool
    bindings: Dict[str, str]


class ProfileRequest(BaseModel):
    name: str
    data: dict


@app.get("/api/health")
async def health():
    daemon = razer_service.check_daemon()
    return {"status": "ok", "mode": BACKEND_MODE, "daemon": daemon}


@app.get("/api/system/checks")
def system_checks():
    """Is this machine set up for RazerCtrl? Each check comes with a fix. (Runs in a thread.)"""
    running = BACKEND_MODE == "openrazer" and bool(razer_service.check_daemon())
    version = None
    if running:
        try:
            version = razer_service.manager.daemon_version
        except Exception:
            pass
    return {"checks": system_check.run_checks(BACKEND_MODE, FORCE_MOCK, running, version)}


@app.get("/set_color/{color_name}")
async def set_color_simple(color_name: str):
    colors = {
        "green": "#00ff41",
        "red": "#ff0000",
        "blue": "#0000ff",
        "white": "#ffffff",
        "off": "#000000",
    }
    hex_color = colors.get(color_name.lower(), "#00ff41")

    devices = razer_service.get_devices()
    results = []
    for dev in devices:
        try:
            res = razer_service.set_lighting(dev["id"], "matrix", "static", hex_color, 2, "right")
        except Exception as e:
            logger.warning(f"set_color failed for {dev['name']}: {e}")
            res = False
        results.append({"device": dev["name"], "success": res})

    return {"status": "success", "color": color_name, "results": results}


def _input_devices():
    """Connected non-Razer devices the app knows (none in forced mock mode)."""
    if FORCE_MOCK:
        return []
    try:
        return input_devices.list_devices()
    except Exception as e:
        logger.warning(f"Input device scan failed: {e}")
        return []


@app.get("/api/devices")
async def get_devices():
    try:
        devices = razer_service.get_devices()
    except RuntimeError as e:
        logger.warning(f"Device fetch failed: {e}")
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.error(f"Unexpected error fetching devices: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

    present = input_devices.present_ids() if REMAP_ENABLED and BACKEND_MODE != "mock" else {}
    for dev in devices:
        try:
            ids = input_devices.parse_vid_pid(dev.get("vid_pid") or "")
        except ValueError:
            ids = None
        dev["capabilities"]["has_remap"] = ids in present
        dev["remap_id"] = dev.get("vid_pid")
    extra = _input_devices()
    for dev in extra:
        dev["capabilities"]["has_remap"] = REMAP_ENABLED
    return devices + extra


@app.get("/api/device/{serial}")
async def get_device(serial: str):
    try:
        if serial.startswith("input:"):
            state = None if FORCE_MOCK else input_devices.get_device_state(serial)
        else:
            state = razer_service.get_device_state(serial)
        if not state:
            raise HTTPException(status_code=404, detail="Device not found")
        return state
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching device {serial}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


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
        razer_service.set_lighting,
        request.serial,
        request.zone,
        request.effect,
        request.colour_hex,
        request.speed,
        request.direction,
    )


@app.post("/api/brightness")
async def set_brightness(request: BrightnessRequest):
    return _device_call(
        "brightness", razer_service.set_brightness, request.serial, request.brightness
    )


@app.post("/api/performance")
async def set_performance(request: PerformanceRequest):
    return _device_call(
        "performance",
        razer_service.set_performance,
        request.serial,
        request.dpi_x,
        request.dpi_y,
        request.poll_rate,
        request.dpi_stage,
    )


def _remap_key(remap_id: str) -> str:
    if not REMAP_ENABLED:
        raise HTTPException(
            status_code=503,
            detail="Remapping is unavailable (mock mode, or python-evdev is not installed)",
        )
    remap_id = remap_id.lower()
    try:
        input_devices.check_key(remap_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Unknown device: expected a remap_id")
    return remap_id


# Plain (non-async) handlers: FastAPI runs them in a worker thread, so starting a
# remap (which waits for held keys to be released) never blocks other requests.
@app.get("/api/remap/{remap_id}")
def get_remap(remap_id: str):
    return remap_manager.state(_remap_key(remap_id))


@app.put("/api/remap/{remap_id}")
def put_remap(remap_id: str, request: RemapUpdate):
    key = _remap_key(remap_id)
    try:
        return remap_manager.update(key, request.enabled, request.bindings)
    except OSError as e:
        logger.error(f"Saving remap for {key} failed: {e}")
        raise HTTPException(status_code=500, detail=f"Could not save the remap: {e}")


@app.get("/api/profiles")
async def list_profiles():
    try:
        return profile_store.list_profiles()
    except Exception as e:
        logger.error(f"Error listing profiles: {e}")
        raise HTTPException(status_code=500, detail="Failed to list profiles")


@app.get("/api/profiles/{name}")
async def get_profile(name: str):
    try:
        profile = profile_store.get_profile(name)
        if not profile:
            raise HTTPException(status_code=404, detail="Profile not found")
        return profile
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching profile {name}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/api/profiles")
async def save_profile(request: ProfileRequest):
    try:
        profile_store.save_profile(request.name, request.data)
        return {"status": "success"}
    except Exception as e:
        logger.error(f"Error saving profile: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@app.delete("/api/profiles/{name}")
async def delete_profile(name: str):
    try:
        if profile_store.delete_profile(name):
            return {"status": "success"}
        raise HTTPException(status_code=404, detail="Profile not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting profile: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@app.websocket("/ws/macro-record")
async def websocket_macro_record(websocket: WebSocket):
    global macro_recorder, macro_recording_task

    await websocket.accept()
    device_path = "/dev/input/event0"
    macro_recorder = MacroRecorder(device_path)
    recorded_events = []

    try:
        macro_recording_task = asyncio.create_task(macro_recorder.record())

        while True:
            try:
                data = await asyncio.wait_for(websocket.receive_json(), timeout=1.0)
                if data.get("command") == "stop":
                    macro_recorder.stop()
                    try:
                        recorded_events = await asyncio.wait_for(macro_recording_task, timeout=2.0)
                    except asyncio.TimeoutError:
                        macro_recording_task.cancel()
                        recorded_events = macro_recorder.events
                    await websocket.send_json({"status": "finished", "events": recorded_events})
                    break
                elif data.get("command") == "status":
                    await websocket.send_json(
                        {"status": "recording", "event_count": len(macro_recorder.events)}
                    )
            except asyncio.TimeoutError:
                continue
            except WebSocketDisconnect:
                break

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error(f"Macro recording error: {e}")
        try:
            await websocket.send_json({"status": "error", "detail": str(e)})
        except Exception:
            pass
    finally:
        if macro_recorder:
            macro_recorder.stop()
        if macro_recording_task and not macro_recording_task.done():
            macro_recording_task.cancel()
            try:
                await macro_recording_task
            except (asyncio.CancelledError, Exception):
                pass
        macro_recorder = None
        macro_recording_task = None
        try:
            await websocket.close()
        except Exception:
            pass


@app.get("/api/macro/playback")
async def play_macro(device_path: str = "/dev/input/event0"):
    try:
        from evdev import InputDevice

        device = InputDevice(device_path)
        for event_data in macro_recorder.events if macro_recorder else []:
            device.write(event_data["type"], event_data["code"], event_data["value"])
            device.syn()
        return {
            "status": "success",
            "events_played": len(macro_recorder.events) if macro_recorder else 0,
        }
    except Exception as e:
        logger.error(f"Error playing macro: {e}")
        raise HTTPException(status_code=500, detail=str(e))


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
