"""Probe a temporary session-bus name. No production name, game launch or HID access."""

import argparse
import re

from gi.repository import Gio, GLib

DBUS = "org.freedesktop.DBus"
PATH = "/org/freedesktop/DBus"


def call(bus, method, signature, *args):
    return bus.call_sync(DBUS, PATH, DBUS, method, GLib.Variant(signature, args),
                         None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()[0]


def watch(bus, name, loop):
    previous = None

    def emit(state):
        nonlocal previous
        if state != previous:
            print(state, flush=True)
            previous = state

    def changed(_bus, _sender, _path, _iface, _member, params):
        # Re-read current ownership instead of trusting queued events during startup.
        try:
            active = call(bus, "NameHasOwner", "(s)", name)
        except GLib.Error:
            emit("unknown")
            loop.quit()
        else:
            emit("active" if active else "inactive")

    def lost(*_):
        emit("unknown")
        loop.quit()

    token = bus.signal_subscribe(DBUS, DBUS, "NameOwnerChanged", PATH, name,
                                 Gio.DBusSignalFlags.NONE, changed)
    closed = bus.connect("closed", lost)
    try:
        emit("active" if call(bus, "NameHasOwner", "(s)", name) else "inactive")
        loop.run()
    finally:
        bus.signal_unsubscribe(token)
        bus.disconnect(closed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["watch", "hold"])
    parser.add_argument("id", help="short synthetic test identifier")
    parser.add_argument("--ms", type=int, default=2500,
                        metavar="200..30000")
    args = parser.parse_args()
    if not 200 <= args.ms <= 30000:
        parser.error("Duration out of range")
    if not re.fullmatch("[a-z0-9]{1,20}", args.id):
        parser.error("Use 1 to 20 lowercase letters or digits")
    name = "io.github.atkcontrol.AtkControl.Research.r" + args.id
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.set_exit_on_close(False)
    loop = GLib.MainLoop()
    GLib.timeout_add(args.ms, loop.quit)
    if args.action == "watch":
        watch(bus, name, loop)
        return
    result = call(bus, "RequestName", "(su)", name, 0)
    if result not in (1, 2):
        raise SystemExit("name unavailable")
    print("owner" if result == 1 else "queued", flush=True)
    try:
        loop.run()
    finally:
        call(bus, "ReleaseName", "(s)", name)


if __name__ == "__main__":
    main()
