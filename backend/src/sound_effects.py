"""The Ctrl app's own sound effects through PipeWire: headphone surround, an equalizer with
headphone correction, and crossfeed.

The effects run as a PipeWire filter chain in a process of their own, the user service
razerctrl-sound.service, so they keep working while the Ctrl app is closed and start with
PipeWire at login. Up to two virtual outputs show up:
- "Ctrl Surround 7.1": plays each of 7.1's channels through head-related impulse responses
  (HeSuVi's 14- or 7-channel WAV files), so a 7.1 game places sound around you on headphones.
- "Ctrl Sound": the equalizer (10 bands, and headphone correction from an AutoEQ or Equalizer
  APO file) and crossfeed. It becomes the default output while it's on, so every app goes
  through it. Surround plays into it.
Both end in the output picked for effects. Band gains and crossfeed strength change live
(pw-cli set-param); anything else writes the chain again and restarts the service.

Settings: ~/.config/razerctrl/sound/effects.json. The chain: sound/effects.conf. Impulse
responses: sound/hrir/.
"""

import cmath
import hashlib
import json
import math
import logging
import os
import re
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
UNIT_DIR = CONFIG_DIR / "systemd" / "user"
SERVICE = "razerctrl-sound.service"
SURROUND_NODE = "razerctrl.surround"
SOUND_NODE = "razerctrl.sound"
OUR_NODES = (SURROUND_NODE, SOUND_NODE)
COMMAND_TIMEOUT = 5
START_WAIT = 4.0  # seconds for the outputs to show up after a (re)start

BANDS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
BAND_Q = 1.41  # an octave wide
MAX_GAIN = 12.0
PRESETS = {
    "flat": ("Flat", (0, 0, 0, 0, 0, 0, 0, 0, 0, 0)),
    "bass": ("Bass boost", (6, 5, 4, 2, 0, 0, 0, 0, 0, 0)),
    "treble": ("Treble boost", (0, 0, 0, 0, 0, 0, 1, 3, 5, 6)),
    "voice": ("Voice", (-4, -3, -1, 0, 2, 3, 4, 3, 1, 0)),
    # Footsteps and reloads sit around 2-6 kHz; explosions' rumble comes down.
    "footsteps": ("FPS footsteps", (-3, -3, -2, -1, 0, 1, 3, 5, 4, 1)),
    "movie": ("Movie", (4, 3, 2, 0, -1, 0, 1, 2, 3, 3)),
    "music": ("Music", (3, 2, 1, 0, -1, 0, 1, 2, 3, 3)),
}
MAX_PRESETS = 50
PRESET_NAME = re.compile(r"^[\w\- .()+&']{1,40}$")

# Crossfeed: how much of each side reaches the other ear, delayed 0.3 ms and with the highs
# rolled off, as a head would.
CROSSFEED = {"light": 0.2, "medium": 0.3, "strong": 0.45}
CROSSFEED_DELAY = 0.0003
CROSSFEED_FREQ = 700.0

MAX_FILTERS = 20
FILTER_TYPES = {
    "PK": "peaking",
    "PEQ": "peaking",
    "LS": "lowshelf",
    "LSC": "lowshelf",
    "HS": "highshelf",
    "HSC": "highshelf",
    "LP": "lowpass",
    "LPQ": "lowpass",
    "HP": "highpass",
    "HPQ": "highpass",
}
FILTER_LABELS = {
    "peaking": "bq_peaking",
    "lowshelf": "bq_lowshelf",
    "highshelf": "bq_highshelf",
    "lowpass": "bq_lowpass",
    "highpass": "bq_highpass",
}
FILTER_LINE = re.compile(
    r"^Filter\s*\d*\s*:\s*(ON|OFF)\s+([A-Z]+)\s+Fc\s+([\d.]+)\s*Hz"
    r"(?:\s+Gain\s+([-+]?[\d.]+)\s*dB)?(?:\s+Q\s+([\d.]+))?",
    re.I,
)
PREAMP_LINE = re.compile(r"^Preamp\s*:\s*([-+]?[\d.]+)\s*dB", re.I)

MAX_HRIR_BYTES = 8 * 2**20
HRIR_NAME = re.compile(r"^[^/\\\x00]{1,120}\.wav$", re.I)
# Which impulse each ear gets from each speaker, for HeSuVi's 14-channel layout (FL-L FL-R SL-L
# SL-R BL-L BL-R FC-L FR-R FR-L SR-R SR-L BR-R BR-L FC-R) and its 7-channel one, where the right
# side mirrors the left. The LFE plays through the centre's impulses.
HRIR_CHANNELS = {
    14: {
        "FL": (0, 1),
        "SL": (2, 3),
        "RL": (4, 5),
        "FC": (6, 13),
        "FR": (8, 7),
        "SR": (10, 9),
        "RR": (12, 11),
        "LFE": (6, 13),
    },
    7: {
        "FL": (0, 1),
        "SL": (2, 3),
        "RL": (4, 5),
        "FC": (6, 6),
        "FR": (1, 0),
        "SR": (3, 2),
        "RR": (5, 4),
        "LFE": (6, 6),
    },
}
SURROUND_POSITIONS = ("FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR")

