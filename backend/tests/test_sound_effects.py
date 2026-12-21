"""The app's own sound effects and output quality, against stand-ins for systemctl, pactl,
pw-cli, pw-metadata and journalctl that only note what they're asked. No real sound changes."""

import json
import re
import struct
import subprocess
from pathlib import Path

import pytest

from backend.src import sound_effects as se
from backend.src.sound_effects import (
    SOUND_NODE,
    SURROUND_NODE,
    EffectsError,
    SoundEffects,
    curve_peak,
    parse_correction,
    wav_info,
)
from backend.src.sound_quality import FakeQuality, SoundQuality, parse_spec, parse_stream

DAC = "alsa_output.usb-dac"
HDMI = "alsa_output.pci-hdmi"


def wav(channels, rate=48000, fmt=3, frames=4, extensible=False, seed=0):
    bits = 32 if fmt == 3 else 16
    block = channels * bits // 8
    if extensible:
        fmt_body = struct.pack("<HHIIHH", 0xFFFE, channels, rate, rate * block, block, bits)
        fmt_body += struct.pack("<HHI", 22, bits, 0) + struct.pack("<H", fmt) + b"\0" * 14
    else:
        fmt_body = struct.pack("<HHIIHH", fmt, channels, rate, rate * block, block, bits)
    data = bytes((seed + i) % 251 for i in range(frames * block))
    chunks = b"fmt " + struct.pack("<I", len(fmt_body)) + fmt_body
    chunks += b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks


class FakeDesktop:
    """Answers like a desktop with PipeWire and systemd. Starting the effects' service reads the
    chain it was given and makes its outputs appear."""

    def __init__(self, conf):
        self.conf = conf
        self.calls = []
        self.sinks = [DAC, HDMI]
        self.default = DAC
        self.active = set()
        self.enabled = set()
        self.units = {}
        self.params = {}
        self.start_fails = False
        self.live_fails = False

    def names(self):
        return [c[0] for c in self.calls]

    def commands(self, name):
        return [c[1:] for c in self.calls if c[0] == name]

    def __call__(self, cmd, **kwargs):
        name, args = Path(cmd[0]).name, list(cmd[1:])
        self.calls.append([name, *args])
        out, err, rc = "", "", 0
        if name == "systemctl":
            assert args[0] == "--user"
            verb, unit = args[1], args[-1]
            if verb == "is-active":
                out, rc = ("active", 0) if unit in self.active else ("inactive", 3)
            elif verb == "enable":
                self.enabled.add(unit)
            elif verb == "restart":
                self.active.add(unit)
                self._stop_effects()
                if unit == se.SERVICE and not self.start_fails:
                    text = Path(self.conf).read_text()
                    for node in (SURROUND_NODE, SOUND_NODE):
                        if f'"node.name": "{node}"' in text:
                            self.sinks.append(node)
            elif verb == "disable":
                self.enabled.discard(unit)
                if "--now" in args:
                    self.active.discard(unit)
                    if unit == se.SERVICE:
                        self._stop_effects()
            elif verb == "cat":
                out = self.units.get(unit, "")
        elif name == "pactl":
            if args[:2] == ["list", "short"]:
                out = "\n".join(
                    f"{i}\t{n}\tPipeWire\tfloat32le 2ch 48000Hz\tSUSPENDED"
                    for i, n in enumerate(self.sinks)
                )
            elif args[0] == "get-default-sink":
                out = self.default
            elif args[0] == "set-default-sink":
                self.default = args[1]
        elif name == "pw-cli":
            if self.live_fails or SOUND_NODE not in self.sinks:
                rc, err = 1, 'Error: "unknown object razerctrl.sound"'
            else:
                for key, value in re.findall(r'"([^"]+)" ([-\d.e]+)', args[3]):
                    self.params[key] = float(value)
        elif name == "journalctl":
            out = "failed to open file: hrir.wav\nmodule load failed\n"
        return subprocess.CompletedProcess(cmd, rc, out, err)

    def _stop_effects(self):
        self.sinks = [s for s in self.sinks if s not in (SURROUND_NODE, SOUND_NODE)]
        if self.default in (SURROUND_NODE, SOUND_NODE):
            self.default = "auto_null"


