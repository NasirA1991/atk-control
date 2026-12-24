"""Read-only title detection for linked games.

Steam activity logs are handled by game_steam_log. This module manages
observation lifetimes and the systemd scope fallback. A match can suggest
a profile but cannot initiate a mouse operation.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

logger = logging.getLogger(__name__)

STEAM_SCOPE_RE = re.compile(
    r"^app-steam-app([1-9][0-9]{0,19})-([1-9][0-9]{0,9})\.scope$"
)
STEAM_APP_ID_RE = re.compile(r"^[1-9][0-9]{0,19}$")
STEAM_SCOPE_PATTERN = "app-steam-app*.scope"
RESNAPSHOT_RETRY_SECONDS = 2
RESNAPSHOT_MAX_SECONDS = 60

STEAM_PROVIDER = "steam"
TITLE_CONNECTING = "connecting"
TITLE_WATCHING = "watching"
TITLE_UNAVAILABLE = "unavailable"
TITLE_UNKNOWN = "unknown"

MANAGER_NAME = "org.freedesktop.systemd1"
MANAGER_PATH = "/org/freedesktop/systemd1"
MANAGER_INTERFACE = "org.freedesktop.systemd1.Manager"
UNIT_INTERFACE = "org.freedesktop.systemd1.Unit"


@dataclass(frozen=True)
class TitleObservation:
    """One immutable view of Steam's currently running scopes."""

    state: str
    running: frozenset[str] = field(default_factory=frozenset)
    reason: str = ""
    eligible: frozenset[str] = frozenset()


@dataclass(frozen=True)
class TitleLink:
    """A linked local game that a title detector might identify."""

    provider: str
    provider_id: str
    title: str
    slot: int


@dataclass(frozen=True)
class TitleMatch:
    """The linked games present in one observation."""

    games: tuple[TitleLink, ...]
    slots: frozenset[int]

    @property
    def titles(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(game.title for game in self.games))

    @property
    def conflict(self) -> bool:
        return len(self.slots) > 1

    @property
    def detectable(self) -> bool:
        return bool(self.games)


def steam_app_id_from_scope(name: object) -> str | None:
    """Return a canonical AppID only for a valid Steam transient scope."""
    if not isinstance(name, str):
        return None
    match = STEAM_SCOPE_RE.fullmatch(name)
    if match is None:
        return None
    app_id, pid = int(match[1]), int(match[2])
    if app_id >= 2**64 or pid >= 2**31:
        return None
    return str(app_id)


def is_steam_app_id(value: object) -> bool:
    return (isinstance(value, str) and STEAM_APP_ID_RE.fullmatch(value) is not None
            and int(value) < 2**64)


def detectable_title(provider: object, provider_id: object) -> bool:
    if provider == "file" and isinstance(provider_id, str) and provider_id.startswith("file:/"):
        from .game_files import detectable_file
        return detectable_file(provider_id[5:])
    return provider == STEAM_PROVIDER and is_steam_app_id(provider_id)


def match_title_links(
    running: Iterable[str],
    links: Sequence[TitleLink],
) -> TitleMatch:
    """Match active game identifiers to the current enrollment's linked games."""
    active = set(running)
    games = tuple(
        sorted(
            (
                link
                for link in links
                if detectable_title(link.provider, link.provider_id) and link.provider_id in active
            ),
            key=lambda link: (link.title.casefold(), link.provider_id, link.slot),
        )
    )
    return TitleMatch(games=games, slots=frozenset(link.slot for link in games))


def _string_property(proxy: Gio.DBusProxy, name: str) -> str | None:
    value = proxy.get_cached_property(name)
    if value is None:
        return None
    try:
        result = value.unpack()
    except (TypeError, ValueError):
        return None
    return result if isinstance(result, str) else None