# Mock mode's impulse files: none are read from disk.
MOCK_HRIRS = (("Demo 7.1 headphones.wav", 14), ("Demo symmetric.wav", 7))

# Other surround effects that would process sound twice, by their user service.
OTHER_SURROUNDS = {
    "virtual-surround-sound.service": "Decky's Virtual Surround Sound",
}


class EffectsError(RuntimeError):
    """The effects couldn't be started or changed."""


def _defaults():
    return {
        "output": None,
        "surround": {"enabled": False, "hrir": None},
        "eq": {"enabled": False, "preset": "flat", "gains": [0.0] * len(BANDS)},
        "correction": None,
        "crossfeed": {"enabled": False, "strength": "medium"},
        "presets": {},
        "previous_default": None,
    }


def _gain(value):
    g = float(value)
    if not -MAX_GAIN <= g <= MAX_GAIN:
        raise ValueError(f"A band's gain must be between -{MAX_GAIN:g} and {MAX_GAIN:g} dB")
    return round(g, 1)


def check_gains(gains):
    if not isinstance(gains, (list, tuple)) or len(gains) != len(BANDS):
        raise ValueError(f"The equalizer has {len(BANDS)} bands")
    return [_gain(g) for g in gains]


def check_preset_name(name):
    name = str(name).strip()
    if not PRESET_NAME.match(name):
        raise ValueError(
            "A preset name can have letters, digits, spaces and . - _ ( ) + & ' "
            "(up to 40 characters)"
        )
    if name.lower() in {label.lower() for label, _ in PRESETS.values()}:
        raise ValueError(f"“{name}” is a built-in preset's name")
    return name


def parse_correction(text, name):
    """Headphone correction from an AutoEQ ParametricEQ.txt or Equalizer APO file."""
    if not isinstance(text, str) or len(text) > 100_000:
        raise ValueError("That isn't an equalizer file")
    name = str(name or "Headphone correction").strip()[:80] or "Headphone correction"
    preamp = 0.0
    filters = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.lower().startswith("graphiceq"):
            raise ValueError(
                "That's a GraphicEQ file. Use the ParametricEQ file AutoEQ gives for your "
                "headphones instead."
            )
        m = PREAMP_LINE.match(line)
        if m:
            preamp = float(m.group(1))
            continue
        m = FILTER_LINE.match(line)
        if not m:
            continue
        state, kind, freq, gain, q = m.groups()
        if state.upper() == "OFF":
            continue
        kind = FILTER_TYPES.get(kind.upper())
        if not kind:
            raise ValueError(f"Filter type “{m.group(2)}” isn't supported: {line}")
        f = float(freq)
        g = float(gain) if gain is not None else 0.0
        width = float(q) if q is not None else (1.0 if kind == "peaking" else 0.707)
        if not 10 <= f <= 24000 or not -30 <= g <= 30 or not 0.05 <= width <= 20:
            raise ValueError(f"A filter is out of range: {line}")
        filters.append({"type": kind, "freq": f, "gain": round(g, 2), "q": round(width, 3)})
    if not filters:
        raise ValueError(
            "No filters found. The file should have lines such as "
            "“Filter 1: ON PK Fc 1000 Hz Gain -3.0 dB Q 1.41”."
        )
    if len(filters) > MAX_FILTERS:
        raise ValueError(f"Up to {MAX_FILTERS} filters are supported; this file has {len(filters)}")
    if not -30 <= preamp <= 12:
        raise ValueError("The preamp is out of range")
    return {"name": name, "preamp": round(preamp, 2), "filters": filters}