@pytest.fixture
def make(tmp_path):
    decky = tmp_path / "decky"
    pipewire = tmp_path / "pipewire"
    decky.mkdir()
    pipewire.mkdir()
    (decky / "Razer Surround.wav").write_bytes(wav(7, seed=1))
    (decky / "Aureal Vortex 2.wav").write_bytes(wav(14, fmt=1, seed=2))
    (decky / "Stereo.wav").write_bytes(wav(2))  # not an impulse file for surround
    # PipeWire's hrir.wav is a copy of the Aureal one: picked before, so it's the default.
    (pipewire / "hrir.wav").write_bytes(wav(14, fmt=1, seed=2))

    def make(**kwargs):
        desktop = FakeDesktop(tmp_path / "fx" / "effects.conf")
        fx = SoundEffects(
            folder=tmp_path / "fx",
            units=tmp_path / "units",
            run=desktop,
            which=lambda name: f"/usr/bin/{name}",
            sources=[decky, pipewire],
            sleep=lambda s: None,
            pipewire_hrir=pipewire / "hrir.wav",
            **kwargs,
        )
        return fx, desktop

    return make


def graph(conf_text, node):
    """The filter graph of one of the chain's outputs, from the config the service runs."""
    modules = json.loads(conf_text.split("context.modules = ", 1)[1])
    for m in modules:
        if m["name"] == "libpipewire-module-filter-chain":
            if m["args"]["capture.props"]["node.name"] == node:
                return m["args"]
    return None


def check_graph(args):
    """Every link, input and output names a node in the graph, and no name is used twice."""
    g = args["filter.graph"]
    names = [n["name"] for n in g["nodes"]]
    assert len(names) == len(set(names))
    for port in [p for link in g["links"] for p in link.values()] + g["inputs"] + g["outputs"]:
        assert port.split(":")[0] in names, port
    return {n["name"]: n for n in g["nodes"]}


def test_wav_files():
    assert wav_info(wav(14)) == {"channels": 14, "rate": 48000, "bits": 32}
    assert wav_info(wav(7, fmt=1))["bits"] == 16
    assert wav_info(wav(14, extensible=True))["channels"] == 14
    for bad, why in (
        (b"not a wav", "isn't a WAV"),
        (wav(2), "14 or 7 channels"),
        (wav(14, fmt=2), "PCM or 32-bit float"),
        (wav(14, frames=0), "no sound"),
        (wav(14, rate=1000), "sample rate"),
    ):
        with pytest.raises(ValueError, match=why):
            wav_info(bad)


AUTOEQ = """Preamp: -6.4 dB
Filter 1: ON LSC Fc 105 Hz Gain 7.0 dB Q 0.70
Filter 2: ON PK Fc 2450 Hz Gain -3.1 dB Q 1.92
Filter 3: OFF PK Fc 4000 Hz Gain 9.9 dB Q 2.00
Filter 4: ON HSC Fc 10000 Hz Gain 2.4 dB Q 0.70
Filter: ON LP Fc 20000 Hz
"""


def band(freq, gain):
    return {"type": "peaking", "freq": freq, "gain": gain, "q": se.BAND_Q}


def test_the_curves_highest_point():
    assert curve_peak([]) == 0.0
    assert curve_peak([band(1000, 6)]) == pytest.approx(6.0, abs=0.01)
    # Boosts an octave apart overlap: together they rise above either one.
    assert curve_peak([band(62, 5), band(125, 4)]) == pytest.approx(5.75, abs=0.01)
    # Measured on PipeWire: Bass boost puts 62 Hz 7.0 dB above 1 kHz.
    bass = [band(f, g) for f, g in zip(se.BANDS, se.PRESETS["bass"][1]) if g]
    assert curve_peak(bass) == pytest.approx(7.14, abs=0.01)
    # A cut doesn't need headroom; shelves top out at their gain.
    assert curve_peak([band(1000, -6)]) == pytest.approx(0.0, abs=0.01)
    shelf = {"type": "lowshelf", "freq": 105, "gain": 7, "q": 0.7}
    assert curve_peak([shelf]) == pytest.approx(7.0, abs=0.05)
    assert curve_peak([{"type": "lowpass", "freq": 20000, "gain": 0, "q": 0.707}]) <= 0.01


