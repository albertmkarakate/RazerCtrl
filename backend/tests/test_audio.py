"""Sound control, with a fake pactl that answers like PipeWire does."""

import json
import subprocess

import pytest

from backend.src import audio as audio_module
from backend.src.audio import NORM, Audio, AudioError, FakeAudio, _scaled


def volume(*percents):
    names = ("front-left", "front-right", "rear-left", "rear-right")
    return {names[i]: {"value": round(NORM * p / 100)} for i, p in enumerate(percents)}


def device(index, name, description, props, vol=(70, 70), **extra):
    return {
        "index": index,
        "name": name,
        "description": description,
        "mute": False,
        "volume": volume(*vol),
        "state": "SUSPENDED",
        "ports": [],
        "active_port": None,
        "properties": props,
        **extra,
    }


def stream(index, target, props, vol=(100, 100), corked=False):
    return {
        "index": index,
        **target,
        "mute": False,
        "volume": volume(*vol),
        "corked": corked,
        "properties": props,
    }


FIREFOX = {"application.name": "Firefox", "media.name": "A video"}
METER = {"application.id": "org.PulseAudio.pavucontrol", "media.name": "Peak detect"}

SERVER = {
    "info": {
        "server_name": "PulseAudio (on PipeWire 1.6.12)",
        "default_sink_name": "alsa_output.usb",
        "default_source_name": "alsa_input.usb",
    },
    "sinks": [
        # A PipeWire filter-chain effect, with its own stream into the headset.
        device(
            42,
            "effect.surround",
            "Virtual Surround",
            {"node.virtual": "true", "node.link-group": "fc-1"},
            vol=(100, 100, 80, 80),
        ),
        device(
            74,
            "alsa_output.usb",
            "USB Headset",
            {"device.api": "alsa", "device.bus": "usb", "device.form_factor": "headset"},
            state="RUNNING",
            ports=[{"name": "out-hp", "description": "Headphones"}],
            active_port="out-hp",
        ),
        device(
            76, "alsa_output.pci", "Built-in Audio", {"device.api": "alsa", "device.bus": "pci"}
        ),
    ],
    "sources": [
        device(
            74, "alsa_output.usb.monitor", "Monitor of USB Headset", {"device.class": "monitor"}
        ),
        device(75, "alsa_input.usb", "USB Headset Microphone", {"device.api": "alsa"}),
    ],
    "sink-inputs": [
        stream(43, {"sink": 74}, {"node.virtual": "true", "node.link-group": "fc-1"}, corked=True),
        stream(90, {"sink": 74}, FIREFOX, (80, 80)),
        stream(91, {"sink": 76}, METER),
    ],
    "source-outputs": [
        stream(95, {"source": 74}, {"application.name": "OBS", "media.name": "Desktop audio"}),
    ],
}