def wav_info(data):
    """Channels, rate and sample format of a WAV file's bytes; ValueError if it isn't one."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("That isn't a WAV file")
    pos, fmt, has_data = 12, None, False
    while pos + 8 <= len(data):
        chunk, size = data[pos : pos + 4], struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        body = data[pos + 8 : pos + 8 + size]
        if chunk == b"fmt " and len(body) >= 16:
            tag, channels, rate, _, _, bits = struct.unpack("<HHIIHH", body[:16])
            if tag == 0xFFFE and len(body) >= 26:
                tag = struct.unpack("<H", body[24:26])[0]
            fmt = {"tag": tag, "channels": channels, "rate": rate, "bits": bits}
        elif chunk == b"data":
            has_data = size > 0
        pos += 8 + size + (size & 1)
    if not fmt or not has_data:
        raise ValueError("That WAV file has no sound in it")
    if fmt["tag"] not in (1, 3):
        raise ValueError("The WAV file must be PCM or 32-bit float")
    if fmt["channels"] not in HRIR_CHANNELS:
        raise ValueError(
            f"Surround needs a HeSuVi impulse file with 14 or 7 channels; this one has "
            f"{fmt['channels']}"
        )
    if not 8000 <= fmt["rate"] <= 384000:
        raise ValueError("The WAV file's sample rate is out of range")
    return {"channels": fmt["channels"], "rate": fmt["rate"], "bits": fmt["bits"]}


def _db(gain_db):
    return round(10 ** (gain_db / 20), 6)


RATE = 48000
# Where the curve is checked for its highest point: 20 Hz to 20 kHz, 48 points an octave.
CURVE_FREQS = [20 * 2 ** (i / 48) for i in range(int(48 * math.log2(1000)) + 1)]


def _biquad(kind, freq, gain, q):
    """An RBJ cookbook biquad's coefficients (b0, b1, b2, a0, a1, a2), as PipeWire's bq_* run."""
    w0 = 2 * math.pi * min(freq, RATE / 2 * 0.99) / RATE
    cos, alpha = math.cos(w0), math.sin(w0) / (2 * q)
    a = 10 ** (gain / 40)
    if kind == "peaking":
        return 1 + alpha * a, -2 * cos, 1 - alpha * a, 1 + alpha / a, -2 * cos, 1 - alpha / a
    if kind in ("lowshelf", "highshelf"):
        sign = 1 if kind == "lowshelf" else -1
        root = 2 * math.sqrt(a) * alpha
        return (
            a * ((a + 1) - sign * (a - 1) * cos + root),
            sign * 2 * a * ((a - 1) - sign * (a + 1) * cos),
            a * ((a + 1) - sign * (a - 1) * cos - root),
            (a + 1) + sign * (a - 1) * cos + root,
            -sign * 2 * ((a - 1) + sign * (a + 1) * cos),
            (a + 1) + sign * (a - 1) * cos - root,
        )
    edge = (1 - cos) / 2 if kind == "lowpass" else (1 + cos) / 2
    middle = 1 - cos if kind == "lowpass" else -(1 + cos)
    return edge, middle, edge, 1 + alpha, -2 * cos, 1 - alpha


def curve_peak(filters):
    """The highest point, in dB, of the filters' combined curve: overlapping boosts add up."""
    if not filters:
        return 0.0
    coefficients = [_biquad(f["type"], f["freq"], f["gain"], f["q"]) for f in filters]
    centres = [f["freq"] for f in filters if 20 <= f["freq"] <= 20000]
    peak = -math.inf
    for freq in CURVE_FREQS + centres:
        z = cmath.exp(-1j * 2 * math.pi * freq / RATE)
        total = 0.0
        for b0, b1, b2, a0, a1, a2 in coefficients:
            h = (b0 + b1 * z + b2 * z * z) / (a0 + a1 * z + a2 * z * z)
            total += 20 * math.log10(max(abs(h), 1e-12))
        peak = max(peak, total)
    return peak


def _systemd_quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def _spa(value, indent=0):
    """Plain JSON is valid SPA-JSON, the format of PipeWire's config files."""
    return json.dumps(value, indent=2, ensure_ascii=False).replace("\n", "\n" + " " * indent)


