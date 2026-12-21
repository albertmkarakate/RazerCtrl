"""What each output can play: the formats and sample rates its hardware takes, what it runs at
now, and whether PipeWire may switch rates to match what's playing.

PipeWire runs every output at one rate (48 kHz unless set otherwise) and resamples anything
else to it, in 32-bit float. A DAC that takes more rates can play 44.1 kHz music at 44.1 kHz,
untouched, if PipeWire may switch: its `clock.allowed-rates`. That's set live through the
settings metadata and kept in ~/.config/pipewire/pipewire.conf.d/50-razerctrl-rates.conf.
"""

import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

ASOUND = Path("/proc/asound")
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
DROP_IN = CONFIG_DIR / "pipewire" / "pipewire.conf.d" / "50-razerctrl-rates.conf"
# Rates music comes in; PipeWire switches only between these.
MUSIC_RATES = (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000)
TIMEOUT = 3
SETTING = re.compile(r"key:'([^']+)' value:'([^']*)'")
SPEC = re.compile(r"^([a-z]+?)(\d+)?(?:le|be)?\s+(\d+)ch\s+(\d+)Hz$", re.I)


class QualityError(RuntimeError):
    pass


def _bits(fmt):
    """Bits of a sample format, as PipeWire (s24le, float32le) or ALSA (S24_3LE) names it."""
    m = re.search(r"(\d+)", fmt or "")
    return int(m.group(1)) if m else None


def parse_spec(spec):
    """PipeWire's "s24le 2ch 48000Hz" as its parts."""
    m = SPEC.match((spec or "").strip())
    if not m:
        return None
    kind, bits, channels, rate = m.groups()
    return {
        "bits": int(bits) if bits else None,
        "float": kind.lower().startswith("f"),
        "channels": int(channels),
        "rate": int(rate),
    }


def parse_stream(text):
    """A USB card's playback formats from /proc/asound/cardN/streamM."""
    playback = text.split("Capture:")[0]
    if "Playback:" not in playback:
        return None
    formats = []
    for block in re.split(r"\n\s*Interface \d+\n", playback)[1:]:
        fmt = re.search(r"Format:\s*(\S+)", block)
        rates = re.search(r"Rates:\s*([^\n]+)", block)
        channels = re.search(r"Channels:\s*(\d+)", block)
        if not (fmt and rates):
            continue
        listed = [int(r) for r in re.findall(r"\d+", rates.group(1))]
        # Some cards give a range ("44100 - 96000 (continuous)").
        if "continuous" in rates.group(1) and len(listed) >= 2:
            listed = [r for r in MUSIC_RATES if listed[0] <= r <= listed[-1]]
        formats.append(
            {
                "format": fmt.group(1),
                "bits": _bits(fmt.group(1)),
                "channels": int(channels.group(1)) if channels else None,
                "rates": listed,
            }
        )
    return formats or None


