"""Known non-Razer devices are listed under one id whichever way they connect."""

from backend.src import input_devices


def k587_on(monkeypatch, vendor, product, bustype):
    monkeypatch.setattr(input_devices, "evdev", input_devices.evdev or object())
    group = {"paths": ["/dev/input/event90"], "bustype": bustype, "pad": False, "name": "x"}
    monkeypatch.setattr(input_devices, "_groups", lambda: {(vendor, product): group})
    return input_devices.list_devices()


def test_the_k587_on_each_connection(monkeypatch):
    for vendor, product, bustype, connection in (
        (0x3554, 0xFA08, 0x05, "Bluetooth"),
        (0x258A, 0x010C, 0x03, "USB"),
        (0x3554, 0xFA09, 0x03, "2.4 GHz"),  # its receiver: USB, but the keyboard is wireless
    ):
        (device,) = k587_on(monkeypatch, vendor, product, bustype)
        assert device["id"] == "input:redragon-k587-pro" and device["type"] == "keyboard"
        assert device["connection"] == connection
        assert device["vid_pid"] == f"{vendor:04x}:{product:04x}"
