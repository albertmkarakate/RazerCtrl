"""The computer's power mode, through power-profiles-daemon, and what the CPU is set to.

Power saver, Balanced and Performance are power-profiles-daemon's profiles, the ones KDE's and
GNOME's power applets switch, and setting one needs no password for the user at the screen. It sets
the CPU's energy preference (EPP) and, where the firmware has them, its platform modes.

A *hold* keeps Performance or Power saver while something runs (that's how app rules use it).
power-profiles-daemon ends a hold when the program that asked for it goes away, so the computer
can't be left in Performance if Ctrl stops. Choosing a mode by hand ends every hold.
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

PROFILES = ("power-saver", "balanced", "performance")
# power-profiles-daemon only holds these two; Balanced is what's left when no hold is on.
HOLDABLE = ("performance", "power-saver")
APP_ID = "Ctrl"
BUSES = (
    (
        "org.freedesktop.UPower.PowerProfiles",
        "/org/freedesktop/UPower/PowerProfiles",
        "org.freedesktop.UPower.PowerProfiles",
    ),
    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles"),
)


class PowerModeError(Exception):
    pass


def check_profile(profile, choices=PROFILES):
    if profile not in choices:
        raise ValueError(f"The power mode must be one of: {', '.join(choices)}")


class DbusLink:
    """power-profiles-daemon on the system bus (dbus-python, a system package)."""

    def __init__(self):
        self._props = self._iface = self._daemon = None

    def _connect(self):
        if self._daemon is not None:
            return
        try:
            import dbus
        except ImportError as e:
            raise PowerModeError("Python's D-Bus package isn't installed") from e
        bus = dbus.SystemBus()
        for name, path, iface in BUSES:
            try:
                obj = bus.get_object(name, path)
                props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
                props.Get(iface, "ActiveProfile")
            except dbus.DBusException:
                continue
            self._props, self._iface = props, iface
            self._daemon = dbus.Interface(obj, iface)
            return
        raise PowerModeError("power-profiles-daemon isn't running")

    def _call(self, fn):
        import dbus

        self._connect()
        try:
            return fn()
        except dbus.DBusException as e:
            # The daemon may have restarted: look it up again next time.
            self._props = self._iface = self._daemon = None
            raise PowerModeError(e.get_dbus_message() or str(e)) from e

    def read(self):
        def get():
            props = self._props.GetAll(self._iface)
            return {
                "profile": str(props.get("ActiveProfile", "")),
                "choices": [str(p["Profile"]) for p in props.get("Profiles", [])],
                "holds": [
                    {
                        "profile": str(h.get("Profile", "")),
                        "reason": str(h.get("Reason", "")),
                        "app": str(h.get("ApplicationId", "")),
                    }
                    for h in props.get("ActiveProfileHolds", [])
                ],
                "degraded": str(props.get("PerformanceDegraded", "")),
            }

        return self._call(get)

    def set(self, profile):
        import dbus

        self._call(lambda: self._props.Set(self._iface, "ActiveProfile", dbus.String(profile)))

    def hold(self, profile, reason):
        return int(self._call(lambda: self._daemon.HoldProfile(profile, reason, APP_ID)))

    def release(self, cookie):
        import dbus

        self._call(lambda: self._daemon.ReleaseProfile(dbus.UInt32(cookie)))


class MockLink:
    """An in-memory power-profiles-daemon for mock mode and tests."""

    def __init__(self, profile="balanced"):
        self.profile = profile
        self.chosen = profile
        self.holds = {}
        self._next = 1

    def read(self):
        holds = list(self.holds.values())
        return {
            "profile": holds[-1]["profile"] if holds else self.chosen,
            "choices": list(PROFILES),
            "holds": holds,
            "degraded": "",
        }

    def set(self, profile):
        self.chosen = profile
        self.holds.clear()

    def hold(self, profile, reason):
        cookie, self._next = self._next, self._next + 1
        self.holds[cookie] = {"profile": profile, "reason": reason, "app": APP_ID}
        return cookie

    def release(self, cookie):
        if self.holds.pop(cookie, None) is None:
            raise PowerModeError("No such hold")


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def read_cpu(root="/sys"):
    """The CPU's frequency driver, governor, energy preference and boost, as the kernel shows."""
    cpu = Path(root) / "devices" / "system" / "cpu"
    policy = cpu / "cpu0" / "cpufreq"
    boost = _read(cpu / "cpufreq" / "boost") or _read(policy / "boost")
    top = _read(policy / "cpuinfo_max_freq")
    return {
        "driver": _read(policy / "scaling_driver"),
        "mode": _read(cpu / "amd_pstate" / "status") or _read(cpu / "intel_pstate" / "status"),
        "governor": _read(policy / "scaling_governor"),
        "epp": _read(policy / "energy_performance_preference"),
        "boost": None if boost is None else boost == "1",
        "max_mhz": int(top) // 1000 if top and top.isdigit() else None,
    }


class PowerModes:
    def __init__(self, link=None, root="/sys"):
        self.link = link or DbusLink()
        self.root = root

    def state(self):
        try:
            power = self.link.read()
            power["available"] = True
            power["error"] = None
        except PowerModeError as e:
            power = {"available": False, "error": str(e), "profile": None, "choices": []}
            power["holds"], power["degraded"] = [], ""
        power["holdable"] = [p for p in HOLDABLE if p in power["choices"]]
        power["cpu"] = read_cpu(self.root)
        return power

    def set(self, profile):
        """Choose a mode by hand. power-profiles-daemon ends every hold when this happens."""
        check_profile(profile)
        choices = self.link.read()["choices"]
        check_profile(profile, choices)
        self.link.set(profile)
        return self.state()

    def hold(self, profile, reason):
        check_profile(profile, HOLDABLE)
        return self.link.hold(profile, reason)

    def release(self, cookie):
        """End a hold. One already gone (the mode was chosen by hand since) is fine."""
        try:
            self.link.release(cookie)
        except PowerModeError as e:
            logger.info("Power mode hold %s was already gone: %s", cookie, e)
