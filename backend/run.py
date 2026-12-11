#!/usr/bin/env python3
import os
import sys

import uvicorn

# Add backend directory to path so 'src' package is importable
backend_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, backend_dir)

# Reload on code changes while developing; `npm start` and the systemd service turn it off.
RELOAD = os.environ.get("RAZERCTRL_RELOAD", "1").lower() not in ("0", "false", "no")

if __name__ == "__main__":
    uvicorn.run(
        "src.main:app",
        host=os.environ.get("RAZERCTRL_HOST", "127.0.0.1"),
        port=int(os.environ.get("RAZERCTRL_PORT", "8000")),
        reload=RELOAD,
        reload_dirs=[backend_dir] if RELOAD else None,
    )
