"""Compare the Ctrl app's own Razer driver with OpenRazer on the devices plugged in.

Only reads: neither side is asked to change anything, and the app's settings folder isn't touched.
Prints each setting the two disagree on, what only one of them knows, and the effects only one
offers. OpenRazer remembers the lighting it last set, while the Ctrl app's driver asks the device
what it shows, so there the device is right. Ends with 0 when the settings agree, 1 when they
don't and 2 when the devices can't be reached.

    .venv/bin/python scripts/compare_razer.py [--rounds 3]
"""

import argparse
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "razerctrl"
# A copy of the per-key colours the app drew, which OpenRazer knows nothing of.
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="razerctrl-compare-")
COPY = Path(os.environ["XDG_CONFIG_HOME"]) / "razerctrl"
COPY.mkdir()
if (CONFIG / "frames.json").exists():
    shutil.copy(CONFIG / "frames.json", COPY)
sys.path.insert(0, str(ROOT))

from backend.src.engine.drivers.openrazer_service import OpenRazerService  # noqa: E402
from backend.src.engine.drivers.razer_hid import RULE_COMMAND, RazerHid  # noqa: E402

# What a lighting effect has besides its name.
DETAILS = {
    "static": ("colour_hex",),
    "breath": ("colour_hex",),
    "wave": ("direction",),
    "reactive": ("colour_hex", "speed"),
    "starlight": ("colour_hex", "speed"),
    "starlight_random": ("speed",),
}


def flat(value, path=""):
    """{"dpi_stages.active": 4, ...}"""
    if isinstance(value, dict):
        return {k: v for name in value for k, v in flat(value[name], f"{path}.{name}").items()}
    return {path.lstrip("."): value}


def everything(driver, listed):
    """All a driver says about one device, without what an effect doesn't use and the per-key
    colours themselves, which a device doesn't give back."""
    lighting = {
        zone: {
            k: v for k, v in look.items() if k not in ("colour_hex", "direction", "speed", "frame")
        }
        | {k: look[k] for k in DETAILS.get(look.get("effect"), ())}
        for zone, look in (driver.get_lighting(listed["id"]) or {}).items()
    }
    state = driver.get_device_state(listed["id"]) or {}
    about = {k: v for k, v in listed.items() if k != "capabilities"}
    can = {k: v for k, v in listed["capabilities"].items() if "effects" not in k}
    return flat({"about": about, "can": can, "state": state, "lighting": lighting})


def effects_apart(theirs, ours):
    """What each zone can play for only one of the two."""
    for zone in dict.fromkeys([*theirs, *ours]):
        a, b = theirs.get(zone, []), ours.get(zone, [])
        for name, only in (("OpenRazer", set(a) - set(b)), ("Ctrl", set(b) - set(a))):
            if only:
                yield f"{zone} effects: only {name} offers {', '.join(sorted(only))}"


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--rounds", type=int, default=3, help="how often to read each device")
    rounds = parser.parse_args().rounds

    own, openrazer = RazerHid(), OpenRazerService()
    state, detail = own.status()
    if state != "ok":
        print(detail)
        if state == "problem":
            print(f"This lets it, for these devices only:\n\n{RULE_COMMAND}\n")
        return 2

    agree = True
    theirs = {d["id"]: d for d in openrazer.get_devices()}
    ours = {d["id"]: d for d in own.get_devices()}
    for missing in theirs.keys() - ours.keys():
        print(f"{theirs[missing]['name']}: only OpenRazer lists it")
        agree = False
    for missing in ours.keys() - theirs.keys():
        print(f"{ours[missing]['name']}: only the Ctrl app's driver lists it")
    for device_id in [d for d in ours if d in theirs]:
        before = everything(openrazer, theirs[device_id])
        reads, seconds = [], []
        for _ in range(rounds):
            start = time.monotonic()
            reads.append(everything(own, ours[device_id]))
            seconds.append(time.monotonic() - start)
        after = everything(openrazer, theirs[device_id])
        mine = reads[-1]

        both = before.keys() & mine.keys()
        different = sorted(k for k in both if before[k] != mine[k])
        took = f"{1000 * sum(seconds) / len(seconds):.0f} ms"
        print(f"\n{ours[device_id]['name']}: {len(both) - len(different)} of {len(both)} the same")
        print(f"  read {rounds} times, {took} each", end="")
        print("" if all(r == mine for r in reads) else ", and NOT the same each time")
        for key in different:
            print(f"  {key}: OpenRazer {before[key]!r}, Ctrl {mine[key]!r}")
        for name, only in (("OpenRazer", before), ("Ctrl", mine)):
            for key in sorted(only.keys() - both):
                print(f"  {key}: only {name} has it: {only[key]!r}")
        for key in sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)):
            print(f"  {key}: OpenRazer read {before.get(key)!r} before, {after.get(key)!r} after")
        zones = [d["capabilities"]["zone_effects"] for d in (theirs[device_id], ours[device_id])]
        for line in effects_apart(*zones):
            print(f"  {line}")
        agree = agree and not different and all(r == mine for r in reads)
    return 0 if agree else 1


if __name__ == "__main__":
    sys.exit(main())
