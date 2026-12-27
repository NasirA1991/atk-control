"""Developer checks. Only the last test uses the local CachyOS script, on a private bus."""

import hashlib
import os
import subprocess
import sys
import unittest
from pathlib import Path

from observe import REASON, holds_active

HERE = Path(__file__).resolve().parent
WRAPPER = Path("/usr/bin/game-performance")
CLIENT = Path("/usr/bin/powerprofilesctl")
DIGESTS = {
    WRAPPER: "51abdbe9dce6b8783981d1058f72b7db29adbf88c466049354ab9be822f5f551",
    CLIENT: "38532d5fb06596185254f2cfef3a099c8e9bde93af7cba6e13d9410bc716d326",
}


class LabTests(unittest.TestCase):
    def test_holds(self):
        match = {"Profile": "performance", "Reason": REASON, "ApplicationId": "launcher"}
        different = dict(match, Reason="render")
        self.assertFalse(holds_active([]))
        self.assertFalse(holds_active([different, dict(match, Profile="balanced")]))
        self.assertFalse(holds_active([dict(match, Reason=REASON + " extra")]))
        self.assertTrue(holds_active([different, match, match]))
        self.assertTrue(holds_active([dict(match, ApplicationId="not a game title")]))
        for malformed in (None, {}, [None], [match, {}], [dict(match, Reason=4)]):
            self.assertIsNone(holds_active(malformed))

    def isolated(self, scenario):
        # Never launch fixtures on the desktop bus.
        return subprocess.check_output(
            ["dbus-run-session", "--", sys.executable, str(Path(__file__).resolve()), scenario],
            cwd=HERE, text=True, timeout=12,
            env=dict(os.environ, ATK_LAB_PARENT=os.getenv("DBUS_SESSION_BUS_ADDRESS", "")),
        ).splitlines()

    def test_portal(self):
        self.assertEqual(self.isolated("portal"), ["inactive", "active", "inactive", "unknown"])

    def test_lease(self):
        self.assertEqual(self.isolated("lease"), ["inactive", "active", "inactive"])

    def test_wrapper(self):
        if not all(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == sha
                   for p, sha in DIGESTS.items()):
            self.skipTest("Requires reviewed CachyOS wrapper and powerprofilesctl versions")
        self.assertEqual(self.isolated("wrapper"), ["inactive", "active", "inactive"])


def private_fixture(scenario):
    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    if "ATK_LAB_PARENT" not in os.environ or address == os.environ["ATK_LAB_PARENT"]:
        raise SystemExit("Use python3 test_lab.py on the host")
    if scenario == "wrapper" and not all(
        hashlib.sha256(p.read_bytes()).hexdigest() == sha for p, sha in DIGESTS.items()
    ):
        raise SystemExit("Unexpected wrapper version")
    import dbus
    import dbus.mainloop.glib
    import dbus.service
    from gi.repository import GLib
    from observe import GAMEMODE, PORTAL, PPD

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    loop = GLib.MainLoop()
    props = "org.freedesktop.DBus.Properties"
    env = dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=os.environ["DBUS_SESSION_BUS_ADDRESS"],
               PATH="/usr/bin", GAME_PERFORMANCE_SCREENSAVER_ON="1")
    processes = []

    class Fake(dbus.service.Object):
        holds = []

        @dbus.service.method(props, in_signature="ss", out_signature="v")
        def Get(self, interface, key):
            return self.GetAll(interface)[key]

        @dbus.service.method(props, in_signature="s", out_signature="a{sv}")
        def GetAll(self, interface):
            if interface == GAMEMODE:
                return {"Active": dbus.Boolean(False)}
            return {"ActiveProfile": "balanced", "PerformanceDegraded": "",
                    "Profiles": dbus.Array([{"Profile": "performance"}], signature="a{sv}"),
                    "ActiveProfileHolds": dbus.Array(self.holds, signature="a{sv}")}

        @dbus.service.signal(props, signature="sa{sv}as")
        def PropertiesChanged(self, interface, changed, invalidated):
            pass

        @dbus.service.method(PPD, in_signature="sss", out_signature="u")
        def HoldProfile(self, profile, reason, app):
            self.holds = [{"Profile": profile, "Reason": reason, "ApplicationId": app}]
            self.PropertiesChanged(PPD, self.GetAll(PPD), [])
            return 1

        @dbus.service.method(PPD, in_signature="u", out_signature="")
        def ReleaseProfile(self, cookie):
            self.holds = []
            self.PropertiesChanged(PPD, self.GetAll(PPD), [])

    def start(*args):
        processes.append(subprocess.Popen(args, cwd=HERE, env=env))

    if scenario == "lease":
        start(sys.executable, "lease.py", "watch", "lab", "--ms", "2400")
    else:
        source = "gamemode" if scenario == "portal" else "cachyos"
        name = PORTAL if source == "gamemode" else PPD
        path = ("/org/freedesktop/portal/desktop" if source == "gamemode"
                else "/org/freedesktop/UPower/PowerProfiles")
        if bus.request_name(name, dbus.bus.NAME_FLAG_DO_NOT_QUEUE) != 1:
            raise RuntimeError("Fixture bus is occupied")
        fake = Fake(bus, path)
        start(sys.executable, "observe.py", source)

    def stimulate():
        if scenario == "portal":
            for active in [True, True, False]:
                fake.PropertiesChanged(GAMEMODE, {"Active": dbus.Boolean(active)}, [])
            bus.release_name(name)
        elif scenario == "lease":
            def hold(duration):
                processes.append(subprocess.Popen(
                    [sys.executable, "lease.py", "hold", "lab", "--ms", duration],
                    env=env, cwd=HERE, stdout=subprocess.DEVNULL))
            hold("500")
            GLib.timeout_add(200, hold, "750")
        else:
            start(str(WRAPPER), "/usr/bin/sleep", "0.25")

    GLib.timeout_add(400, stimulate)
    GLib.timeout_add(2000, loop.quit)
    loop.run()
    for child in processes:
        if child.poll() is None:
            child.terminate()
    for child in processes:
        child.wait(timeout=2)
    if (len(processes) < 2 and scenario != "portal") or any(p.returncode for p in processes[1:]):
        raise RuntimeError("Failed to run fixture clients")


if __name__ == "__main__":
    if sys.argv[-1] in ("portal", "wrapper", "lease") and os.getenv("DBUS_SESSION_BUS_ADDRESS"):
        private_fixture(sys.argv[-1])
    else:
        unittest.main()
