"""Asynchronous, opt-in observation of the shared GameMode portal."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

logger = logging.getLogger(__name__)

PORTAL_NAME = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
GAMEMODE_INTERFACE = "org.freedesktop.portal.GameMode"
MINIMUM_VERSION = 4
PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"

# States deliberately distinguish "no games running" from "we lost the source".
# A missing portal, an owner change and an invalidated property are all unknown
# evidence and must never be read as an inactive GameMode session.
GAMEMODE_CONNECTING = "connecting"
GAMEMODE_INACTIVE = "inactive"
GAMEMODE_ACTIVE = "active"
GAMEMODE_UNKNOWN = "unknown"
GAMEMODE_UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class GameModeObservation:
    state: str
    version: int | None = None
    reason: str = ""


def interpret_properties(
    properties: object, *, version: object = None
) -> GameModeObservation:
    """Validate the version/Active contract without trusting an inferred value.

    Portal versions before 4 do not expose Active.  This function is kept
    separate from the bus code so tests can cover the important failures.
    """
    if version is None and isinstance(properties, dict):
        version = properties.get("version")
    if (
        not isinstance(version, int)
        or isinstance(version, bool)
        or version < MINIMUM_VERSION
    ):
        return GameModeObservation(
            GAMEMODE_UNAVAILABLE,
            version if isinstance(version, int) and not isinstance(version, bool) else None,
            "The GameMode portal does not expose version 4 or later.",
        )
    if not isinstance(properties, dict):
        return GameModeObservation(
            GAMEMODE_UNAVAILABLE,
            version,
            "The GameMode portal did not return its properties.",
        )
    active = properties.get("Active")
    if not isinstance(active, bool):
        return GameModeObservation(
            GAMEMODE_UNAVAILABLE,
            version,
            "The GameMode portal did not expose a boolean Active property.",
        )
    return GameModeObservation(
        GAMEMODE_ACTIVE if active else GAMEMODE_INACTIVE, version
    )


class GameModeObserver:
    """Watch the portal without polling and without starting it.

    The observer is created only when automatic switching has been enabled by
    the user.  It never calls the portal's unauthenticated Set method and does
    not expose any title, PID or owner: the portal's Active value is a shared
    client latch.
    """

    def __init__(self, on_change: Callable[[GameModeObservation], None]) -> None:
        self.on_change = on_change
        self._proxy: Gio.DBusProxy | None = None
        self._connection: Gio.DBusConnection | None = None
        self._cancellable: Gio.Cancellable | None = None
        self._signal_ids: list[int] = []
        self._connection_signal_id: int | None = None
        self._running = False
        self._initialized = False
        self._owner: str | None = None
        self._version: int | None = None
        self._refresh_id = 0
        self._epoch = 0
        self._last: GameModeObservation | None = None

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._epoch += 1
        epoch = self._epoch
        self._initialized = False
        self._last = None
        self._emit(GameModeObservation(GAMEMODE_CONNECTING))
        self._cancellable = Gio.Cancellable()
        Gio.DBusProxy.new_for_bus(
            Gio.BusType.SESSION,
            Gio.DBusProxyFlags.DO_NOT_AUTO_START,
            None,
            PORTAL_NAME,
            PORTAL_PATH,
            GAMEMODE_INTERFACE,
            self._cancellable,
            self._proxy_ready,
            epoch,
        )

    def stop(self) -> None:
        self._running = False
        self._epoch += 1
        if self._cancellable is not None:
            self._cancellable.cancel()
        if self._proxy is not None:
            for signal_id in self._signal_ids:
                try:
                    self._proxy.disconnect(signal_id)
                except (TypeError, ValueError):
                    pass
        if self._connection is not None and self._connection_signal_id is not None:
            try:
                self._connection.disconnect(self._connection_signal_id)
            except (TypeError, ValueError):
                pass
        self._signal_ids.clear()
        self._connection_signal_id = None
        self._proxy = None
        self._connection = None
        self._cancellable = None
        self._initialized = False
        self._owner = None
        self._version = None
        self._last = None

    @property
    def running(self) -> bool:
        return self._running

    # -- emission ----------------------------------------------------------
    def _emit(self, observation: GameModeObservation) -> None:
        if not self._running or observation == self._last:
            return
        self._last = observation
        try:
            self.on_change(observation)
        except Exception:
            logger.exception("GameMode observer callback failed")

    # -- bus callbacks -----------------------------------------------------
    def _proxy_ready(self, _source, result, epoch=None) -> None:
        if not self._running or epoch != self._epoch:
            return
        try:
            proxy = Gio.DBusProxy.new_for_bus_finish(result)
        except GLib.Error as exc:
            if self._running and epoch == self._epoch:
                self._emit(GameModeObservation(
                    GAMEMODE_UNAVAILABLE,
                    reason=f"The GameMode portal is not available: {exc.message}",
                ))
            return
        if not self._running or epoch != self._epoch:
            return
        self._proxy = proxy
        self._connection = proxy.get_connection()
        self._signal_ids = [
            proxy.connect("g-properties-changed", self._properties_changed),
            proxy.connect("notify::g-name-owner", self._name_owner_changed),
        ]
        if self._connection is not None:
            self._connection_signal_id = self._connection.connect(
                "closed", self._connection_closed
            )
        self._owner = proxy.get_name_owner()
        self._refresh()

    def _refresh(self) -> None:
        if not self._running or self._connection is None:
            return
        if not self._owner:
            self._emit(GameModeObservation(
                GAMEMODE_UNAVAILABLE,
                reason="The GameMode portal is not available.",
            ))
            return
        self._refresh_id += 1
        refresh_id = self._refresh_id
        epoch = self._epoch
        # Address the observed unique owner, not the well-known name: a portal
        # stop during this call must not D-Bus-activate a replacement.
        self._connection.call(
            self._owner,
            PORTAL_PATH,
            PROPERTIES_INTERFACE,
            "GetAll",
            GLib.Variant("(s)", (GAMEMODE_INTERFACE,)),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            self._cancellable,
            self._properties_ready,
            (refresh_id, epoch),
        )

    def _properties_ready(self, connection, result, token) -> None:
        if not isinstance(token, tuple) or len(token) != 2:
            return
        refresh_id, epoch = token
        if (
            not self._running
            or epoch != self._epoch
            or refresh_id != self._refresh_id
        ):
            return
        try:
            reply = connection.call_finish(result)
            full = reply.unpack()
            properties = full[0] if isinstance(full, tuple) and full else {}
        except GLib.Error as exc:
            if self._running and refresh_id == self._refresh_id:
                self._initialized = False
                self._emit(GameModeObservation(
                    GAMEMODE_UNKNOWN,
                    reason=f"The GameMode portal properties are unknown: {exc.message}",
                ))
            return
        observation = interpret_properties(properties)
        if self._owner is None:
            return
        self._version = observation.version
        self._initialized = observation.state in (
            GAMEMODE_ACTIVE, GAMEMODE_INACTIVE
        )
        self._emit(observation)

    def _properties_changed(self, _proxy, changed, invalidated) -> None:
        if not self._running:
            return
        try:
            values = changed.unpack()
        except (TypeError, ValueError):
            values = {}
        if "version" in values:
            # The interface contract changed.  Do not infer Active from an
            # old version; re-read the complete current property set.
            self._refresh()
            return
        if "Active" in values:
            value = values.get("Active")
            version = self._version
            if version is None:
                self._refresh()
                return
            if isinstance(value, bool):
                self._emit(GameModeObservation(
                    GAMEMODE_ACTIVE if value else GAMEMODE_INACTIVE, version
                ))
            else:
                self._initialized = False
                self._emit(GameModeObservation(
                    GAMEMODE_UNKNOWN,
                    reason="The GameMode portal returned an invalid Active value.",
                ))
            return
        if invalidated and ("Active" in invalidated or "version" in invalidated):
            self._initialized = False
            self._emit(GameModeObservation(
                GAMEMODE_UNKNOWN,
                reason="The GameMode portal invalidated its state.",
            ))

    def _name_owner_changed(self, _proxy, _pspec) -> None:
        if not self._running or self._proxy is None:
            return
        owner = self._proxy.get_name_owner()
        if owner == self._owner:
            return
        self._owner = owner
        self._initialized = False
        self._version = None
        self._refresh_id += 1
        if owner is None:
            self._emit(GameModeObservation(
                GAMEMODE_UNKNOWN,
                reason="The GameMode portal lost its owner.",
            ))
            return
        self._emit(GameModeObservation(
            GAMEMODE_CONNECTING,
            reason="The GameMode portal is reconnecting.",
        ))
        self._refresh()

    def _connection_closed(self, *_args) -> None:
        if not self._running:
            return
        self._initialized = False
        self._emit(GameModeObservation(
            GAMEMODE_UNKNOWN,
            reason="The session bus connection closed.",
        ))