def test_headphone_correction_files():
    c = parse_correction(AUTOEQ, " My headphones ")
    assert c["name"] == "My headphones" and c["preamp"] == -6.4
    assert [(f["type"], f["freq"], f["gain"]) for f in c["filters"]] == [
        ("lowshelf", 105, 7.0),
        ("peaking", 2450, -3.1),
        ("highshelf", 10000, 2.4),
        ("lowpass", 20000, 0.0),
    ]
    assert c["filters"][3]["q"] == 0.707  # a filter without Q gets the usual one
    for bad, why in (
        ("GraphicEQ: 20 -1; 21 -1", "GraphicEQ"),
        ("Preamp: -3 dB", "No filters"),
        ("Filter 1: ON BP Fc 100 Hz Gain 1 dB Q 1", "isn't supported"),
        ("Filter 1: ON PK Fc 5 Hz Gain 1 dB Q 1", "out of range"),
        ("\n".join(f"Filter {i}: ON PK Fc 100 Hz Gain 1 dB Q 1" for i in range(21)), "Up to 20"),
    ):
        with pytest.raises(ValueError, match=why):
            parse_correction(bad, "x")


def test_the_equalizer_goes_in_front_of_your_output(make):
    fx, desktop = make()
    state = fx.state()
    assert state["available"] and state["running"] is False
    assert [p["name"] for p in state["presets"]][:3] == ["Flat", "Bass boost", "Treble boost"]

    state = fx.change(eq={"enabled": True, "preset": "bass"})
    assert state["running"] and state["eq"]["preset"] == "bass" and state["error"] is None
    # The curve's highest point, so nothing clips: the 31, 62 and 125 Hz boosts add up.
    assert state["headroom"] == -7.1
    assert state["output"] == DAC
    # Its own service, started now and with PipeWire from now on.
    unit = fx.unit_path.read_text()
    assert f'ExecStart="/usr/bin/pipewire" -c "{fx.conf_path}"' in unit
    assert "WantedBy=pipewire.service" in unit and "BindsTo=pipewire.service" in unit
    assert ["--user", "enable", se.SERVICE] in desktop.commands("systemctl")
    assert ["--user", "restart", se.SERVICE] in desktop.commands("systemctl")
    # Every app goes through it: it's the default output, and it plays into the DAC.
    assert desktop.default == SOUND_NODE and fx.settings["previous_default"] == DAC
    args = graph(fx.conf_path.read_text(), SOUND_NODE)
    assert args["playback.props"]["target.object"] == DAC
    assert args["node.description"] == "Ctrl Sound"
    nodes = check_graph(args)
    assert nodes["eqL_1"]["control"] == {"Freq": 31.0, "Q": 1.41, "Gain": 6.0}
    assert nodes["eqR_10"]["control"]["Freq"] == 16000.0
    assert nodes["preampL"]["control"] == {"Gain 1": 0.441570}
    assert graph(fx.conf_path.read_text(), SURROUND_NODE) is None


