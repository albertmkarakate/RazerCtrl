#!/usr/bin/env python3
import os
import sys

import uvicorn

# Add backend directory to path so 'src' package is importable
backend_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, backend_dir)

if __name__ == "__main__":
    uvicorn.run(
        "src.main:app",
        host=os.environ.get("RAZERCTRL_HOST", "127.0.0.1"),
        port=8000,
        reload=True,
        reload_dirs=[backend_dir],
    )
