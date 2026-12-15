"""Record what the backend answers in mock mode, for the UI's tests.

Writes frontend/src/test/backend.json.
Runs the backend in-process with its mock devices and a throwaway config folder: no server is
started and no device is touched. Needs the backend's test tools (backend/requirements-dev.txt):

    .venv/bin/python scripts/record_ui_fixture.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["RAZERCTRL_MOCK"] = "1"
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="razerctrl-fixture-")
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from backend.src import main  # noqa: E402

client = TestClient(main.app, base_url="http://localhost:8000")
recorded = {}


def get(path):
    response = client.get("/api" + path)
    recorded[path] = {"status": response.status_code, "body": response.json()}
    return response.json()


PAGES = (
    "/health",
    "/system/checks",
    "/system/info",
    "/system/stats",
    "/audio",
    "/macros",
    "/profiles",
)
for path in PAGES:
    get(path)
for device in get("/devices"):
    get(f"/device/{device['id']}")
    if device["capabilities"].get("has_lighting"):
        get(f"/lighting/{device['id']}")
    if device.get("remap_id"):
        get(f"/remap/{device['remap_id']}")

out = ROOT / "frontend" / "src" / "test" / "backend.json"
out.write_text(json.dumps(recorded, indent=1, sort_keys=True) + "\n")
print(f"Recorded {len(recorded)} responses in {out.relative_to(ROOT)}")