def test_bands_change_live(make):
    fx, desktop = make()
    fx.change(eq={"enabled": True})
    restarts = desktop.commands("systemctl").count(["--user", "restart", se.SERVICE])
    gains = [0, 0, 4, 0, 0, 0, 0, 0, 0, -2]
    state = fx.change(eq={"gains": gains})
    assert state["eq"]["gains"] == gains and state["eq"]["preset"] is None
    assert desktop.params["eqL_3:Gain"] == 4.0 and desktop.params["eqR_10:Gain"] == -2.0
    assert desktop.params["preampR:Gain 1"] == pytest.approx(10 ** (-4 / 20), abs=1e-5)
    assert desktop.commands("systemctl").count(["--user", "restart", se.SERVICE]) == restarts
    # The chain on disk has them too, for the next start.
    assert check_graph(graph(fx.conf_path.read_text(), SOUND_NODE))["eqL_3"]["control"]["Gain"] == 4
    # Gains that are a preset's are named after it.
    assert fx.change(eq={"gains": list(se.PRESETS["voice"][1])})["eq"]["preset"] == "voice"
    # If the running chain can't be reached, it starts again.
    desktop.live_fails = True
    fx.change(eq={"gains": [1] * 10})
    assert desktop.commands("systemctl").count(["--user", "restart", se.SERVICE]) == restarts + 1
    with pytest.raises(ValueError, match="between -12 and 12"):
        fx.change(eq={"gains": [13] + [0] * 9})
    with pytest.raises(ValueError, match="10 bands"):
        fx.change(eq={"gains": [0, 0]})
    with pytest.raises(LookupError):
        fx.change(eq={"preset": "nope"})


def test_surround_on_headphones(make):
    fx, desktop = make()
    state = fx.state()
    # The plugin's impulse files, without the copy or the stereo file.
    assert [(h["name"], h["channels"]) for h in state["hrirs"]] == [
        ("Aureal Vortex 2", 14),
        ("Razer Surround", 7),
    ]
    # The one PipeWire's hrir.wav is a copy of, as it was picked before.
    assert state["surround"]["hrir"].endswith("Aureal Vortex 2.wav")

    state = fx.change(surround={"enabled": True})
    # The app keeps its own copy, so surround doesn't depend on the plugin's folder.
    assert state["surround"]["hrir"] == "Aureal Vortex 2.wav"
    assert (fx.hrir_dir / "Aureal Vortex 2.wav").exists()
    assert [h["name"] for h in state["hrirs"]] == ["Aureal Vortex 2", "Razer Surround"]
    args = graph(fx.conf_path.read_text(), SURROUND_NODE)
    assert args["capture.props"]["audio.channels"] == 8
    assert args["playback.props"]["target.object"] == DAC  # straight to the DAC
    nodes = check_graph(args)
    assert nodes["convFR_R"]["config"] == {
        "filename": str(fx.hrir_dir / "Aureal Vortex 2.wav"),
        "channel": 7,
    }
    assert nodes["convLFE_L"]["config"]["channel"] == 6
    assert len([n for n in nodes if n.startswith("conv")]) == 16
    # Surround alone is picked per app: the default output stays.
    assert desktop.default == DAC

    # A 7-channel file mirrors the left side's impulses for the right.
    razer = next(h["id"] for h in state["hrirs"] if h["name"] == "Razer Surround")
    fx.change(surround={"hrir": razer})
    nodes = check_graph(graph(fx.conf_path.read_text(), SURROUND_NODE))
    assert nodes["convFR_R"]["config"]["channel"] == 0
    assert nodes["convFR_L"]["config"]["channel"] == 1
    assert nodes["convFC_R"]["config"]["channel"] == 6

    # With the equalizer on too, surround plays into it.
    fx.change(eq={"enabled": True}, crossfeed={"enabled": True})
    text = fx.conf_path.read_text()
    assert graph(text, SURROUND_NODE)["playback.props"]["target.object"] == SOUND_NODE
    nodes = check_graph(graph(text, SOUND_NODE))
    assert nodes["xdelayL"]["control"] == {"Delay (s)": 0.0003}
    assert nodes["xmixL"]["control"] == {"Gain 1": 0.769231, "Gain 2": 0.230769}
    with pytest.raises(ValueError, match="isn't there"):
        fx.change(surround={"hrir": "missing.wav"})


