"""Print GameMode portal state changes. No registration, process scan or HID access."""

import sys

from gi.repository import Gio, GLib

NAME = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
INTERFACE = "org.freedesktop.portal.GameMode"


def main():
    # Synchronous initial load is for this standalone terminal tool only.
    proxy = Gio.DBusProxy.new_for_bus_sync(
        Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None,
        NAME, PATH, INTERFACE, None,
    )
    last = None

    def update(*_):
        nonlocal last
        value = proxy.get_cached_property("Active") if proxy.get_name_owner() else None
        state = "unknown"
        if value is not None and value.get_type_string() == "b":
            state = "active" if value.get_boolean() else "inactive"
        if last != state:
            print(state, flush=True)
            last = state

    proxy.connect("g-properties-changed", update)
    proxy.connect("notify::g-name-owner", update)
    update()
    if "--once" not in sys.argv:
        GLib.MainLoop().run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except GLib.Error as error:
        sys.exit(f"Portal unavailable ({error.message})")
