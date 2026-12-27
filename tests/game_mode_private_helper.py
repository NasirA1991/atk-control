"""Private-session-bus check for the production GameMode observer.

Run through ``dbus-run-session -- python3 tests/game_mode_private_helper.py``.
The helper owns a fake version-4 portal and drives Active/version, owner loss
and owner return.  It contains no GTK code and never touches a real mouse.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gi  # noqa: E402

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from atk_control.game_mode import GameModeObserver  # noqa: E402

PORTAL = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
IFACE = "org.freedesktop.portal.GameMode"
XML = f"""<node><interface name="{IFACE}">
<property name="version" type="u" access="read"/>
<property name="Active" type="b" access="read"/>
</interface></node>"""

state = {"version": 4, "Active": False}
connection = None
name_id: int | None = None
observer: GameModeObserver | None = None
loop = GLib.MainLoop()
observed: list[tuple[str, int | None]] = []
failed = False
steps: list[tuple[str, object]] = []


def fail(message: str) -> None:
    global failed
    if failed:
        return
    failed = True
    print(f"ERROR: {message}", flush=True)
    loop.quit()


def get_property(*args):
    name = args[4]
    if name == "Active":
        return GLib.Variant("b", bool(state["Active"]))
    if name == "version":
        return GLib.Variant("u", int(state["version"]))
    return None


def on_observation(observation) -> None:
    print(f"observed {observation.state} v={observation.version} {observation.reason}", flush=True)
    observed.append((observation.state, observation.version))
    if not steps:
        return
    expected, action = steps.pop(0)
    if observation.state != expected:
        steps.insert(0, (expected, action))
        return
    action()
    if not steps:
        succeed()


def own() -> None:
    global name_id
    if name_id is None:
        name_id = Gio.bus_own_name_on_connection(
            connection, PORTAL, Gio.BusNameOwnerFlags.NONE, None, None
        )


def unown() -> None:
    global name_id
    if name_id is not None:
        Gio.bus_unown_name(name_id)
        name_id = None


def emit_changed(*, active=None, version=None) -> None:
    changed = {}
    if active is not None:
        state["Active"] = bool(active)
        changed["Active"] = GLib.Variant("b", bool(active))
    if version is not None:
        state["version"] = int(version)
        changed["version"] = GLib.Variant("u", int(version))
    connection.emit_signal(
        None,
        PATH,
        "org.freedesktop.DBus.Properties",
        "PropertiesChanged",
        GLib.Variant("(sa{sv}as)", (IFACE, changed, [])),
    )


def succeed() -> None:
    if observer is not None:
        observer.stop()
    GLib.idle_add(lambda: (loop.quit(), False)[1])


def start_observer() -> None:
    global observer
    observer = GameModeObserver(on_observation)
    observer.start()


def main() -> int:
    global connection
    try:
        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as exc:
        print(f"ERROR: no private session bus: {exc.message}", flush=True)
        return 1
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    connection.register_object(
        PATH, node.lookup_interface(IFACE), None, get_property, None
    )
    steps.extend([
        ("unavailable", own),
        ("inactive", lambda: emit_changed(active=True)),
        ("active", lambda: emit_changed(version=3)),
        ("unavailable", lambda: emit_changed(version=4, active=False)),
        ("inactive", unown),
        ("unknown", lambda: (state.update(Active=True), own())),
        ("active", lambda: None),
    ])
    GLib.timeout_add(150, start_observer)
    GLib.timeout_add(15000, lambda: (fail("timed out"), False)[1])
    loop.run()
    unown()
    if not failed and steps:
        fail(f"expected {steps[0][0]} but observed {observed}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
