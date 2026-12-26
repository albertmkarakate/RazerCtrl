"""Per-key colours. A frame is one colour per LED of a device's LED matrix: a list of rows, each a
list of "#rrggbb" colours, one per column.

The OpenRazer daemon doesn't remember a frame. After one is drawn it still reports the effect from
before, and it puts that effect back when the device is plugged in again or the daemon restarts.
So FrameStore remembers the last frame drawn on each device, with what the daemon reported then
(its "look") and what identified the connection then (its "marker"):

- same look, same marker: the frame is still showing;
- another look: something else set an effect since, so the frame is forgotten;
- same look, another marker: the device was plugged in again, or the daemon or the computer
  restarted, and the daemon put the old effect back. The frame is drawn again (see
  OpenRazerService.restore_frames).
"""

import json
import logging
import os
import re
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "razerctrl" / "frames.json"
)

_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def check_frame(frame, rows, cols):
    """The frame with its colours as "#rrggbb", or ValueError saying what's wrong with it."""
    shape = f"{rows} row{'s' if rows != 1 else ''} of {cols} colour{'s' if cols != 1 else ''}"
    if (
        not isinstance(frame, list)
        or len(frame) != rows
        or any(not isinstance(row, list) or len(row) != cols for row in frame)
    ):
        raise ValueError(f"A frame for this device has {shape}")
    checked = []
    for row in frame:
        out = []
        for colour in row:
            match = _HEX.match(colour) if isinstance(colour, str) else None
            if not match:
                raise ValueError(f"{colour!r} isn't a colour like #44d62c")
            out.append("#" + match.group(1).lower())
        checked.append(out)
    return checked


def to_rgb(colour):
    """(r, g, b) of a "#rrggbb" colour."""
    return tuple(int(colour[i : i + 2], 16) for i in (1, 3, 5))


class FrameStore:
    """The last frame drawn on each device (by serial), saved in frames.json so it's still
    known after the backend restarts."""

    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_PATH
        self._lock = threading.Lock()
        self._frames = self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            logger.warning("Couldn't read %s (%s): starting without saved frames", self.path, e)
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            serial: entry
            for serial, entry in data.items()
            if isinstance(entry, dict) and isinstance(entry.get("frame"), list)
        }

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._frames, indent=1))
            tmp.replace(self.path)
        except OSError as e:
            logger.warning("Couldn't save %s: %s", self.path, e)

    def remember(self, serial, frame, look, marker):
        with self._lock:
            self._frames[serial] = {"frame": frame, "look": look, "marker": marker}
            self._save()

    def forget(self, serial):
        with self._lock:
            if self._frames.pop(serial, None) is not None:
                self._save()

    def serials(self):
        with self._lock:
            return list(self._frames)

    def get(self, serial):
        with self._lock:
            entry = self._frames.get(serial)
            return dict(entry) if entry else None

    def check(self, serial, look, marker):
        """ "showing", "lost" (to draw again) or None (no frame), for a device that reports
        `look` and `marker` now. A frame something else replaced is forgotten."""
        entry = self.get(serial)
        if entry is None:
            return None
        if entry["look"] != look:
            self.forget(serial)
            return None
        return "showing" if entry["marker"] == marker else "lost"

    def moved_on(self, serial, marker):
        """The frame was drawn again on a new connection."""
        with self._lock:
            entry = self._frames.get(serial)
            if entry is not None:
                entry["marker"] = marker
                self._save()
