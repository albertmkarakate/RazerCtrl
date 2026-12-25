"""Volume, mute, default devices and per-app routing through the desktop's sound server.

Everything goes through pactl, which talks to PipeWire (through pipewire-pulse) and to PulseAudio
alike, so it works on both. Volumes keep each device's channel balance: a surround effect whose
centre channel is louder stays that way when its volume moves.
"""

import json
import logging
import re
import shutil
import subprocess
import threading

logger = logging.getLogger(__name__)

PACTL_TIMEOUT = 3
NORM = 65536  # the sound server's 100%
MAX_VOLUME = 150  # percent; above 100 amplifies, as desktop volume controls allow

# Kinds the API names, and what pactl calls them.
KINDS = {
    "output": "sink",
    "input": "source",
    "playback": "sink-input",
    "recording": "source-output",
}
# Level meters of volume-control apps; they aren't sound anyone plays.
METER_APPS = {"org.PulseAudio.pavucontrol", "org.gnome.VolumeControl", "org.kde.plasma-pa"}


class AudioError(RuntimeError):
    """The sound server can't be reached or refused the change."""


def _volume(item):
    """The loudest channel, in percent."""
    channels = [
        c.get("value", 0) for c in (item.get("volume") or {}).values() if isinstance(c, dict)
    ]
    return round(100 * max(channels) / NORM) if channels else None


def _channels(item):
    return [c.get("value", 0) for c in (item.get("volume") or {}).values() if isinstance(c, dict)]


def _scaled(channels, percent):
    """Raw per-channel volumes at `percent`, keeping the balance between channels."""
    target = round(NORM * percent / 100)
    top = max(channels or [0])
    if top <= 0:
        return [target] * max(len(channels), 1)
    return [round(c * target / top) for c in channels]


def _group(item):
    p = item.get("properties") or {}
    return p.get("node.link-group") or p.get("node.group")


def _form(props):
    """What kind of thing a device is, for its icon."""
    form = props.get("device.form_factor") or ""
    icon = props.get("device.icon_name") or ""
    for kind in ("headset", "headphone", "speaker", "microphone", "webcam", "hdmi", "tv"):
        if kind in form or kind in icon:
            return kind
    return form or None