def test_crossfeed_alone_and_correction(make):
    fx, desktop = make()
    fx.change(crossfeed={"enabled": True, "strength": "strong"})
    nodes = check_graph(graph(fx.conf_path.read_text(), SOUND_NODE))
    assert not any(n.startswith("eq") for n in nodes)
    assert nodes["preampL"]["control"] == {"Gain 1": 1.0}
    with pytest.raises(ValueError, match="light, medium or strong"):
        fx.change(crossfeed={"strength": "huge"})

    fx.change(eq={"enabled": True, "gains": [2] + [0] * 9})
    state = fx.set_correction(AUTOEQ, "My headphones")
    assert state["correction"]["name"] == "My headphones"
    # The correction's +7 dB bass shelf and the 2 dB boost at 31 Hz, together.
    assert state["headroom"] == -8.9
    nodes = check_graph(graph(fx.conf_path.read_text(), SOUND_NODE))
    assert nodes["corrL_1"]["label"] == "bq_lowshelf"
    assert nodes["corrR_2"]["control"] == {"Freq": 2450.0, "Q": 1.92, "Gain": -3.1}
    assert fx.clear_correction()["correction"] is None
    assert "corrL_1" not in check_graph(graph(fx.conf_path.read_text(), SOUND_NODE))


def test_turning_effects_off_puts_the_default_back(make):
    fx, desktop = make()
    fx.change(eq={"enabled": True})
    assert desktop.default == SOUND_NODE
    state = fx.change(eq={"enabled": False})
    assert ["--user", "disable", "--now", se.SERVICE] in desktop.commands("systemctl")
    assert desktop.default == DAC and state["running"] is False
    # With surround staying on, the default goes back before the chain restarts without it.
    fx.change(eq={"enabled": True}, surround={"enabled": True})
    assert desktop.default == SOUND_NODE
    fx.change(eq={"enabled": False})
    assert desktop.default == DAC and SURROUND_NODE in desktop.sinks


def test_the_output_the_effects_play_through(make):
    fx, desktop = make()
    with pytest.raises(ValueError, match="their own outputs"):
        fx.change(output=SOUND_NODE)
    fx.change(output=HDMI)
    fx.change(eq={"enabled": True})
    assert graph(fx.conf_path.read_text(), SOUND_NODE)["playback.props"]["target.object"] == HDMI
    # Switching moves the chain over.
    fx.change(output=DAC)
    assert graph(fx.conf_path.read_text(), SOUND_NODE)["playback.props"]["target.object"] == DAC
    # Picked for you: the default output, or the one before Ctrl Sound took over.
    fx2, desktop2 = make()
    desktop2.default = SOUND_NODE
    fx2.settings["output"], fx2.settings["previous_default"] = None, HDMI
    fx2.change(eq={"enabled": True})
    assert fx2.settings["output"] == HDMI


def test_effects_that_dont_start(make):
    fx, desktop = make()
    desktop.start_fails = True
    with pytest.raises(EffectsError, match="didn't start: module load failed"):
        fx.change(eq={"enabled": True})
    # Not left restarting at every login; the choice stays, with the reason.
    assert ["--user", "disable", "--now", se.SERVICE] in desktop.commands("systemctl")
    state = fx.state()
    assert state["eq"]["enabled"] and not state["running"]
    assert "didn't start" in state["error"]
    desktop.start_fails = False
    assert fx.change(eq={"enabled": True})["error"] is None


def test_presets_of_your_own(make):
    fx, _ = make()
    fx.change(eq={"gains": [1, 2, 3, 0, 0, 0, 0, 0, 0, 0]})
    state = fx.save_preset("Late night")
    assert state["eq"]["preset"] == "Late night"
    mine = [p for p in state["presets"] if not p["builtin"]]
    assert mine == [
        {
            "id": "Late night",
            "name": "Late night",
            "gains": [1, 2, 3, 0, 0, 0, 0, 0, 0, 0],
            "builtin": False,
        }
    ]
    for bad in ("Bass boost", "", "a/b"):
        with pytest.raises(ValueError):
            fx.save_preset(bad)
    assert fx.delete_preset("Late night")["eq"]["preset"] is None
    with pytest.raises(LookupError):
        fx.delete_preset("Late night")


