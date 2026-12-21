"""Display-only hints for games without a title match. No worker or session access."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path

from gi.repository import Gio, GLib

from .game_mode import GAMEMODE_ACTIVE, GameModeObserver

POWER_SERVICE = "org.freedesktop.UPower.PowerProfiles"
POWER_PATH = "/org/freedesktop/UPower/PowerProfiles"
HOLD_REASON = "Launched with CachyOS game-performance utility"


def game_performance_active(holds: object) -> bool:
    """A system-wide hint only. The application ID can name a wrapper."""
    return isinstance(holds, list) and any(
        isinstance(item, dict)
        and item.get("Profile") == "performance"
        and item.get("Reason") == HOLD_REASON
        and isinstance(item.get("ApplicationId"), str)
        and bool(item["ApplicationId"].strip())
        for item in holds
    )


FALCON_STATUS = Path("/var/lib/falcond/status")
FALCON_UNIT = "/org/freedesktop/systemd1/unit/falcond_2eservice"


def falcon_active(path: Path, state: object, started_us: object) -> bool:
    """The persistent report must belong to the currently running service."""
    if state != "active" or type(started_us) is not int or started_us <= 0:
        return False
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_size > 65536
                    or info.st_mtime_ns < started_us * 1000):
                return False
            data = os.read(fd, 65537)
        finally:
            os.close(fd)
    except OSError:
        return False
    lines = data.splitlines()
    profiles = [line.split(b":", 1)[1].strip() for line in lines if line.startswith(b"ACTIVE_PROFILE:")]
    return (len(data) == info.st_size and b"CURRENT_STATUS:" in lines and len(profiles) == 1
            and profiles[0].lower() not in (b"", b"none", b"(none)", b"unknown"))


class GameHints:
    """Observe existing services only while the Game Profiles page is open."""

    def __init__(self, changed: Callable[[], None]) -> None:
        self.changed = changed
        self.portal = GameModeObserver(lambda obs: self._update("GameMode", obs.state == GAMEMODE_ACTIVE))
        self.pending: Gio.Cancellable | None = None
        self.proxies: dict[str, Gio.DBusProxy] = {}
        self.handlers: list[tuple[Gio.DBusProxy, int]] = []
        self.monitor: Gio.FileMonitor | None = None
        self.sources: set[str] = set()

    def start(self) -> None:
        if self.pending is not None:
            return
        self.pending = Gio.Cancellable()
        self.portal.start()
        self._observe(POWER_SERVICE, POWER_PATH, POWER_SERVICE)
        if FALCON_STATUS.parent.is_dir():
            try:
                self.monitor = Gio.File.new_for_path(str(FALCON_STATUS)).monitor_file(
                    Gio.FileMonitorFlags.WATCH_MOVES, self.pending
                )
            except GLib.Error:
                return
            self.monitor.connect("changed", self._file_changed)
            self._observe("org.freedesktop.systemd1", FALCON_UNIT, "org.freedesktop.systemd1.Unit")

    def _observe(self, name: str, path: str, interface: str) -> None:
        Gio.DBusProxy.new_for_bus(
            Gio.BusType.SYSTEM, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None,
            name, path, interface, self.pending, self._ready, self.pending,
        )

    def stop(self) -> None:
        if self.pending is None:
            return
        self.pending.cancel()
        self.pending = None
        self.portal.stop()
        if self.monitor is not None:
            self.monitor.cancel()
            self.monitor = None
        for proxy, handler in self.handlers:
            proxy.disconnect(handler)
        self.handlers.clear()
        self.proxies.clear()
        self.sources.clear()

    def _ready(self, _source, result, token) -> None:
        if self.pending is None or token is not self.pending:
            return
        try:
            proxy = Gio.DBusProxy.new_for_bus_finish(result)
        except GLib.Error:
            return
        self.proxies[proxy.get_object_path()] = proxy
        for signal in ("g-properties-changed", "notify::g-name-owner"):
            self.handlers.append((proxy, proxy.connect(signal, self._refresh)))
        self._refresh(proxy)

    def _file_changed(self, monitor, *_args) -> None:
        proxy = self.proxies.get(FALCON_UNIT)
        if monitor is self.monitor and proxy is not None:
            self._refresh(proxy)

    def _refresh(self, proxy, *_args) -> None:
        path = proxy.get_object_path()
        if self.pending is None or path not in self.proxies or self.proxies[path] is not proxy:
            return

        def value(name: str, signature: str):
            prop = proxy.get_cached_property(name) if proxy.get_name_owner() else None
            return prop.unpack() if prop is not None and prop.get_type_string() == signature else None

        if path == POWER_PATH:
            self._update("game-performance", game_performance_active(value("ActiveProfileHolds", "aa{sv}")))
        elif path == FALCON_UNIT:
            self._update("falcond", falcon_active(
                FALCON_STATUS, value("ActiveState", "s"), value("ActiveEnterTimestamp", "t")
            ))

    def _update(self, name: str, active: bool) -> None:
        if self.pending is None or (name in self.sources) == active:
            return
        if active:
            self.sources.add(name)
        else:
            self.sources.discard(name)
        self.changed()
