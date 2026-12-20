"""Research-only Gio observer. No activation, registration, process scan or HID."""

import argparse
import sys

from gi.repository import Gio, GLib

PORTAL = "org.freedesktop.portal.Desktop"
GAMEMODE = "org.freedesktop.portal.GameMode"
PPD = "org.freedesktop.UPower.PowerProfiles"
REASON = "Launched with CachyOS game-performance utility"
SOURCES = {
    "gamemode": (Gio.BusType.SESSION, PORTAL, "/org/freedesktop/portal/desktop",
                 GAMEMODE, "Active", "b"),
    "cachyos": (Gio.BusType.SYSTEM, PPD, "/org/freedesktop/UPower/PowerProfiles",
                PPD, "ActiveProfileHolds", "aa{sv}"),
}


def holds_active(rows):
    """Ignore application IDs. They can contain paths and do not identify a game."""
    if not isinstance(rows, list):
        return None
    matched = False
    for row in rows:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(k), str) for k in ("Profile", "Reason", "ApplicationId")
        ):
            return None
        if row["Profile"] == "performance" and row["Reason"] == REASON:
            matched = True
    return matched


def read_active(proxy, key, signature):
    if not proxy.get_name_owner():
        return None
    value = proxy.get_cached_property(key)
    if value is None or value.get_type_string() != signature:
        return None
    if key == "Active":
        return value.get_boolean()
    return holds_active(value.unpack())


def watch(source, emit):
    # Synchronous construction is only for the standalone CLI experiment.
    bus, name, path, interface, key, signature = SOURCES[source]
    proxy = Gio.DBusProxy.new_for_bus_sync(
        bus, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None, name, path, interface, None,
    )
    last = object()
    owner = proxy.get_name_owner()

    def update(*_):
        nonlocal last, owner
        current = proxy.get_name_owner()
        if owner and owner != current and last is not None:
            emit(None)
            last = None
        owner = current
        state = read_active(proxy, key, signature)
        if last is not state:
            emit(state)
            last = state

    connection = proxy.get_connection()
    changed = proxy.connect("g-properties-changed", update)
    acquired = proxy.connect("notify::g-name-owner", update)
    closed = connection.connect("closed", lambda *_: emit(None))

    def stop():
        connection.disconnect(closed)
        proxy.disconnect(changed)
        proxy.disconnect(acquired)

    update()
    return stop


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=SOURCES, nargs="?", default="gamemode")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    names = {True: "active", False: "inactive", None: "unknown"}
    stop = watch(args.source, lambda state: print(names[state], flush=True))
    try:
        if not args.once:
            GLib.MainLoop().run()
    finally:
        stop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except GLib.Error:
        sys.exit("unknown")