def test_settings_are_kept(make, tmp_path):
    fx, _ = make()
    fx.change(eq={"enabled": True, "preset": "movie"}, crossfeed={"strength": "light"})
    fx.save_preset("Mine")
    again, _ = make()
    assert again.settings["eq"]["preset"] == "Mine"
    assert again.settings["eq"]["enabled"] and again.settings["crossfeed"]["strength"] == "light"
    assert again.settings["presets"]["Mine"] == list(map(float, se.PRESETS["movie"][1]))
    fx.settings_path.write_text('{"eq": {"gains": [99]}}')
    assert make()[0].settings == se._defaults()
    fx.settings_path.write_text("not json")
    assert make()[0].settings == se._defaults()


def test_another_surround_effect(make, tmp_path):
    fx, desktop = make()
    script = tmp_path / "service.sh"
    script.write_text(
        'args=\'{ "config": { "filename": "/home/deck/.config/pipewire/hrir.wav" } }\''
    )
    desktop.active.add("virtual-surround-sound.service")
    desktop.units["virtual-surround-sound.service"] = f"[Service]\nExecStart={script} run\n"
    others = fx.state()["others"]
    assert others == [
        {
            "id": "virtual-surround-sound.service",
            "name": "Decky's Virtual Surround Sound",
            "problem": "Its sound file, /home/deck/.config/pipewire/hrir.wav, doesn't exist on "
            "this computer.",
        }
    ]
    assert fx.turn_off_other("virtual-surround-sound.service")["others"] == []
    # Its script exits with 143 when stopped; it isn't left listed as failed.
    assert ["--user", "reset-failed", "virtual-surround-sound.service"] in desktop.commands(
        "systemctl"
    )
    with pytest.raises(LookupError):
        fx.turn_off_other("pipewire.service")


def test_without_pipewire(make):
    fx, _ = make()
    fx._which = lambda name: None if name == "pw-cli" else f"/usr/bin/{name}"
    state = fx.state()
    assert not state["available"] and "pw-cli isn't installed" in state["problem"]
    with pytest.raises(EffectsError):
        fx.change(eq={"enabled": True})


def test_adding_an_impulse_file(make):
    fx, _ = make()
    state = fx.add_hrir("../My HRIR.wav", wav(14))
    assert (fx.hrir_dir / "My HRIR.wav").exists()
    assert "My HRIR.wav" in [h["id"] for h in state["hrirs"]]
    with pytest.raises(ValueError, match="must be a .wav"):
        fx.add_hrir("x.mp3", wav(14))
    with pytest.raises(ValueError, match="14 or 7 channels"):
        fx.add_hrir("stereo.wav", wav(2))


def test_mock_mode_changes_nothing(tmp_path):
    def refuse(*args, **kwargs):
        raise AssertionError(f"ran {args}")

    fx = SoundEffects(folder=tmp_path / "fx", units=tmp_path / "units", run=refuse, mock=True)
    state = fx.state()
    assert state["mock"] and [h["channels"] for h in state["hrirs"]] == [14, 7]
    state = fx.change(surround={"enabled": True}, eq={"enabled": True, "preset": "voice"})
    assert state["running"] and state["eq"]["preset"] == "voice"
    fx.add_hrir("x.wav", wav(14))
    # In memory only, so the real app never reads mock settings.
    assert not (tmp_path / "fx").exists() and not (tmp_path / "units").exists()


def test_profiles_keep_the_effects(make):
    fx, _ = make()
    fx.change(eq={"enabled": True, "preset": "footsteps"}, surround={"enabled": True})
    saved = fx.snapshot()
    fx.change(eq={"enabled": False, "preset": "flat"}, surround={"enabled": False})
    assert fx.restore(saved) == []
    assert fx.settings["eq"]["enabled"] and fx.settings["eq"]["preset"] == "footsteps"
    assert fx.settings["surround"]["enabled"]
    saved["surround"]["hrir"] = "gone.wav"
    assert fx.restore(saved) == ["its surround file gone.wav isn't there, so it kept yours"]


# ---- output quality ------------------------------------------------------------------------