class FakePactl:
    """Answers pactl's JSON queries from SERVER and records every other command."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kwargs):
        args = cmd[1:]
        if args[:2] == ["-f", "json"]:
            what = args[3] if args[2] == "list" else args[2]
            return subprocess.CompletedProcess(cmd, 0, json.dumps(SERVER[what]), "")
        self.calls.append(args)
        return subprocess.CompletedProcess(cmd, 0, "", "")


@pytest.fixture
def pactl(monkeypatch):
    monkeypatch.setattr(audio_module.shutil, "which", lambda name: "/usr/bin/pactl")
    fake = FakePactl()
    return fake, Audio(run=fake)


def test_state(pactl):
    _, audio = pactl
    state = audio.state()
    assert state["available"] and state["server"] == "PipeWire 1.6.12"
    outputs = {o["id"]: o for o in state["outputs"]}
    assert outputs["effect.surround"]["virtual"]
    assert outputs["effect.surround"]["through"] == "alsa_output.usb"
    assert outputs["effect.surround"]["volume"] == 100
    headset = outputs["alsa_output.usb"]
    assert headset["default"] and headset["running"] and headset["port"] == "Headphones"
    assert headset["form"] == "headset" and not headset["virtual"]
    assert [i["id"] for i in state["inputs"]] == ["alsa_input.usb"]  # monitors aren't inputs
    # The effect's own stream and the volume meter aren't apps.
    assert [(p["app"], p["title"], p["device_name"]) for p in state["playback"]] == [
        ("Firefox", "A video", "USB Headset")
    ]
    assert state["recording"][0]["device_name"] == "Monitor of USB Headset"


def test_changes_become_pactl_commands(pactl):
    fake, audio = pactl
    audio.change("output", "effect.surround", volume=50)
    channels = [c["value"] for c in SERVER["sinks"][0]["volume"].values()]
    levels = [str(v) for v in _scaled(channels, 50)]
    assert fake.calls[-1] == ["set-sink-volume", "effect.surround", *levels]
    assert levels[0] == str(NORM // 2) and levels[2] < levels[0]  # balance kept

    audio.change("playback", "90", muted=True, device="alsa_output.pci")
    assert fake.calls[-2:] == [
        ["set-sink-input-mute", "90", "1"],
        ["move-sink-input", "90", "alsa_output.pci"],
    ]
    audio.change("output", "alsa_output.pci", default=True)
    assert fake.calls[-1] == ["set-default-sink", "alsa_output.pci"]
    audio.change("output", "effect.surround", device="alsa_output.pci")
    assert fake.calls[-1] == ["move-sink-input", "43", "alsa_output.pci"]  # its own stream
    audio.change("recording", 95, device="alsa_input.usb")
    assert fake.calls[-1] == ["move-source-output", "95", "alsa_input.usb"]


@pytest.mark.parametrize(
    "args, change, error",
    [
        (("output", "nope"), {"volume": 10}, LookupError),
        (("playback", "999"), {"muted": True}, LookupError),
        (("playback", "abc"), {"muted": True}, LookupError),
        (("speaker", "x"), {}, LookupError),
        (("output", "alsa_output.pci"), {"volume": 151}, ValueError),
        (("output", "alsa_output.pci"), {"device": "alsa_output.usb"}, ValueError),
        (("playback", "90"), {"device": "--help"}, LookupError),
        (("playback", "90"), {"default": True}, ValueError),
        (("input", "alsa_input.usb"), {"device": "x"}, ValueError),
    ],
)
def test_refusals_send_nothing_harmful(pactl, args, change, error):
    fake, audio = pactl
    with pytest.raises(error):
        audio.change(*args, **change)
    assert not any("--help" in call for call in fake.calls)


def done(code, out="", err=""):
    return lambda *a, **k: subprocess.CompletedProcess([], code, out, err)


def timeout(*a, **k):
    raise subprocess.TimeoutExpired("pactl", 3)


@pytest.mark.parametrize(
    "run, words",
    [
        (done(1, err="pactl: invalid option -- 'f'"), "too old"),
        (done(1, err="Connection failure: Connection refused"), "desktop session"),
        (timeout, "didn't answer"),
        (done(0, out="not json"), "couldn't be read"),
    ],
)
def test_sound_server_problems(monkeypatch, run, words):
    monkeypatch.setattr(audio_module.shutil, "which", lambda name: "/usr/bin/pactl")
    with pytest.raises(AudioError, match=words):
        Audio(run=run).state()


def test_no_pactl(monkeypatch):
    monkeypatch.setattr(audio_module.shutil, "which", lambda name: None)
    with pytest.raises(AudioError, match="pulseaudio-utils"):
        Audio().state()


def test_scaled():
    assert _scaled([65536, 32768], 50) == [32768, 16384]
    assert _scaled([0, 0], 40) == [26214, 26214]
    assert _scaled([], 40) == [26214]


def test_mock_mode_audio():
    fake = FakeAudio()
    state = fake.change("output", "mock.speakers", default=True, volume=20)
    outputs = {o["id"]: o for o in state["outputs"]}
    assert outputs["mock.speakers"]["default"] and not outputs["mock.headset"]["default"]
    state = fake.change("playback", 102, device="mock.headset", muted=True)
    spotify = next(p for p in state["playback"] if p["id"] == 102)
    assert spotify["device_name"] == "Razer Kraken V3 Pro" and spotify["muted"]
    with pytest.raises(ValueError):
        fake.change("output", "mock.speakers", device="mock.headset")
    state["outputs"][0]["volume"] = 1
    assert fake.state()["outputs"][0]["volume"] != 1  # callers get a copy
