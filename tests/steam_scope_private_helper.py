"""Private-session-bus check for the production Steam scope observer.

Run through ``dbus-run-session -- python3 tests/steam_scope_private_helper.py``.
The helper owns a fake ``org.freedesktop.systemd1`` user manager and drives
scope creation, property changes, removal and owner loss.  It never runs a
real service, Steam or a game and never touches a mouse.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gi  # noqa: E402

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from atk_control.game_detection import (  # noqa: E402
    MANAGER_INTERFACE,
    MANAGER_NAME,
    MANAGER_PATH,
    SteamScopeObserver,
)

UNIT_INTERFACE = "org.freedesktop.systemd1.Unit"
MANAGER_XML = f"""<node><interface name="{MANAGER_INTERFACE}">
<method name="Subscribe"/>
<method name="Unsubscribe"/>
<method name="ListUnitsByPatterns">
  <arg type="as" direction="in" name="states"/>
  <arg type="as" direction="in" name="patterns"/>
  <arg type="a(ssssssouso)" direction="out" name="units"/>
</method>
<signal name="UnitNew"><arg type="s"/><arg type="o"/></signal>
<signal name="UnitRemoved"><arg type="s"/><arg type="o"/></signal>
</interface></node>"""
UNIT_XML = f"""<node><interface name="{UNIT_INTERFACE}">
<property name="LoadState" type="s" access="read"/>
<property name="ActiveState" type="s" access="read"/>
<property name="SubState" type="s" access="read"/>
</interface></node>"""


@dataclass
class FakeUnit:
    name: str
    path: str
    load: str = "loaded"
    active: str = "active"
    sub: str = "running"


class FakeManager:
    def __init__(self, connection: Gio.DBusConnection) -> None:
        self.connection = connection
        self.units: dict[str, FakeUnit] = {}
        self.registrations: dict[str, int] = {}
        self.subscribed = False
        self.owner_id: int | None = None
        self.counter = 0

    def own(self) -> None:
        if self.owner_id is None:
            self.owner_id = Gio.bus_own_name_on_connection(
                self.connection, MANAGER_NAME, Gio.BusNameOwnerFlags.NONE, None, None
            )

    def unown(self) -> None:
        if self.owner_id is not None:
            Gio.bus_unown_name(self.owner_id)
            self.owner_id = None

    def add(self, name: str, *, load="loaded", active="active", sub="running") -> FakeUnit:
        self.counter += 1
        path = f"/org/freedesktop/systemd1/unit/fake{self.counter}"
        unit = FakeUnit(name, path, load, active, sub)
        self.units[path] = unit
        self._register(unit)
        self.connection.emit_signal(
            None,
            MANAGER_PATH,
            MANAGER_INTERFACE,
            "UnitNew",
            GLib.Variant("(so)", (name, path)),
        )
        return unit

    def remove(self, unit: FakeUnit) -> None:
        self.units.pop(unit.path, None)
        registration = self.registrations.pop(unit.path, None)
        if registration is not None:
            self.connection.unregister_object(registration)
        self.connection.emit_signal(
            None,
            MANAGER_PATH,
            MANAGER_INTERFACE,
            "UnitRemoved",
            GLib.Variant("(so)", (unit.name, unit.path)),
        )

    def set_state(self, unit: FakeUnit, *, load: str, active: str, sub: str) -> None:
        unit.load, unit.active, unit.sub = load, active, sub
        self.connection.emit_signal(
            None,
            unit.path,
            "org.freedesktop.DBus.Properties",
            "PropertiesChanged",
            GLib.Variant(
                "(sa{sv}as)",
                (
                    UNIT_INTERFACE,
                    {
                        "LoadState": GLib.Variant("s", load),
                        "ActiveState": GLib.Variant("s", active),
                        "SubState": GLib.Variant("s", sub),
                    },
                    [],
                ),
            ),
        )

    def _register(self, unit: FakeUnit) -> None:
        if unit.path in self.registrations:
            return
        node = Gio.DBusNodeInfo.new_for_xml(UNIT_XML)
        attributes = {
            "LoadState": "load",
            "ActiveState": "active",
            "SubState": "sub",
        }
        registration = self.connection.register_object(
            unit.path,
            node.lookup_interface(UNIT_INTERFACE),
            None,
            lambda _conn, _sender, _path, _iface, prop, unit=unit: GLib.Variant(
                "s", getattr(unit, attributes[prop])
            ),
            None,
        )
        self.registrations[unit.path] = registration

    def list_units(self) -> list[tuple]:
        return [
            (
                unit.name,
                unit.name,
                unit.load,
                unit.active,
                unit.sub,
                "",
                unit.path,
                0,
                "",
                "/",
            )
            for unit in self.units.values()
        ]

    def handle(self, connection, sender, path, iface, method, params, invocation) -> None:
        if method == "Subscribe":
            self.subscribed = True
            invocation.return_value(None)
        elif method == "Unsubscribe":
            self.subscribed = False
            invocation.return_value(None)
        elif method == "ListUnitsByPatterns":
            invocation.return_value(
                GLib.Variant("(a(ssssssouso))", (self.list_units(),))
            )
        else:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod", method
            )


class Driver:
    def __init__(self, manager: FakeManager) -> None:
        self.manager = manager
        self.observer: SteamScopeObserver | None = None
        self.observations: list[tuple[str, frozenset[str], str]] = []
        self.stage = 0
        self.baseline: FakeUnit | None = None
        self.first: FakeUnit | None = None
        self.second: FakeUnit | None = None
        self.ephemeral: FakeUnit | None = None
        self.loop = GLib.MainLoop()
        self.failed = False

    def observe(self, observation) -> None:
        self.observations.append((observation.state, observation.running, observation.reason))
        print(
            "observed",
            observation.state,
            ",".join(sorted(observation.running)) or "-",
            observation.reason,
            flush=True,
        )
        if self.failed:
            return
        if self.observer is None:
            return
        if self.stage == 0 and observation.state == "watching" and observation.running == frozenset({"2070"}):
            self.stage = 1
            self.first = self.manager.add("app-steam-app730-101.scope")
        elif self.stage == 1 and observation.running == frozenset({"730", "2070"}):
            self.stage = 2
            self.second = self.manager.add("app-steam-app730-102.scope")
            GLib.timeout_add(100, self.step_remove_first)
            GLib.timeout_add(250, self.step_deactivate_second)
        elif self.stage == 3 and observation.running == frozenset({"2070"}):
            self.stage = 4
            self.manager.remove(self.second)
            GLib.timeout_add(100, self.manager.unown)
        elif self.stage == 5 and observation.state == "watching" and observation.running == frozenset({"2070"}):
            self.stage = 6
            self.manager.remove(self.baseline)
        elif self.stage == 6 and observation.running == frozenset():
            self.stage = 7
            self.ephemeral = self.manager.add(
                "app-steam-app1234-201.scope",
                load="loaded",
                active="inactive",
                sub="dead",
            )
            GLib.timeout_add(150, self.step_activate_ephemeral)
        elif self.stage == 7 and observation.running == frozenset({"1234"}):
            self.stage = 8
            self.manager.remove(self.ephemeral)
        elif self.stage == 8 and observation.running == frozenset():
            self.finish()

    def step_remove_first(self) -> bool:
        if self.first is not None:
            self.manager.remove(self.first)
        return False

    def step_deactivate_second(self) -> bool:
        if self.second is not None:
            self.manager.set_state(
                self.second, load="loaded", active="inactive", sub="dead"
            )
            self.stage = 3
        return False

    def step_activate_ephemeral(self) -> bool:
        if self.ephemeral is not None:
            self.manager.set_state(
                self.ephemeral, load="loaded", active="active", sub="running"
            )
        return False

    def on_owner_lost(self) -> None:
        self.stage = 5
        self.manager.own()

    def finish(self) -> None:
        print("ok", flush=True)
        self.loop.quit()

    def fail(self, message: str) -> None:
        self.failed = True
        print(f"ERROR: {message}", flush=True)
        self.loop.quit()


def main() -> int:
    try:
        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as exc:
        print(f"ERROR: no private session bus: {exc.message}", flush=True)
        return 1
    manager = FakeManager(connection)
    node = Gio.DBusNodeInfo.new_for_xml(MANAGER_XML)
    connection.register_object(
        MANAGER_PATH,
        node.lookup_interface(MANAGER_INTERFACE),
        manager.handle,
        None,
        None,
    )
    manager.own()
    driver = Driver(manager)
    driver.baseline = manager.add("app-steam-app2070-99.scope")
    driver.observer = SteamScopeObserver(driver.observe)

    # The fake manager's name owner is watched by the observer.  When it goes
    # away, the observer must report loss and then re-baseline on return.
    def watch_owner(*_args):
        if driver.stage == 4 and manager.owner_id is None:
            driver.on_owner_lost()
        return True

    GLib.timeout_add(50, watch_owner)
    GLib.timeout_add(150, driver.observer.start)
    GLib.timeout_add(15000, lambda: (driver.fail("timed out"), False)[1])
    driver.loop.run()
    driver.observer.stop()
    if driver.failed:
        return 1
    if not manager.subscribed:
        driver.fail("manager was never subscribed")
    if not any(
        state == "watching" and running == frozenset({"730", "2070"})
        for state, running, _ in driver.observations
    ):
        driver.fail("overlapping scopes were not reported together")
    if not any(state == "unavailable" for state, _, _ in driver.observations):
        driver.fail("manager owner loss was not reported")
    return 1 if driver.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