CONEXANT = """Conexant CONEXANT USB AUDIO at usb-0000:02:00.0-5, full speed : USB Audio

Playback:
  Status: Running
    Interface = 2
  Interface 2
    Altset 1
    Format: S16_LE
    Channels: 2
    Rates: 8000, 48000
    Bits: 16
  Interface 2
    Altset 2
    Format: S24_3LE
    Channels: 2
    Rates: 48000
    Bits: 24

Capture:
  Interface 1
    Altset 1
    Format: S16_LE
    Rates: 16000, 48000
"""
HIFI = """Hi-Fi DAC : USB Audio

Playback:
  Interface 1
    Altset 1
    Format: S32_LE
    Channels: 2
    Rates: 44100 - 192000 (continuous)
"""


def test_reading_what_a_dac_plays():
    formats = parse_stream(CONEXANT)
    assert [(f["format"], f["bits"], f["rates"]) for f in formats] == [
        ("S16_LE", 16, [8000, 48000]),
        ("S24_3LE", 24, [48000]),
    ]
    assert parse_stream(HIFI)[0]["rates"] == [44100, 48000, 88200, 96000, 176400, 192000]
    assert parse_stream("Capture:\n  Interface 1\n") is None
    assert parse_spec("s24le 2ch 48000Hz") == {
        "bits": 24,
        "float": False,
        "channels": 2,
        "rate": 48000,
    }
    assert parse_spec("float32le 8ch 48000Hz")["float"] is True
    assert parse_spec("nonsense") is None


def test_output_quality(tmp_path):
    (tmp_path / "card2").mkdir()
    (tmp_path / "card2" / "stream0").write_text(CONEXANT)
    calls = []
    allowed = {"value": "[ 48000 ]"}

    def run(cmd, **kwargs):
        calls.append(cmd[1:])
        if cmd[1:] == ["-n", "settings"]:
            out = (
                'Found "settings" metadata 31\n'
                "update: id:0 key:'clock.rate' value:'48000' type:''\n"
                f"update: id:0 key:'clock.allowed-rates' value:'{allowed['value']}' type:''\n"
            )
            return subprocess.CompletedProcess(cmd, 0, out, "")
        allowed["value"] = cmd[-1]
        return subprocess.CompletedProcess(cmd, 0, "", "")

    sinks = [
        {
            "name": DAC,
            "description": "Conexant",
            "sample_specification": "s24le 2ch 48000Hz",
            "properties": {
                "device.api": "alsa",
                "alsa.card": "2",
                "alsa.device": "0",
                "device.bus": "usb",
                "alsa.card_name": "CONEXANT USB AUDIO",
            },
        },
        {"name": SOUND_NODE, "sample_specification": "float32le 2ch 48000Hz", "properties": {}},
    ]
    drop_in = tmp_path / "conf.d" / "50-razerctrl-rates.conf"
    q = SoundQuality(
        lambda: sinks, asound=tmp_path, drop_in=drop_in, run=run, which=lambda n: f"/usr/bin/{n}"
    )
    state = q.state()
    assert state["clock"] == {"rate": 48000, "allowed": [48000]} and not state["match"]
    (dac,) = state["outputs"]  # effects aren't hardware
    assert dac["rates"] == [8000, 48000] and dac["bits"] == [16, 24]
    assert dac["music_rates"] == [48000] and dac["now"]["bits"] == 24
    with pytest.raises(ValueError, match="only one"):
        q.set_match(True, dac["music_rates"])

    state = q.set_match(True, [44100, 48000, 96000, 12345])
    assert state["match"] and state["clock"]["allowed"] == [44100, 48000, 96000]
    assert "default.clock.allowed-rates = [ 44100 48000 96000 ]" in drop_in.read_text()
    state = q.set_match(False)
    assert not state["match"] and not drop_in.exists()
    assert calls[-2][-1] == "[ 48000 ]"


def test_mock_quality():
    q = FakeQuality()
    assert not q.state()["match"]
    assert q.set_match(True, [44100, 48000, 96000])["clock"]["allowed"] == [44100, 48000, 96000]
    assert not q.set_match(False)["match"]