class SoundQuality:
    def __init__(
        self,
        list_sinks,
        asound=ASOUND,
        drop_in=DROP_IN,
        run=subprocess.run,
        which=shutil.which,
    ):
        self.list_sinks = list_sinks
        self.asound = Path(asound)
        self.drop_in = Path(drop_in)
        self._run = run
        self._which = which

    def _call(self, *args):
        exe = self._which(args[0])
        if not exe:
            raise QualityError(f"{args[0]} isn't installed")
        try:
            done = self._run([exe, *args[1:]], capture_output=True, text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise QualityError(f"{args[0]} didn't answer") from None
        if done.returncode != 0:
            lines = (done.stderr or done.stdout or "").strip().splitlines()
            raise QualityError(lines[-1] if lines else f"{args[0]} failed")
        return done.stdout

    def clock(self):
        """PipeWire's rate and the rates it may switch between, or None without PipeWire."""
        try:
            out = self._call("pw-metadata", "-n", "settings")
        except QualityError:
            return None
        values = dict(SETTING.findall(out))
        allowed = [int(r) for r in re.findall(r"\d+", values.get("clock.allowed-rates", ""))]
        rate = values.get("clock.rate")
        return {
            "rate": int(rate) if rate and rate.isdigit() else None,
            "allowed": allowed,
        }

    def _hardware(self, props):
        card, device = props.get("alsa.card"), props.get("alsa.device") or "0"
        if not (card and str(card).isdigit() and str(device).isdigit()):
            return None
        try:
            text = (self.asound / f"card{card}" / f"stream{device}").read_text()
        except OSError:
            return None
        return parse_stream(text)

    def state(self):
        clock = self.clock()
        outputs = []
        for sink in self.list_sinks():
            props = sink.get("properties") or {}
            if props.get("device.api") != "alsa":
                continue  # effects and other virtual outputs play into a real one
            formats = self._hardware(props)
            rates = sorted({r for f in formats or [] for r in f["rates"]})
            bits = sorted({f["bits"] for f in formats or [] if f["bits"]})
            outputs.append(
                {
                    "id": sink["name"],
                    "name": sink.get("description") or sink["name"],
                    "card": props.get("alsa.card_name") or props.get("alsa.long_card_name"),
                    "bus": props.get("device.bus"),
                    "now": parse_spec(sink.get("sample_specification")),
                    "formats": formats,
                    "rates": rates or None,
                    "bits": bits or None,
                    # Rates music comes in that this output takes besides the one it runs at.
                    "music_rates": [r for r in rates if r in MUSIC_RATES],
                }
            )
        return {
            "clock": clock,
            "match": bool(clock and len(clock["allowed"]) > 1),
            "outputs": outputs,
        }

    def set_match(self, on, rates=None):
        """Let PipeWire switch between `rates` (on) or keep one rate (off)."""
        if on:
            rates = sorted({int(r) for r in rates or [] if int(r) in MUSIC_RATES})
            if len(rates) < 2:
                raise ValueError("This output plays at only one of music's rates")
            value = "[ " + " ".join(map(str, rates)) + " ]"
            self._call("pw-metadata", "-n", "settings", "0", "clock.allowed-rates", value)
            self.drop_in.parent.mkdir(parents=True, exist_ok=True)
            self.drop_in.write_text(
                "# Written by the Ctrl app (Audio page, Output quality).\n"
                f"context.properties = {{\n    default.clock.allowed-rates = {value}\n}}\n"
            )
        else:
            clock = self.clock() or {}
            rate = clock.get("rate") or 48000
            self._call("pw-metadata", "-n", "settings", "0", "clock.allowed-rates", f"[ {rate} ]")
            try:
                self.drop_in.unlink()
            except FileNotFoundError:
                pass
        return self.state()


class FakeQuality:
    """Mock mode: a USB DAC that takes several rates, and a card that reports none."""

    def __init__(self):
        self.allowed = [48000]

    def state(self):
        return {
            "clock": {"rate": 48000, "allowed": list(self.allowed)},
            "match": len(self.allowed) > 1,
            "outputs": [
                {
                    "id": "mock.headset",
                    "name": "Razer Kraken V3 Pro",
                    "card": "Razer Kraken V3 Pro",
                    "bus": "usb",
                    "now": {"bits": 24, "float": False, "channels": 2, "rate": 48000},
                    "formats": [
                        {
                            "format": "S24_3LE",
                            "bits": 24,
                            "channels": 2,
                            "rates": [44100, 48000, 96000],
                        },
                        {"format": "S16_LE", "bits": 16, "channels": 2, "rates": [44100, 48000]},
                    ],
                    "rates": [44100, 48000, 96000],
                    "bits": [16, 24],
                    "music_rates": [44100, 48000, 96000],
                },
                {
                    "id": "mock.speakers",
                    "name": "HD Audio Speakers",
                    "card": "HD-Audio Generic",
                    "bus": "pci",
                    "now": {"bits": 32, "float": False, "channels": 2, "rate": 48000},
                    "formats": None,
                    "rates": None,
                    "bits": None,
                    "music_rates": [],
                },
            ],
        }

    def set_match(self, on, rates=None):
        if on:
            rates = sorted({int(r) for r in rates or [] if int(r) in MUSIC_RATES})
            if len(rates) < 2:
                raise ValueError("This output plays at only one of music's rates")
            self.allowed = rates
        else:
            self.allowed = [48000]
        return self.state()
