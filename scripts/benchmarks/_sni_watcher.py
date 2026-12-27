#!/usr/bin/env python3
"""Minimal private-session StatusNotifierWatcher used by the benchmark harness."""

from __future__ import annotations

import gi

gi.require_version("Gio", "2.0")

from gi.repository import Gio, GLib  # noqa: E402

INTERFACE_XML = """
<node>
  <interface name="org.kde.StatusNotifierWatcher">
    <method name="RegisterStatusNotifierItem">
      <arg type="s" direction="in"/>
    </method>
    <method name="RegisterStatusNotifierHost">
      <arg type="s" direction="in"/>
    </method>
    <method name="RegisteredStatusNotifierItems">
      <arg type="as" direction="out"/>
    </method>
    <method name="IsStatusNotifierHostRegistered">
      <arg type="b" direction="out"/>
    </method>
    <method name="ProtocolVersion">
      <arg type="i" direction="out"/>
    </method>
  </interface>
</node>
"""


class Watcher:
    def __init__(self) -> None:
        self.items: list[str] = []

    def call(
        self,
        _connection,
        _sender,
        _path,
        _interface,
        method,
        parameters,
        invocation,
    ) -> None:
        if method == "RegisterStatusNotifierItem":
            # The benchmark only needs the registration timing and success.
            # Do not print the bus name because it includes the application PID.
            self.items.append(str(parameters.unpack()[0]))
            print("registered", flush=True)
            invocation.return_value(None)
        elif method == "RegisteredStatusNotifierItems":
            invocation.return_value(GLib.Variant("(as)", (self.items,)))
        elif method == "IsStatusNotifierHostRegistered":
            invocation.return_value(GLib.Variant("(b)", (True,)))
        elif method == "ProtocolVersion":
            invocation.return_value(GLib.Variant("(i)", (0,)))
        else:
            invocation.return_value(None)


def main() -> int:
    connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    node = Gio.DBusNodeInfo.new_for_xml(INTERFACE_XML)
    interface = node.interfaces[0]
    watcher = Watcher()
    connection.register_object(
        "/StatusNotifierWatcher", interface, watcher.call, None, None
    )

    def acquired(_connection, _name) -> None:
        print("ready", flush=True)

    def lost(_connection, _name) -> None:
        print("name-lost", flush=True)

    Gio.bus_own_name_on_connection(
        connection,
        "org.kde.StatusNotifierWatcher",
        Gio.BusNameOwnerFlags.NONE,
        acquired,
        lost,
    )
    GLib.MainLoop().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
