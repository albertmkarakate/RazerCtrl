"""Starlette's test client for the app, or a skip where it can't run, and swapping its drivers."""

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


def use_driver(monkeypatch, driver, real_inputs=False):
    """Make the app's engine use `driver` in place of its own one of the same kind.
    real_inputs: list input devices too (patch input_devices.list_devices with made-up ones)."""
    from backend.src import main

    others = [driver if d.id == driver.id else d for d in main.engine.others]
    assert driver in others
    monkeypatch.setattr(main.engine, "others", others)
    if real_inputs:
        monkeypatch.setattr(main.engine, "mock", False)
