"""Shared setup. The tests never touch your settings, sound or devices:

- mock devices and a throwaway config folder are set before any backend module is imported;
- the remapper tests make their own fake devices with uinput, and only send keys desktops ignore
  (KEY_MACRO*), so running them on a desktop doesn't type anything.
"""

import os
import tempfile

import pytest

os.environ["RAZERCTRL_MOCK"] = "1"
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="razerctrl-tests-")


@pytest.fixture
def razer(tmp_path, monkeypatch):
    """The OpenRazer service, loaded with stand-ins for OpenRazer and D-Bus, and the fake daemon
    behind it: (service, daemon). Nothing reaches a real device."""
    from backend.tests.fake_openrazer import load_service

    yield from load_service(tmp_path, monkeypatch)