def _unit_running(proxy: Gio.DBusProxy) -> bool:
    return (
        _string_property(proxy, "LoadState") == "loaded"
        and _string_property(proxy, "ActiveState") == "active"
        and _string_property(proxy, "SubState") == "running"
    )


class SteamScopeObserver:
    """Watch systemd's user manager for Steam game scopes.

    The observer follows the manager name owner.  A manager restart is loss of
    evidence: the caller receives an unavailable/unknown state and must not
    treat the previous running set as a clean exit.  After a reconnect, the
    initial snapshot is a new baseline.
    """

    source_label = "steam-scopes"

    def __init__(
        self, on_change: Callable[[TitleObservation], None],
        *, wanted_app_ids: Callable[[], frozenset[str]] | None = None,
    ) -> None:
        self._wanted_app_ids = wanted_app_ids
        self.on_change = on_change
        self._running = False
        self._epoch = 0
        self._cancellable: Gio.Cancellable | None = None
        self._manager: Gio.DBusProxy | None = None
        self._connection: Gio.DBusConnection | None = None
        self._manager_signals: list[int] = []
        self._connection_signal: int | None = None
        self._owner: str | None = None
        self._units: dict[str, str] = {}
        self._unit_running: dict[str, bool] = {}
        self._unit_proxies: dict[str, Gio.DBusProxy] = {}
        self._unit_handlers: dict[str, int] = {}
        self._unit_pending: dict[str, object] = {}
        self._snapshot_serial = 0
        self._snapshot_ready = False
        self._snapshot_removed: set[str] = set()
        self._resnapshot_timer = 0
        self._retry_delay = RESNAPSHOT_RETRY_SECONDS
        self._last: TitleObservation | None = None

    # -- lifecycle ---------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._epoch += 1
        epoch = self._epoch
        self._cancellable = Gio.Cancellable()
        self._emit(TitleObservation(TITLE_CONNECTING))
        Gio.DBusProxy.new_for_bus(
            Gio.BusType.SESSION,
            Gio.DBusProxyFlags.DO_NOT_AUTO_START,
            None,
            MANAGER_NAME,
            MANAGER_PATH,
            MANAGER_INTERFACE,
            self._cancellable,
            self._manager_ready,
            epoch,
        )

    def stop(self) -> None:
        self._running = False
        self._epoch += 1
        self._cancel_resnapshot()
        self._retry_delay = RESNAPSHOT_RETRY_SECONDS
        if self._cancellable is not None:
            self._cancellable.cancel()
        if self._connection is not None and self._connection_signal is not None:
            try:
                self._connection.disconnect(self._connection_signal)
            except (TypeError, ValueError):
                pass
        if self._manager is not None:
            if self._owner is not None:
                try:
                    self._manager.call(
                        "Unsubscribe",
                        None,
                        Gio.DBusCallFlags.NONE,
                        -1,
                        None,
                        None,
                        None,
                    )
                except (GLib.Error, TypeError):
                    pass
            for signal_id in self._manager_signals:
                try:
                    self._manager.disconnect(signal_id)
                except (TypeError, ValueError):
                    pass
        self._manager_signals.clear()
        self._connection_signal = None
        self._manager = None
        self._connection = None
        self._cancellable = None
        self._owner = None
        self._clear_units()
        self._snapshot_ready = False
        self._last = None

    # -- manager lifecycle -------------------------------------------------
    def _manager_ready(self, _source, result, epoch) -> None:
        if not self._running or epoch != self._epoch:
            return
        try:
            proxy = Gio.DBusProxy.new_for_bus_finish(result)
        except GLib.Error as exc:
            if self._running and epoch == self._epoch:
                self._emit(
                    TitleObservation(
                        TITLE_UNAVAILABLE,
                        reason=f"The systemd user manager is unavailable: {exc.message}",
                    )
                )
            return
        if not self._running or epoch != self._epoch:
            return
        self._manager = proxy
        self._connection = proxy.get_connection()
        self._manager_signals = [
            proxy.connect("g-signal", self._manager_signal),
            proxy.connect("notify::g-name-owner", self._owner_changed),
        ]
        if self._connection is not None:
            self._connection_signal = self._connection.connect(
                "closed", self._connection_closed
            )
        self._owner = proxy.get_name_owner()
        if self._owner is None:
            self._emit(
                TitleObservation(
                    TITLE_UNAVAILABLE,
                    reason="The systemd user manager is not available.",
                )
            )
            return
        self._subscribe(epoch)

    def _owner_changed(self, _proxy, _pspec) -> None:
        if not self._running or self._manager is None:
            return
        owner = self._manager.get_name_owner()
        if owner == self._owner:
            return
        had_owner = self._owner is not None
        self._owner = owner
        self._retry_delay = RESNAPSHOT_RETRY_SECONDS
        self._epoch += 1
        self._cancel_resnapshot()
        self._snapshot_serial += 1
        self._clear_units()
        self._snapshot_ready = False
        if owner is None:
            self._emit(
                TitleObservation(
                    TITLE_UNAVAILABLE,
                    reason=(
                        "The systemd user manager connection was lost."
                        if had_owner
                        else "The systemd user manager is not available."
                    ),
                )
            )
            return
        self._emit(
            TitleObservation(
                TITLE_CONNECTING,
                reason="Reconnecting to the systemd user manager.",
            )
        )
        self._subscribe(self._epoch)

    def _subscribe(self, epoch: int) -> None:
        if not self._running or epoch != self._epoch or self._manager is None:
            return
        self._manager.call(
            "Subscribe",
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            self._cancellable,
            self._subscribe_ready,
            epoch,
        )

    def _subscribe_ready(self, proxy, result, epoch) -> None:
        if (
            not self._running
            or epoch != self._epoch
            or proxy is not self._manager
        ):
            return
        if proxy is None:
            return
        try:
            proxy.call_finish(result)
        except GLib.Error as exc:
            if "AlreadySubscribed" not in exc.message:
                self._emit(
                    TitleObservation(
                        TITLE_UNAVAILABLE,
                        reason=f"Could not subscribe to system signals: {exc.message}",
                    )
                )
                return
        self._initialize(epoch)

    def _initialize(self, epoch: int) -> None:
        if not self._running or self._manager is None or self._owner is None:
            return
        self._cancel_resnapshot()
        self._snapshot_serial += 1
        serial = self._snapshot_serial
        self._snapshot_ready = False
        self._snapshot_removed.clear()
        self._clear_units()
        self._manager.call(
            "ListUnitsByPatterns",
            GLib.Variant("(asas)", ([], [STEAM_SCOPE_PATTERN])),
            Gio.DBusCallFlags.NONE,
            -1,
            self._cancellable,
            self._units_ready,
            (epoch, serial),
        )

    def _wanted_scope(self, name: object) -> bool:
        app_id = steam_app_id_from_scope(name)
        return app_id is not None and (
            self._wanted_app_ids is None or app_id in self._wanted_app_ids()
        )

    def _units_ready(self, proxy, result, token) -> None:
        if not isinstance(token, tuple) or len(token) != 2:
            return
        epoch, serial = token
        if (
            not self._running
            or epoch != self._epoch
            or serial != self._snapshot_serial
            or proxy is not self._manager
        ):
            return
        if proxy is None:
            return
        try:
            reply = proxy.call_finish(result)
            units = reply.unpack()[0]
        except (GLib.Error, TypeError, ValueError) as exc:
            if self._running and epoch == self._epoch:
                self._clear_units()
                self._emit(
                    TitleObservation(
                        TITLE_UNAVAILABLE,
                        reason=f"Could not read Steam scopes from systemd: {exc}",
                    )
                )
                self._schedule_resnapshot()
            return
        listed: dict[str, str] = {}
        states: dict[str, bool] = {}
        for entry in units:
            if not isinstance(entry, tuple) or len(entry) < 10:
                continue
            name, _description, load, active, substate = entry[:5]
            path = entry[6]
            if not self._wanted_scope(name):
                continue
            if not isinstance(path, str):
                continue
            listed[path] = name
            states[path] = (
                load == "loaded" and active == "active" and substate == "running"
            )
        # Unit signals processed while this snapshot was in flight are merged
        # with the snapshot, not trusted as a newer whole-world view.
        for path, name in listed.items():
            if path in self._snapshot_removed:
                continue
            if path in self._units:
                continue
            self._track_unit(path, name)
            self._units[path] = name
            self._unit_running[path] = states[path]
        self._snapshot_removed.clear()
        self._snapshot_ready = True
        self._publish()

    # -- unit tracking -----------------------------------------------------
    def _manager_signal(self, _proxy, _sender, signal_name, parameters) -> None:
        if not self._running:
            return
        if signal_name not in ("UnitNew", "UnitRemoved"):
            return
        try:
            name, path = parameters.unpack()
        except (TypeError, ValueError):
            return
        if not isinstance(name, str) or not isinstance(path, str):
            return
        if not self._wanted_scope(name):
            return
        if signal_name == "UnitNew":
            self._snapshot_removed.discard(path)
            if path not in self._units:
                self._track_unit(path, name)
            self._units[path] = name
        else:
            if not self._snapshot_ready:
                self._snapshot_removed.add(path)
            self._forget_unit(path)
        if self._snapshot_ready:
            self._publish()

    def _track_unit(self, path: str, name: str) -> None:
        self._units[path] = name
        self._unit_running.setdefault(path, False)
        if path in self._unit_pending or path in self._unit_proxies:
            return
        if not self._running or self._manager is None:
            return
        ticket = object()
        self._unit_pending[path] = ticket
        Gio.DBusProxy.new_for_bus(
            Gio.BusType.SESSION,
            Gio.DBusProxyFlags.DO_NOT_AUTO_START
            | Gio.DBusProxyFlags.GET_INVALIDATED_PROPERTIES,
            None,
            MANAGER_NAME,
            path,
            UNIT_INTERFACE,
            self._cancellable,
            self._unit_ready,
            (self._epoch, path, name, ticket),
        )

    def _unit_ready(self, _source, result, token) -> None:
        if not isinstance(token, tuple) or len(token) != 4:
            return
        epoch, path, name, ticket = token
        if self._unit_pending.get(path) is not ticket:
            return
        if not self._running or epoch != self._epoch:
            return
        self._unit_pending.pop(path, None)
        try:
            proxy = Gio.DBusProxy.new_for_bus_finish(result)
        except GLib.Error:
            # A failed query is lost evidence, not a clean exit. Keep the
            # last verified state; the next valid signal or snapshot replaces it.
            logger.debug("could not inspect Steam scope %s", name, exc_info=True)
            self._schedule_resnapshot()
            return
        if (
            not self._running
            or epoch != self._epoch
            or self._units.get(path) != name
        ):
            return
        self._unit_proxies[path] = proxy
        self._unit_handlers[path] = proxy.connect(
            "g-properties-changed",
            lambda _proxy, changed, invalidated, unit_path=path: (
                self._unit_properties_changed(unit_path, changed, invalidated)
            ),
        )
        self._unit_running[path] = _unit_running(proxy)
        if self._snapshot_ready:
            self._publish()

    def _poll_unit(self, path: str) -> None:
        if not self._running:
            return
        proxy = self._unit_proxies.get(path)
        if proxy is None:
            return
        self._unit_running[path] = _unit_running(proxy)
        if self._snapshot_ready:
            self._publish()

    def _unit_properties_changed(self, path: str, changed, invalidated) -> None:
        names = {item for item in invalidated if isinstance(item, str)} if invalidated else set()
        # GET_INVALIDATED_PROPERTIES asks GDBusProxy to fetch a fresh value.
        # Do not read the old cache as a clean stop while that fetch is pending.
        if names & {"LoadState", "ActiveState", "SubState"}:
            self._schedule_resnapshot()
            return
        self._poll_unit(path)

    def _schedule_resnapshot(self) -> None:
        if (
            not self._running or self._manager is None or self._owner is None
            or self._resnapshot_timer
        ):
            return
        epoch = self._epoch
        self._resnapshot_timer = GLib.timeout_add_seconds(
            self._retry_delay, self._resnapshot, epoch
        )
        self._retry_delay = min(RESNAPSHOT_MAX_SECONDS, self._retry_delay * 2)

    def _resnapshot(self, epoch: int) -> bool:
        self._resnapshot_timer = 0
        if (
            not self._running or epoch != self._epoch
            or self._manager is None or self._owner is None
        ):
            return False
        self._initialize(epoch)
        return False

    def _cancel_resnapshot(self) -> None:
        timer = self._resnapshot_timer
        self._resnapshot_timer = 0
        if not timer:
            return
        try:
            GLib.source_remove(timer)
        except (GLib.Error, TypeError, ValueError):
            pass

    def _forget_unit(self, path: str) -> None:
        self._units.pop(path, None)
        self._unit_running.pop(path, None)
        self._unit_pending.pop(path, None)
        proxy = self._unit_proxies.pop(path, None)
        handler = self._unit_handlers.pop(path, None)
        if proxy is not None and handler is not None:
            try:
                proxy.disconnect(handler)
            except (TypeError, ValueError):
                pass

    def _clear_units(self) -> None:
        for path in list(self._units):
            self._forget_unit(path)
        self._unit_pending.clear()
        self._unit_proxies.clear()
        self._unit_handlers.clear()
        self._units.clear()
        self._unit_running.clear()
        self._snapshot_removed.clear()

    # -- observations ------------------------------------------------------
    def _running_apps(self) -> frozenset[str]:
        active: set[str] = set()
        for path, name in self._units.items():
            if not self._unit_running.get(path):
                continue
            app_id = steam_app_id_from_scope(name)
            if app_id is not None:
                active.add(app_id)
        return frozenset(active)

    def _publish(self) -> None:
        # A successful list can still be followed by a failing unit lookup.
        if self._snapshot_ready and not self._unit_pending and not self._resnapshot_timer:
            self._retry_delay = RESNAPSHOT_RETRY_SECONDS
        self._emit(TitleObservation(TITLE_WATCHING, self._running_apps()))

    def _connection_closed(self, *_args) -> None:
        if not self._running:
            return
        self._cancel_resnapshot()
        self._snapshot_serial += 1
        self._clear_units()
        self._snapshot_ready = False
        self._emit(
            TitleObservation(
                TITLE_UNKNOWN,
                reason="The session bus connection closed.",
            )
        )
        self._running = False
        self._epoch += 1

    def _emit(self, observation: TitleObservation) -> None:
        if not self._running or observation == self._last:
            return
        self._last = observation
        try:
            self.on_change(observation)
        except Exception:
            logger.exception("Steam scope observer callback failed")