class Audio:
    def __init__(self, pactl="pactl", run=subprocess.run):
        self.pactl = pactl
        self._run = run
        self.lock = threading.Lock()

    def _call(self, *args, as_json=False):
        exe = shutil.which(self.pactl)
        if not exe:
            raise AudioError(
                "pactl isn't installed. It comes with the pulseaudio-utils package "
                "(libpulse on Arch), and works with PipeWire too."
            )
        cmd = [exe, *(["-f", "json"] if as_json else []), *[str(a) for a in args]]
        try:
            done = self._run(cmd, capture_output=True, text=True, timeout=PACTL_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise AudioError("The sound server didn't answer.") from None
        if done.returncode != 0:
            lines = (done.stderr or done.stdout or "").strip().splitlines()
            message = lines[-1] if lines else f"pactl failed ({done.returncode})"
            if as_json and re.search(r"invalid option|unrecognized option|format", message, re.I):
                raise AudioError(
                    "This pactl is too old to report JSON. PulseAudio 16 or newer, or PipeWire, "
                    "is needed."
                )
            if "Connection failure" in message or "Connection refused" in message:
                raise AudioError(
                    f"Can't reach the sound server ({message}). The backend has to run in your "
                    "desktop session to control sound."
                )
            raise AudioError(message)
        if not as_json:
            return done.stdout
        try:
            return json.loads(done.stdout or "null")
        except ValueError:
            raise AudioError("pactl's answer couldn't be read.") from None

    def _read(self):
        """Everything the sound server knows, raw."""
        return {
            "info": self._call("info", as_json=True) or {},
            "sink": self._call("list", "sinks", as_json=True) or [],
            "source": self._call("list", "sources", as_json=True) or [],
            "sink-input": self._call("list", "sink-inputs", as_json=True) or [],
            "source-output": self._call("list", "source-outputs", as_json=True) or [],
        }

    # ---- reading ---------------------------------------------------------------------------

    @staticmethod
    def _server(info):
        name = info.get("server_name") or "Sound server"
        m = re.search(r"on PipeWire ([\d.]+)", name)
        if m:
            return f"PipeWire {m.group(1)}"
        version = info.get("server_version")
        return f"{name} {version}" if version else name

    @staticmethod
    def _internal(stream, groups):
        """Streams that are plumbing (an effect's output, a volume meter), not an app."""
        p = stream.get("properties") or {}
        return (
            p.get("node.virtual") == "true"
            or _group(stream) in groups
            or p.get("application.id") in METER_APPS
            or p.get("media.name") == "Peak detect"
        )

    def _describe(self, raw):
        info = raw["info"]
        sink_names = {s["index"]: s["name"] for s in raw["sink"]}
        source_names = {s["index"]: s["name"] for s in raw["source"]}
        labels = {s["name"]: s.get("description") or s["name"] for s in raw["sink"] + raw["source"]}

        # An effect (a filter-chain sink) plays into a real output through a stream of its own.
        groups = {
            _group(s): s["name"]
            for s in raw["sink"]
            if (s.get("properties") or {}).get("node.virtual") == "true" and _group(s)
        }
        through = {
            groups[_group(stream)]: sink_names.get(stream.get("sink"))
            for stream in raw["sink-input"]
            if _group(stream) in groups
        }

        def device(d, default):
            p = d.get("properties") or {}
            port = next(
                (
                    x.get("description")
                    for x in d.get("ports") or []
                    if x.get("name") == d.get("active_port")
                ),
                None,
            )
            virtual = p.get("node.virtual") == "true" or "device.api" not in p
            out = {
                "id": d["name"],
                "name": d.get("description") or d["name"],
                "port": port,
                "volume": _volume(d),
                "muted": bool(d.get("mute")),
                "default": d["name"] == default,
                "virtual": virtual,
                "form": _form(p),
                "bus": p.get("device.bus"),
                "running": d.get("state") == "RUNNING",
            }
            if d["name"] in through:
                out["through"] = through[d["name"]]
            return out

        def stream(s, devices):
            p = s.get("properties") or {}
            app = (
                p.get("application.name")
                or p.get("application.process.binary")
                or p.get("node.name")
                or "Unknown app"
            )
            title = p.get("media.name")
            target = devices.get(s.get("sink", s.get("source")))
            return {
                "id": s["index"],
                "app": app,
                "title": title if title and title != app else None,
                "icon": p.get("application.icon_name"),
                "volume": _volume(s),
                "muted": bool(s.get("mute")),
                "device": target,
                "device_name": labels.get(target),
                "playing": not s.get("corked", False),
            }

        def is_monitor(d):
            p = d.get("properties") or {}
            return p.get("device.class") == "monitor" or d.get("monitor_of_sink") not in (
                None,
                "n/a",
            )

        group_names = set(groups)
        return {
            "available": True,
            "server": self._server(info),
            "outputs": [device(s, info.get("default_sink_name")) for s in raw["sink"]],
            "inputs": [
                device(s, info.get("default_source_name"))
                for s in raw["source"]
                if not is_monitor(s)
            ],
            "playback": [
                stream(s, sink_names)
                for s in raw["sink-input"]
                if not self._internal(s, group_names)
            ],
            "recording": [
                stream(s, source_names)
                for s in raw["source-output"]
                if not self._internal(s, group_names)
            ],
        }

    def state(self):
        with self.lock:
            return self._describe(self._read())

    def sinks(self):
        """The outputs as pactl lists them, with their properties and sample format."""
        return self._call("list", "sinks", as_json=True) or []

    # ---- changing --------------------------------------------------------------------------

    def change(self, kind, item_id, volume=None, muted=None, default=None, device=None):
        """Change one output, input or app stream, then return the new state.

        Raises LookupError for an unknown kind, device or stream, ValueError for a bad value and
        AudioError when the sound server refuses.
        """
        if kind not in KINDS:
            raise LookupError(f"Unknown audio kind: {kind}")
        pa = KINDS[kind]
        with self.lock:
            raw = self._read()
            if kind in ("output", "input"):
                item = next((d for d in raw[pa] if d["name"] == item_id), None)
                target = item and item["name"]
            else:
                try:
                    index = int(item_id)
                except (TypeError, ValueError):
                    index = None
                item = next((s for s in raw[pa] if s["index"] == index), None)
                target = item and str(item["index"])
            if item is None:
                raise LookupError(f"No such {kind}: {item_id}")

            if volume is not None:
                if not 0 <= volume <= MAX_VOLUME:
                    raise ValueError(f"Volume must be between 0 and {MAX_VOLUME}%")
                levels = _scaled(_channels(item), volume)
                self._call(f"set-{pa}-volume", target, *levels)
            if muted is not None:
                self._call(f"set-{pa}-mute", target, "1" if muted else "0")
            if default:
                if kind not in ("output", "input"):
                    raise ValueError("Only an output or an input can be the default")
                self._call(f"set-default-{pa}", target)
            if device is not None:
                self._move(kind, item, device, raw)
            return self._describe(self._read())

    def _move(self, kind, item, device, raw):
        if kind == "playback":
            names = {s["name"] for s in raw["sink"]}
            if device not in names:
                raise LookupError(f"No such output: {device}")
            self._call("move-sink-input", item["index"], device)
        elif kind == "recording":
            names = {s["name"] for s in raw["source"]}
            if device not in names:
                raise LookupError(f"No such input: {device}")
            self._call("move-source-output", item["index"], device)
        elif kind == "output":
            # An effect plays somewhere: move the stream it plays through.
            group = _group(item)
            link = next((s for s in raw["sink-input"] if group and _group(s) == group), None)
            if (item.get("properties") or {}).get("node.virtual") != "true" or link is None:
                raise ValueError("Only an effect output plays through another output")
            names = {s["name"] for s in raw["sink"]} - {item["name"]}
            if device not in names:
                raise LookupError(f"No such output: {device}")
            self._call("move-sink-input", link["index"], device)
        else:
            raise ValueError("An input can't be moved")


class FakeAudio:
    """Mock mode: a made-up sound setup that changes in memory, never the real one."""

    def __init__(self):
        self.lock = threading.Lock()
        out = lambda i, name, **kw: {  # noqa: E731
            "id": i,
            "name": name,
            "port": None,
            "volume": 70,
            "muted": False,
            "default": False,
            "virtual": False,
            "form": None,
            "bus": "usb",
            "running": False,
            **kw,
        }
        self.data = {
            "available": True,
            "server": "PipeWire 1.6 (mock)",
            "outputs": [
                out(
                    "mock.headset",
                    "Razer Kraken V3 Pro",
                    form="headset",
                    default=True,
                    running=True,
                ),
                out("mock.speakers", "HD Audio Speakers", port="Speakers", bus="pci", volume=45),
                out(
                    "mock.surround",
                    "Virtual Surround Sound",
                    virtual=True,
                    bus=None,
                    volume=100,
                    through="mock.headset",
                ),
            ],
            "inputs": [
                out(
                    "mock.headset-mic",
                    "Razer Kraken V3 Pro Microphone",
                    form="headset",
                    default=True,
                ),
                out("mock.webcam", "USB Webcam Microphone", form="webcam", volume=90, muted=True),
            ],
            "playback": [
                {
                    "id": 101,
                    "app": "Firefox",
                    "title": "Lo-fi beats - YouTube",
                    "icon": "firefox",
                    "volume": 80,
                    "muted": False,
                    "device": "mock.headset",
                    "playing": True,
                },
                {
                    "id": 102,
                    "app": "Spotify",
                    "title": None,
                    "icon": "spotify",
                    "volume": 55,
                    "muted": False,
                    "device": "mock.speakers",
                    "playing": False,
                },
                {
                    "id": 103,
                    "app": "Discord",
                    "title": "Voice",
                    "icon": "discord",
                    "volume": 100,
                    "muted": False,
                    "device": "mock.headset",
                    "playing": True,
                },
            ],
            "recording": [
                {
                    "id": 201,
                    "app": "Discord",
                    "title": "Microphone",
                    "icon": "discord",
                    "volume": 100,
                    "muted": False,
                    "device": "mock.headset-mic",
                    "playing": True,
                },
            ],
        }

    def _names(self):
        return {d["id"]: d["name"] for d in self.data["outputs"] + self.data["inputs"]}

    def state(self):
        with self.lock:
            names = self._names()
            for stream in self.data["playback"] + self.data["recording"]:
                stream["device_name"] = names.get(stream["device"])
            return json.loads(json.dumps(self.data))

    def change(self, kind, item_id, volume=None, muted=None, default=None, device=None):
        if kind not in KINDS:
            raise LookupError(f"Unknown audio kind: {kind}")
        key = {"output": "outputs", "input": "inputs"}.get(kind, kind)
        with self.lock:
            items = self.data[key]
            item = next((x for x in items if str(x["id"]) == str(item_id)), None)
            if item is None:
                raise LookupError(f"No such {kind}: {item_id}")
            if volume is not None:
                if not 0 <= volume <= MAX_VOLUME:
                    raise ValueError(f"Volume must be between 0 and {MAX_VOLUME}%")
                item["volume"] = volume
            if muted is not None:
                item["muted"] = muted
            if default:
                if kind not in ("output", "input"):
                    raise ValueError("Only an output or an input can be the default")
                for x in items:
                    x["default"] = x is item
            if device is not None:
                pool = self.data["inputs" if kind == "recording" else "outputs"]
                if kind == "input" or (kind == "output" and "through" not in item):
                    raise ValueError("This can't be moved")
                if device not in {d["id"] for d in pool} or device == item["id"]:
                    raise LookupError(f"No such device: {device}")
                item["through" if kind == "output" else "device"] = device
        return self.state()