class SoundEffects:
    def __init__(
        self,
        folder=None,
        units=None,
        run=subprocess.run,
        which=shutil.which,
        sources=None,
        mock=False,
        sleep=time.sleep,
        pipewire_hrir=None,
    ):
        self.folder = Path(folder) if folder else CONFIG_DIR / "razerctrl" / "sound"
        self.units = Path(units) if units else UNIT_DIR
        self._run = run
        self._which = which
        self._sleep = sleep
        self.mock = mock
        # PipeWire's usual place for an impulse file: the one picked before, if it's a copy.
        self.pipewire_hrir = Path(pipewire_hrir or CONFIG_DIR / "pipewire" / "hrir.wav")
        home = Path.home()
        self.sources = (
            [Path(s) for s in sources]
            if sources is not None
            else [
                home / "homebrew/plugins/decky-virtual-surround-sound/hrir-audio",
                CONFIG_DIR / "pipewire",
            ]
        )
        self.lock = threading.Lock()
        self.error = None
        self._wav_cache = {}  # (path, mtime, size) -> (info, sha1)
        # Mock mode keeps its settings in memory, so it never changes what the real app reads.
        self.settings = _defaults() if mock else self._load()

    # ---- files -----------------------------------------------------------------------------

    @property
    def settings_path(self):
        return self.folder / "effects.json"

    @property
    def conf_path(self):
        return self.folder / "effects.conf"

    @property
    def hrir_dir(self):
        return self.folder / "hrir"

    @property
    def unit_path(self):
        return self.units / SERVICE

    def _load(self):
        settings = _defaults()
        try:
            raw = json.loads(self.settings_path.read_text())
        except FileNotFoundError:
            return settings
        except (OSError, ValueError) as e:
            logger.warning(f"Sound effects settings unreadable, using defaults: {e}")
            return settings
        try:
            if isinstance(raw.get("output"), str):
                settings["output"] = raw["output"]
            if isinstance(raw.get("previous_default"), str):
                settings["previous_default"] = raw["previous_default"]
            s = raw.get("surround") or {}
            settings["surround"] = {
                "enabled": bool(s.get("enabled")),
                "hrir": s.get("hrir") if isinstance(s.get("hrir"), str) else None,
            }
            e = raw.get("eq") or {}
            settings["eq"] = {
                "enabled": bool(e.get("enabled")),
                "preset": e.get("preset") if isinstance(e.get("preset"), str) else None,
                "gains": check_gains(e.get("gains", [0.0] * len(BANDS))),
            }
            c = raw.get("correction")
            if c:
                settings["correction"] = {
                    "name": str(c["name"])[:80],
                    "preamp": float(c["preamp"]),
                    "filters": [
                        {
                            "type": f["type"] if f["type"] in FILTER_LABELS else "peaking",
                            "freq": float(f["freq"]),
                            "gain": float(f["gain"]),
                            "q": float(f["q"]),
                        }
                        for f in c["filters"][:MAX_FILTERS]
                    ],
                }
            x = raw.get("crossfeed") or {}
            settings["crossfeed"] = {
                "enabled": bool(x.get("enabled")),
                "strength": x.get("strength") if x.get("strength") in CROSSFEED else "medium",
            }
            settings["presets"] = {
                check_preset_name(k): check_gains(v) for k, v in (raw.get("presets") or {}).items()
            }
        except (KeyError, TypeError, ValueError) as e:
            logger.warning(f"Sound effects settings damaged, using defaults: {e}")
            return _defaults()
        return settings

    def _save(self):
        if self.mock:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.settings_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.settings, indent=2))
        tmp.replace(self.settings_path)

    # ---- commands --------------------------------------------------------------------------

    def _call(self, *args, check=True):
        exe = self._which(args[0])
        if not exe:
            raise EffectsError(f"{args[0]} isn't installed")
        try:
            done = self._run(
                [exe, *args[1:]], capture_output=True, text=True, timeout=COMMAND_TIMEOUT
            )
        except subprocess.TimeoutExpired:
            raise EffectsError(f"{args[0]} didn't answer") from None
        if check and done.returncode != 0:
            lines = (done.stderr or done.stdout or "").strip().splitlines()
            raise EffectsError(lines[-1] if lines else f"{args[0]} failed ({done.returncode})")
        return done

    def _systemctl(self, *args, check=True):
        return self._call("systemctl", "--user", *args, check=check)

    def missing(self):
        """Why the effects can't run here, or None."""
        if self.mock:
            return None
        for tool, package in (
            ("pipewire", "pipewire"),
            ("pw-cli", "pipewire"),
            ("pactl", "pulseaudio-utils (libpulse on Arch)"),
            ("systemctl", "systemd"),
        ):
            if not self._which(tool):
                return f"{tool} isn't installed (it comes with {package})."
        return None

    def _running(self):
        if self.mock:
            return self._active()
        return self._systemctl("is-active", SERVICE, check=False).stdout.strip() == "active"

    def _sinks(self):
        out = self._call("pactl", "list", "short", "sinks").stdout
        return [line.split("\t")[1] for line in out.splitlines() if "\t" in line]

    def _default_sink(self):
        return self._call("pactl", "get-default-sink").stdout.strip() or None

    def _journal(self):
        done = self._call(
            "journalctl",
            "--user",
            "-u",
            SERVICE,
            "-n",
            "4",
            "-o",
            "cat",
            "--no-pager",
            check=False,
        )
        lines = [line for line in (done.stdout or "").splitlines() if line.strip()]
        return lines[-1] if lines else None

    # ---- what is on ------------------------------------------------------------------------

    def _active(self):
        s = self.settings
        return s["surround"]["enabled"] or s["eq"]["enabled"] or s["crossfeed"]["enabled"]

    def _stage(self):
        """Whether the stereo stage (equalizer and crossfeed) is on."""
        return self.settings["eq"]["enabled"] or self.settings["crossfeed"]["enabled"]

    def headroom(self):
        """How far the equalizer turns sound down first, so its boosts don't clip, in dB: the
        highest point of its whole curve (correction and bands; neighbouring boosts add up), or
        the correction file's own preamp if that's lower."""
        s = self.settings
        if not s["eq"]["enabled"]:
            return 0.0
        filters = list((s["correction"] or {}).get("filters", []))
        filters += [
            {"type": "peaking", "freq": freq, "gain": gain, "q": BAND_Q}
            for freq, gain in zip(BANDS, s["eq"]["gains"])
            if gain
        ]
        correction = s["correction"]["preamp"] if s["correction"] else 0.0
        return round(min(0.0, -curve_peak(filters), correction), 1)

    # ---- the impulse responses -------------------------------------------------------------

    def _read_wav(self, path):
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        if key not in self._wav_cache:
            data = path.read_bytes() if stat.st_size <= MAX_HRIR_BYTES else b""
            self._wav_cache[key] = (wav_info(data), hashlib.sha1(data).hexdigest())
        return self._wav_cache[key]

    def _hrir_files(self):
        """Impulse files: the app's own, then ones found elsewhere, without duplicates."""
        if self.mock:
            return [
                {
                    "id": name,
                    "name": name[:-4],
                    "channels": channels,
                    "rate": 48000,
                    "own": True,
                    "path": None,
                    "aliases": [],
                }
                for name, channels in MOCK_HRIRS
            ]
        found, seen = [], {}
        for own, folder in [(True, self.hrir_dir)] + [(False, s) for s in self.sources]:
            try:
                paths = sorted(p for p in folder.iterdir() if p.suffix.lower() == ".wav")
            except OSError:
                continue
            for path in paths:
                try:
                    info, digest = self._read_wav(path)
                except (OSError, ValueError):
                    continue
                if digest in seen:
                    # The same file under a plainer name (PipeWire's hrir.wav) points to the other.
                    seen[digest]["aliases"].append(str(path))
                    continue
                entry = {
                    "id": path.name if own else str(path),
                    "name": path.stem,
                    "channels": info["channels"],
                    "rate": info["rate"],
                    "own": own,
                    "path": path,
                    "aliases": [],
                }
                seen[digest] = entry
                found.append(entry)
        return found

    def _hrir(self, hrir_id):
        return next((h for h in self._hrir_files() if h["id"] == hrir_id), None)

    def _default_hrir(self, files):
        """The one PipeWire's own hrir.wav is a copy of, as the user picked it before; else the
        first."""
        pipewire_copy = str(self.pipewire_hrir)
        for h in files:
            if pipewire_copy in h["aliases"] or str(h["path"]) == pipewire_copy:
                return h
        return files[0] if files else None

    def _own_copy(self, hrir):
        """The app keeps its own copy, so surround doesn't depend on another app's folder."""
        if hrir["own"]:
            return hrir["id"]
        self.hrir_dir.mkdir(parents=True, exist_ok=True)
        target = self.hrir_dir / hrir["path"].name
        shutil.copyfile(hrir["path"], target)
        return target.name

    def add_hrir(self, filename, data):
        """Save an uploaded impulse file. Returns the new state."""
        name = Path(str(filename or "")).name
        if not HRIR_NAME.match(name):
            raise ValueError("The file must be a .wav file")
        if len(data) > MAX_HRIR_BYTES:
            raise ValueError("That file is too big for an impulse response")
        wav_info(data)
        if not self.mock:
            with self.lock:
                self.hrir_dir.mkdir(parents=True, exist_ok=True)
                (self.hrir_dir / name).write_bytes(data)
        return self.state()

    # ---- the chain -------------------------------------------------------------------------

    def _surround_module(self, hrir_path, channels, target):
        nodes, links = [], []
        layout = HRIR_CHANNELS[channels]
        for pos in SURROUND_POSITIONS:
            nodes.append({"type": "builtin", "label": "copy", "name": f"copy{pos}"})
            for ear, channel in zip("LR", layout[pos]):
                name = f"conv{pos}_{ear}"
                nodes.append(
                    {
                        "type": "builtin",
                        "label": "convolver",
                        "name": name,
                        "config": {"filename": str(hrir_path), "channel": channel},
                    }
                )
                links.append({"output": f"copy{pos}:Out", "input": f"{name}:In"})
        for ear in "LR":
            nodes.append({"type": "builtin", "label": "mixer", "name": f"mix{ear}"})
            for i, pos in enumerate(SURROUND_POSITIONS, 1):
                links.append({"output": f"conv{pos}_{ear}:Out", "input": f"mix{ear}:In {i}"})
        return {
            "name": "libpipewire-module-filter-chain",
            "args": {
                "node.description": "Ctrl Surround 7.1",
                "media.name": "Ctrl Surround 7.1",
                "filter.graph": {
                    "nodes": nodes,
                    "links": links,
                    "inputs": [f"copy{pos}:In" for pos in SURROUND_POSITIONS],
                    "outputs": ["mixL:Out", "mixR:Out"],
                },
                "capture.props": {
                    "node.name": SURROUND_NODE,
                    "media.class": "Audio/Sink",
                    "audio.channels": 8,
                    "audio.position": list(SURROUND_POSITIONS),
                },
                "playback.props": {
                    "node.name": SURROUND_NODE + ".output",
                    "node.passive": True,
                    "audio.channels": 2,
                    "audio.position": ["FL", "FR"],
                    "stream.dont-remix": True,
                    "target.object": target,
                },
            },
        }

    def _stage_controls(self):
        """The stereo stage's live controls: band gains, preamps and crossfeed levels."""
        s = self.settings
        controls = {}
        preamp = _db(self.headroom())
        for ear in "LR":
            controls[f"preamp{ear}:Gain 1"] = preamp
            if s["eq"]["enabled"]:
                for i, gain in enumerate(s["eq"]["gains"], 1):
                    controls[f"eq{ear}_{i}:Gain"] = float(gain)
            if s["crossfeed"]["enabled"]:
                cross = CROSSFEED[s["crossfeed"]["strength"]]
                controls[f"xmix{ear}:Gain 1"] = round(1 / (1 + cross), 6)
                controls[f"xmix{ear}:Gain 2"] = round(cross / (1 + cross), 6)
        return controls

    def _stage_module(self, target):
        s = self.settings
        controls = self._stage_controls()
        nodes, links, ends = [], [], {}

        def node(name, label, config=None):
            n = {"type": "builtin", "label": label, "name": name}
            if config:
                n["config"] = config
            ctl = {k.split(":", 1)[1]: v for k, v in controls.items() if k.split(":")[0] == name}
            if ctl:
                n["control"] = ctl
            nodes.append(n)

        for ear in "LR":
            node(f"preamp{ear}", "mixer")
            last = f"preamp{ear}:Out"
            chain = []
            if s["eq"]["enabled"]:
                for i, f in enumerate((s["correction"] or {}).get("filters", []), 1):
                    chain.append((f"corr{ear}_{i}", f))
                for i, freq in enumerate(BANDS, 1):
                    chain.append(
                        (f"eq{ear}_{i}", {"type": "peaking", "freq": freq, "gain": 0, "q": BAND_Q})
                    )
            for name, f in chain:
                node(name, FILTER_LABELS[f["type"]])
                if not name.startswith("eq"):
                    nodes[-1]["control"] = {
                        "Freq": float(f["freq"]),
                        "Q": float(f["q"]),
                        "Gain": float(f["gain"]),
                    }
                else:
                    nodes[-1].setdefault("control", {}).update(
                        {"Freq": float(f["freq"]), "Q": BAND_Q}
                    )
                links.append({"output": last, "input": f"{name}:In"})
                last = f"{name}:Out"
            ends[ear] = last
        outputs = [ends["L"], ends["R"]]
        if s["crossfeed"]["enabled"]:
            for ear, other in (("L", "R"), ("R", "L")):
                node(
                    f"xdelay{ear}",
                    "delay",
                    config={"max-delay": 0.01},
                )
                nodes[-1]["control"] = {"Delay (s)": CROSSFEED_DELAY}
                node(f"xlow{ear}", "bq_lowpass")
                nodes[-1]["control"] = {"Freq": CROSSFEED_FREQ, "Q": 0.5}
                node(f"xmix{ear}", "mixer")
                links += [
                    {"output": ends[other], "input": f"xdelay{ear}:In"},
                    {"output": f"xdelay{ear}:Out", "input": f"xlow{ear}:In"},
                    {"output": ends[ear], "input": f"xmix{ear}:In 1"},
                    {"output": f"xlow{ear}:Out", "input": f"xmix{ear}:In 2"},
                ]
            outputs = ["xmixL:Out", "xmixR:Out"]
        return {
            "name": "libpipewire-module-filter-chain",
            "args": {
                "node.description": "Ctrl Sound",
                "media.name": "Ctrl Sound",
                "audio.channels": 2,
                "audio.position": ["FL", "FR"],
                "filter.graph": {
                    "nodes": nodes,
                    "links": links,
                    "inputs": ["preampL:In 1", "preampR:In 1"],
                    "outputs": outputs,
                },
                "capture.props": {"node.name": SOUND_NODE, "media.class": "Audio/Sink"},
                "playback.props": {
                    "node.name": SOUND_NODE + ".output",
                    "node.passive": True,
                    "target.object": target,
                },
            },
        }

    def chain(self, output, hrir_path=None, hrir_channels=None):
        """The config the service runs: PipeWire's filter-chain client config with our graphs."""
        modules = [
            {"name": "libpipewire-module-rt", "args": {}, "flags": ["ifexists", "nofail"]},
            {"name": "libpipewire-module-protocol-native"},
            {"name": "libpipewire-module-client-node"},
            {"name": "libpipewire-module-adapter"},
        ]
        if self.settings["surround"]["enabled"]:
            target = SOUND_NODE if self._stage() else output
            modules.append(self._surround_module(hrir_path, hrir_channels, target))
        if self._stage():
            modules.append(self._stage_module(output))
        return (
            "# Written by the Ctrl app; changes here are replaced. Change effects on its Audio "
            "page.\n"
            f"context.properties = {_spa({'log.level': 0})}\n"
            "context.spa-libs = "
            + _spa(
                {
                    "audio.convert.*": "audioconvert/libspa-audioconvert",
                    "support.*": "support/libspa-support",
                }
            )
            + "\n"
            f"context.modules = {_spa(modules)}\n"
        )

    def unit(self):
        pipewire = self._which("pipewire") or "/usr/bin/pipewire"
        return (
            "[Unit]\n"
            "Description=Ctrl app sound effects (surround, equalizer, crossfeed)\n"
            "After=pipewire.service\n"
            "BindsTo=pipewire.service\n"
            "\n"
            "[Service]\n"
            f"ExecStart={_systemd_quote(pipewire)} -c {_systemd_quote(str(self.conf_path))}\n"
            "Restart=on-failure\n"
            "RestartSec=2\n"
            "\n"
            "[Install]\n"
            "WantedBy=pipewire.service\n"
        )

    # ---- applying --------------------------------------------------------------------------

    def _pick_output(self):
        """The real output the effects play into: the one picked, else the current default."""
        output = self.settings["output"]
        if output and output not in OUR_NODES:
            return output
        default = self._default_sink()
        if default in OUR_NODES:
            default = self.settings["previous_default"]
        if not default:
            raise EffectsError("Pick the output the effects play through")
        self.settings["output"] = default
        return default

    def _apply(self):
        """Write the chain and (re)start or stop the service to match the settings."""
        if self.mock:
            return
        if not self._stage():
            # Before Ctrl Sound goes: after, PipeWire would already have picked another output.
            self._restore_default()
        if not self._active():
            if self.unit_path.exists():
                self._systemctl("disable", "--now", SERVICE, check=False)
            return
        if self.settings["surround"]["enabled"]:
            files = self._hrir_files()
            hrir = self._hrir(self.settings["surround"]["hrir"]) or self._default_hrir(files)
            if not hrir:
                raise EffectsError(
                    "Surround needs an impulse response file (a HeSuVi .wav). Add one first."
                )
            self.settings["surround"]["hrir"] = self._own_copy(hrir)
        surround = self._write_chain()
        unit = self.unit()
        if not self.unit_path.exists() or self.unit_path.read_text() != unit:
            self.units.mkdir(parents=True, exist_ok=True)
            self.unit_path.write_text(unit)
            self._systemctl("daemon-reload")
        self._systemctl("enable", SERVICE)
        self._systemctl("restart", SERVICE)
        wanted = [n for n, on in ((SURROUND_NODE, surround), (SOUND_NODE, self._stage())) if on]
        waited = 0.0
        while not all(n in self._sinks() for n in wanted):
            if waited >= START_WAIT:
                why = self._journal()
                # Not left restarting over and over, or at every login.
                self._systemctl("disable", "--now", SERVICE, check=False)
                raise EffectsError("The effects didn't start" + (f": {why}" if why else "."))
            self._sleep(0.25)
            waited += 0.25
        if self._stage():
            default = self._default_sink()
            if default != SOUND_NODE:
                if default not in OUR_NODES:
                    self.settings["previous_default"] = default
                self._call("pactl", "set-default-sink", SOUND_NODE)

    def _write_chain(self):
        """Write the chain for the settings as they are. Returns whether it has surround."""
        output = self._pick_output()
        hrir_path = channels = None
        if self.settings["surround"]["enabled"]:
            hrir_path = self.hrir_dir / str(self.settings["surround"]["hrir"])
            try:
                channels = self._read_wav(hrir_path)[0]["channels"]
            except (OSError, ValueError):
                raise EffectsError("The surround's impulse response file is gone") from None
        self.folder.mkdir(parents=True, exist_ok=True)
        self.conf_path.write_text(self.chain(output, hrir_path, channels))
        return channels is not None

    def _restore_default(self):
        """Ctrl Sound is going: the output it played into becomes the default again."""
        if self.mock:
            return
        try:
            if self._default_sink() != SOUND_NODE:
                return
            back = self.settings["output"] or self.settings["previous_default"]
            if back:
                self._call("pactl", "set-default-sink", back)
        except EffectsError as e:
            logger.warning(f"Couldn't put the default output back: {e}")

    def _set_live(self):
        """Send the stage's gains to the running chain; False if it isn't running."""
        if self.mock:
            return True
        controls = self._stage_controls()
        params = " ".join(f"{json.dumps(k)} {v}" for k, v in controls.items())
        try:
            self._call("pw-cli", "set-param", SOUND_NODE, "Props", f"{{ params = [ {params} ] }}")
        except EffectsError as e:
            logger.info(f"Live change didn't reach the sound chain, restarting it: {e}")
            return False
        return True

    # ---- the API ---------------------------------------------------------------------------

    def _others(self):
        """Other surround effects running as user services."""
        found = []
        if self.mock:
            return found
        for unit, name in OTHER_SURROUNDS.items():
            done = self._systemctl("is-active", unit, check=False)
            if done.stdout.strip() not in ("active", "activating"):
                continue
            entry = {"id": unit, "name": name, "problem": None}
            # Decky's plugin points at the Steam Deck's home folder.
            show = self._systemctl("cat", unit, check=False).stdout or ""
            m = re.search(r"^ExecStart=(\S+)", show, re.M)
            script = Path(m.group(1)) if m else None
            try:
                text = script.read_text(errors="replace") if script else ""
            except OSError:
                text = ""
            for wav in sorted(set(re.findall(r'"filename":\s*"([^"]+\.wav)"', text))):
                if not Path(wav).exists():
                    entry["problem"] = f"Its sound file, {wav}, doesn't exist on this computer."
                    break
            found.append(entry)
        return found

    def turn_off_other(self, unit):
        if unit not in OTHER_SURROUNDS:
            raise LookupError(f"Unknown effect {unit}")
        if not self.mock:
            self._systemctl("disable", "--now", unit)
            # A script that doesn't handle being stopped exits with 143, and systemd would list
            # the service as failed.
            self._systemctl("reset-failed", unit, check=False)
        return self.state()

    def state(self):
        with self.lock:
            s = self.settings
            missing = self.missing()
            files = self._hrir_files()
            chosen = s["surround"]["hrir"]
            if not chosen or not any(h["id"] == chosen for h in files):
                default = self._default_hrir(files)
                chosen = default["id"] if default else None
            presets = [
                {"id": key, "name": label, "gains": list(gains), "builtin": True}
                for key, (label, gains) in PRESETS.items()
            ] + [
                {"id": name, "name": name, "gains": gains, "builtin": False}
                for name, gains in sorted(s["presets"].items())
            ]
            try:
                running = None if missing else self._running()
                others = [] if missing else self._others()
            except EffectsError as e:
                running, others = None, []
                logger.info(f"Couldn't read the sound effects' state: {e}")
            return {
                "available": missing is None,
                "problem": missing,
                "mock": self.mock,
                "running": running,
                "error": self.error,
                "output": s["output"],
                "surround": {"enabled": s["surround"]["enabled"], "hrir": chosen},
                "eq": dict(s["eq"]),
                "correction": s["correction"],
                "crossfeed": dict(s["crossfeed"]),
                "headroom": self.headroom(),
                "bands": list(BANDS),
                "max_gain": MAX_GAIN,
                "presets": presets,
                "crossfeed_levels": list(CROSSFEED),
                "hrirs": [
                    {k: h[k] for k in ("id", "name", "channels", "rate", "own")} for h in files
                ],
                "nodes": {"surround": SURROUND_NODE, "sound": SOUND_NODE},
                "others": others,
            }

    def change(self, output=None, surround=None, eq=None, crossfeed=None):
        """Change the effects; only what's given changes. Returns the new state.

        Raises ValueError for a bad value and EffectsError when the chain won't start (the
        change is kept, so it shows and can be tried again).
        """
        if self.missing():
            raise EffectsError(self.missing())
        with self.lock:
            s = self.settings
            before = json.dumps(
                {k: s[k] for k in ("output", "surround", "correction")}
                | {"eq": s["eq"]["enabled"], "xf": s["crossfeed"]["enabled"]}
            )
            if output is not None:
                if output in OUR_NODES or not output:
                    raise ValueError("Effects can't play into one of their own outputs")
                s["output"] = output
            if surround is not None:
                if "hrir" in surround and surround["hrir"] is not None:
                    if not self._hrir(surround["hrir"]):
                        raise ValueError("That impulse response file isn't there")
                    s["surround"]["hrir"] = surround["hrir"]
                if "enabled" in surround:
                    s["surround"]["enabled"] = bool(surround["enabled"])
            if eq is not None:
                if "preset" in eq and eq["preset"] is not None:
                    preset = self._preset_gains(eq["preset"])
                    s["eq"]["gains"], s["eq"]["preset"] = list(preset), eq["preset"]
                if "gains" in eq and eq["gains"] is not None:
                    s["eq"]["gains"] = check_gains(eq["gains"])
                    s["eq"]["preset"] = next(
                        (
                            key
                            for key, gains in self._all_presets().items()
                            if list(map(float, gains)) == s["eq"]["gains"]
                        ),
                        None,
                    )
                if "enabled" in eq:
                    s["eq"]["enabled"] = bool(eq["enabled"])
            if crossfeed is not None:
                if "strength" in crossfeed and crossfeed["strength"] is not None:
                    if crossfeed["strength"] not in CROSSFEED:
                        raise ValueError("Crossfeed can be light, medium or strong")
                    s["crossfeed"]["strength"] = crossfeed["strength"]
                if "enabled" in crossfeed:
                    s["crossfeed"]["enabled"] = bool(crossfeed["enabled"])
            after = json.dumps(
                {k: s[k] for k in ("output", "surround", "correction")}
                | {"eq": s["eq"]["enabled"], "xf": s["crossfeed"]["enabled"]}
            )
            self._commit(restart=before != after)
        return self.state()

    def _commit(self, restart):
        try:
            if restart:
                self._apply()
            elif self._active() and not self.mock:
                if self._stage() and not self._set_live():
                    self._apply()
                else:
                    # So the next start, at login say, has the same gains.
                    self._write_chain()
            self.error = None
        except EffectsError as e:
            self.error = str(e)
            raise
        finally:
            self._save()

    def _all_presets(self):
        return {key: gains for key, (_, gains) in PRESETS.items()} | self.settings["presets"]

    def _preset_gains(self, preset):
        gains = self._all_presets().get(preset)
        if gains is None:
            raise LookupError(f"No preset “{preset}”")
        return [float(g) for g in gains]

    def save_preset(self, name):
        """Save the current bands as a preset of your own."""
        name = check_preset_name(name)
        with self.lock:
            presets = self.settings["presets"]
            if name not in presets and len(presets) >= MAX_PRESETS:
                raise ValueError(f"Up to {MAX_PRESETS} presets of your own can be kept")
            presets[name] = list(self.settings["eq"]["gains"])
            self.settings["eq"]["preset"] = name
            self._save()
        return self.state()

    def delete_preset(self, name):
        with self.lock:
            if name not in self.settings["presets"]:
                raise LookupError(f"No preset “{name}”")
            del self.settings["presets"][name]
            if self.settings["eq"]["preset"] == name:
                self.settings["eq"]["preset"] = None
            self._save()
        return self.state()

    def set_correction(self, text, name):
        correction = parse_correction(text, name)
        with self.lock:
            self.settings["correction"] = correction
            self._commit(restart=self.settings["eq"]["enabled"])
        return self.state()

    def clear_correction(self):
        with self.lock:
            had = self.settings["correction"] is not None
            self.settings["correction"] = None
            self._commit(restart=had and self.settings["eq"]["enabled"])
        return self.state()

    # ---- profiles --------------------------------------------------------------------------

    def snapshot(self):
        """What a profile keeps: which effects are on and how they're set."""
        s = self.settings
        return {
            "surround": dict(s["surround"]),
            "eq": dict(s["eq"]),
            "crossfeed": dict(s["crossfeed"]),
        }

    def restore(self, saved):
        """Put back a profile's effects. Returns a list of notes on what couldn't be."""
        notes = []
        surround = dict(saved.get("surround") or {})
        if surround.get("hrir") and not self._hrir(surround["hrir"]):
            notes.append(f"its surround file {surround['hrir']} isn't there, so it kept yours")
            surround.pop("hrir")
        eq = dict(saved.get("eq") or {})
        eq.pop("preset", None)  # the gains say it; a deleted preset doesn't matter
        self.change(surround=surround, eq=eq, crossfeed=dict(saved.get("crossfeed") or {}))
        return notes