@dataclass(frozen=True)
class TitleDetectionRule:
    """The current enrollment's opt-in and links, as decided by the app."""

    enabled: bool = False
    links: tuple[TitleLink, ...] = ()
    enrollment_id: str | None = None
    automatic: bool = False


@dataclass(frozen=True)
class TitleDetectionView:
    """A display-only view of observation state. It grants no hardware action."""

    enabled: bool
    observing: bool
    state: str
    reason: str
    source: str
    running: frozenset[str]
    match: TitleMatch
    link: bool
    eligible: frozenset[str] = frozenset()
    automatic: bool = False


TITLE_OFF = "off"
TITLE_DISCONNECTED = "disconnected"


class TitleDetectionController:
    """Own the opt-in observer and match it against linked games.

    The controller only observes.  A suggestion is an explicit user action in
    the session manager; this class never calls the worker, a launcher or a
    process-control API.  A source that was never available can fall back to a
    second source.  A source that was available and later fails is reported as
    lost; the controller does not silently reinterpret that as a game exit.
    """

    def __init__(
        self,
        *,
        rule_provider: Callable[[], TitleDetectionRule | None],
        on_change: Callable[[TitleDetectionView], None] | None = None,
        observer_factories: Sequence[
            Callable[
                [Callable[[TitleObservation], None], Callable[[], frozenset[str]]],
                Any,
            ]
        ] = (),
    ) -> None:
        self._rule_provider = rule_provider
        self._on_change = on_change
        self._factories = tuple(observer_factories)
        self._rule = TitleDetectionRule()
        self._wanted: frozenset[str] = frozenset()
        self._link = False
        self._observer: Any | None = None
        self._observer_token: object | None = None
        self._factory_index = 0
        self._state = TITLE_OFF
        self._reason = ""
        self._source = ""
        self._running: frozenset[str] = frozenset()
        self._match = TitleMatch((), frozenset())
        self._ever_watched = False
        self._baseline_pending = True
        self._baseline_running: frozenset[str] = frozenset()
        self._closed = False
        self._eligible: frozenset[str] = frozenset()
        self._last: TitleDetectionView | None = None

    @property
    def view(self) -> TitleDetectionView:
        return TitleDetectionView(
            enabled=bool(self._rule.enabled and self._rule.enrollment_id),
            observing=self._observer is not None,
            state=self._state,
            reason=self._reason,
            source=self._source,
            running=self._running,
            match=self._match,
            link=self._link,
            eligible=self._eligible,
            automatic=self._rule.automatic,
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop_observer()
        self._last = None

    def set_link(self, connected: bool) -> None:
        connected = bool(connected)
        if self._closed or connected == self._link:
            return
        self._link = connected
        self._refresh_observer()
        self._notify()

    def refresh_rule(self) -> None:
        if self._closed:
            return
        try:
            rule = self._rule_provider()
        except Exception:
            logger.exception("title-detection rule provider failed")
            rule = None
        if not isinstance(rule, TitleDetectionRule):
            rule = TitleDetectionRule()
        enabled = bool(rule.enabled and rule.enrollment_id)
        if not enabled:
            rule = TitleDetectionRule()
        previous = self._rule
        previous_wanted = self._wanted
        wanted = frozenset(
            link.provider_id for link in rule.links
            if detectable_title(link.provider, link.provider_id)
        )
        identity_changed = (
            rule.enabled != previous.enabled
            or rule.enrollment_id != previous.enrollment_id
        )
        added = wanted - previous_wanted
        self._rule = rule
        self._wanted = wanted
        if identity_changed or added:
            # Re-read the source for a changed enrollment or newly monitored
            # IDs. A running title is not guessed from the previous identity.
            if self._observer is not None and rule.automatic:
                self._state = TITLE_CONNECTING
                self._notify()
            self._stop_observer()
            self._last = None
        elif wanted != previous_wanted:
            # Removing a link or changing its slot/title must not discard live
            # evidence. The source may still report removed IDs; filter them.
            self._running &= wanted
            self._eligible &= wanted
            self._baseline_running &= wanted
        self._refresh_observer()
        if self._state == TITLE_WATCHING:
            fresh = self._running - self._baseline_running
            self._match = match_title_links(fresh, self._rule.links)
        else:
            self._match = TitleMatch((), frozenset())
        self._notify()

    # -- observer lifecycle ------------------------------------------------
    def _wanted_app_ids(self) -> frozenset[str]:
        return self._wanted

    def _refresh_observer(self) -> None:
        if self._closed:
            return
        should_observe = bool(
            self._rule.enabled and self._rule.enrollment_id and self._link and self._wanted
        )
        if not should_observe:
            self._stop_observer()
            if self._rule.enabled and self._rule.enrollment_id and not self._link:
                self._state = TITLE_DISCONNECTED
                self._reason = "Connect the saved mouse to detect games."
            else:
                self._state = TITLE_OFF
                self._reason = ""
            self._source = ""
            self._running = frozenset()
            self._match = TitleMatch((), frozenset())
            return
        if self._observer is None:
            self._start_factory(0)

    def _start_factory(self, index: int) -> None:
        self._factory_index = index
        self._state = TITLE_CONNECTING
        self._reason = ""
        self._source = ""
        self._running = frozenset()
        self._match = TitleMatch((), frozenset())
        self._ever_watched = False
        self._baseline_pending = True
        self._baseline_running = frozenset()
        if index >= len(self._factories):
            self._state = TITLE_UNAVAILABLE
            self._reason = "No local title detection source is available."
            self._notify()
            return
        factory = self._factories[index]
        token = object()
        self._observer_token = token

        def on_observation(observation: TitleObservation) -> None:
            self._on_observation(token, observation)

        try:
            observer = factory(on_observation, self._wanted_app_ids)
        except Exception as exc:
            logger.exception("title detection source failed to start")
            self._observer_token = None
            self._state = TITLE_UNAVAILABLE
            self._reason = f"The title detection source could not start: {exc}"
            self._notify()
            return
        self._observer = observer
        self._source = str(getattr(observer, "source_label", ""))
        try:
            observer.start()
        except Exception as exc:
            logger.exception("title detection source failed to start")
            self._observer = None
            self._observer_token = None
            self._state = TITLE_UNAVAILABLE
            self._reason = f"The title detection source could not start: {exc}"
            self._notify()

    def _stop_observer(self) -> None:
        observer = self._observer
        self._observer = None
        self._observer_token = None
        self._eligible = frozenset()
        if observer is not None:
            try:
                observer.stop()
            except Exception:
                logger.exception("title detection source failed to stop")
        self._ever_watched = False
        self._baseline_pending = True
        self._baseline_running = frozenset()

    def _on_observation(self, token: object, observation: TitleObservation) -> None:
        if (
            self._closed
            or self._observer is None
            or token is not self._observer_token
            or observation.state not in {
                TITLE_CONNECTING,
                TITLE_WATCHING,
                TITLE_UNAVAILABLE,
                TITLE_UNKNOWN,
            }
        ):
            return
        if (
            observation.state == TITLE_UNAVAILABLE
            and not self._ever_watched
            and self._factory_index + 1 < len(self._factories)
        ):
            self._stop_observer()
            self._start_factory(self._factory_index + 1)
            return
        if observation.state == TITLE_WATCHING:
            self._ever_watched = True
            self._state = TITLE_WATCHING
            self._running = observation.running & self._wanted
            self._eligible = observation.eligible & self._running
            if self._baseline_pending:
                # Titles already active when a source attaches are not a new
                # launch.  Let one fresh transition establish the baseline.
                self._baseline_pending = False
                self._baseline_running = self._running
                self._match = TitleMatch((), frozenset())
            else:
                self._baseline_running = self._baseline_running & self._running
                fresh = self._running - self._baseline_running
                self._match = match_title_links(fresh, self._rule.links)
        else:
            self._baseline_pending = True
            self._baseline_running = frozenset()
            self._state = observation.state
            self._running = frozenset()
            self._eligible = frozenset()
            self._match = TitleMatch((), frozenset())
        self._reason = observation.reason
        self._notify()

    def _notify(self) -> None:
        if self._closed:
            return
        view = self.view
        if view == self._last:
            return
        self._last = view
        if self._on_change is not None:
            try:
                self._on_change(view)
            except Exception:
                logger.exception("title detection view callback failed")
