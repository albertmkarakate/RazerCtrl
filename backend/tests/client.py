"""Starlette's test client for the app, or a skip where it can't run."""

import pytest


def api_client():
    """A TestClient for the app in mock mode. Skips the test where the test client can't run:
    Starlette 1.2 and later need httpx2 (httpx still works, with a deprecation warning), older
    versions httpx. backend/requirements-dev.txt installs both."""
    try:
        from fastapi.testclient import TestClient
    except (ImportError, RuntimeError) as e:  # Starlette raises RuntimeError without them
        pytest.skip(f"Starlette's test client can't run: {e}")

    from backend.src import main

    return TestClient(main.app, base_url="http://localhost:8000")
