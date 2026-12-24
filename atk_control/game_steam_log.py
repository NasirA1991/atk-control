"""Event-driven observation of Steam's local game-process activity.

The Steam client writes a private, undocumented activity log.  This module
reads only the narrow AppID/PID event prefix from new lines; it never retains,
logs or exposes launch commands.  It watches the log with Gio and tracks known
PIDs with pidfds, so there is no periodic process scan.  At initial attach a
bounded log tail is replayed only to establish the already-running baseline;
it never prompts or creates a launch event.  This is observation evidence,
not proof of which game window is visible or focused.
"""

from __future__ import annotations

import logging
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("GLibUnix", "2.0")
from gi.repository import Gio, GLib, GLibUnix  # noqa: E402

from .game_detection import (  # noqa: E402
    TITLE_CONNECTING,
    TITLE_UNAVAILABLE,
    TITLE_UNKNOWN,
    TITLE_WATCHING,
    TitleObservation,
)

logger = logging.getLogger(__name__)

LOG_FILENAME = "gameprocess_log.txt"
SOURCE_STEAM_LOG = "steam-log"
CONFIRM_SECONDS = 1.0
MAX_LINE_BYTES = 256 * 1024
MAX_READ_BYTES = 4 * 1024 * 1024
MAX_BASELINE_BYTES = 1024 * 1024
MAX_TRACKED_PIDS = 512
_MAX_PROC_BYTES = 8192

_TIMESTAMP = rb"\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\]"
_EVENT_RE = re.compile(
    _TIMESTAMP
    + rb" AppID ([0-9]{1,20}) (adding|no longer tracking) PID ([0-9]{1,10})\b"
)


@dataclass(frozen=True)
class SteamActivity:
    """One accepted event, with no launch-command suffix."""

    action: str
    app_id: str
    pid: int


def parse_activity_line(line: bytes) -> SteamActivity | None:
    """Parse only a timestamped AppID/PID prefix from one log line."""
    match = _EVENT_RE.match(line)
    if match is None:
        return None
    app_id, action, pid_raw = match.groups()
    app_number, pid = int(app_id), int(pid_raw)
    if not 0 < app_number < 2**64 or not 0 < pid < 2**31:
        return None
    return SteamActivity(action.decode("ascii"), str(app_number), pid)


def _native_roots(home: Path) -> list[Path]:
    roots: list[Path] = []
    seen: set[Path] = set()
    for candidate in (
        home / ".local" / "share" / "Steam",
        home / ".steam" / "steam",
        home / ".steam" / "root",
        home / "snap" / "steam" / "common" / ".local" / "share" / "Steam",
    ):
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            continue
        if not resolved.is_dir() or resolved in seen:
            continue
        seen.add(resolved)
        roots.append(resolved)
    return roots


def steam_log_candidates(
    *, home: Path | None = None, env: Mapping[str, str] | None = None
) -> tuple[Path, ...]:
    """Prefer native Steam logs over Snap logs. No Flatpak host access."""
    environment = os.environ if env is None else env
    if environment.get("FLATPAK_ID") or (home is None and Path("/.flatpak-info").is_file()):
        return ()
    home_dir = Path.home() if home is None else Path(home)
    return tuple(root / "logs" / LOG_FILENAME for root in _native_roots(home_dir))


def _read_proc_bytes(path: Path) -> bytes | None:
    try:
        with path.open("rb") as handle:
            return handle.read(_MAX_PROC_BYTES + 1)
    except OSError:
        return None


@dataclass(frozen=True)
class _ProcessIdentity:
    starttime: int
    state: str
    uid: int


def _process_identity(pid: int) -> _ProcessIdentity | None:
    """Validate same-user, same-PID-namespace and start time for one PID."""
    if not 0 < pid < 2**31 or pid == os.getpid():
        return None
    status = _read_proc_bytes(Path(f"/proc/{pid}/status"))
    raw_stat = _read_proc_bytes(Path(f"/proc/{pid}/stat"))
    if status is None or raw_stat is None:
        return None
    try:
        status_text = status.decode("ascii", errors="strict")
        uid = int(
            next(
                line.split()[1]
                for line in status_text.splitlines()
                if line.startswith("Uid:")
            )
        )
        text = raw_stat.decode("ascii", errors="strict")
        close = text.rfind(")")
        if close < 0:
            return None
        rest = text[close + 2:].split()
        # Field 3 is state, field 22 is starttime.
        state = rest[0]
        starttime = int(rest[19])
        own_ns = os.stat("/proc/self/ns/pid").st_ino
        child_ns = os.stat(f"/proc/{pid}/ns/pid").st_ino
    except (IndexError, StopIteration, UnicodeError, ValueError, OSError):
        return None
    if uid != os.getuid() or child_ns != own_ns or state in {"Z", "X", "x"}:
        return None
    return _ProcessIdentity(starttime, state, uid)


def _process_tracking_available() -> bool:
    """Check the pidfd and /proc assumptions before advertising observation."""
    if not callable(getattr(os, "pidfd_open", None)):
        return False
    if not callable(getattr(GLibUnix, "fd_add_full", None)):
        return False
    if _read_proc_bytes(Path("/proc/self/status")) is None:
        return False
    if _read_proc_bytes(Path("/proc/self/stat")) is None:
        return False
    try:
        os.stat("/proc/self/ns/pid")
        fd = os.pidfd_open(os.getpid(), 0)
    except (AttributeError, OSError):
        return False
    try:
        os.close(fd)
    except OSError:
        pass
    return True


class SteamProcessLogObserver:
    """Watch one native Steam activity log without polling."""

    source_label = SOURCE_STEAM_LOG

    def __init__(
        self,
        on_change: Callable[[TitleObservation], None],
        *,
        path: Path | str | None = None,
        wanted_app_ids: Callable[[], frozenset[str]] | None = None,
    ) -> None:
        self.on_change = on_change
        self._explicit_path = Path(path) if path is not None else None
        self._wanted_app_ids = wanted_app_ids
        self._running = False
        self._cancellable: Gio.Cancellable | None = None
        self._monitor: Gio.FileMonitor | None = None
        self._monitor_handler = 0
        self._path: Path | None = None
        self._candidates: tuple[Path, ...] = ()
        self._fd = -1
        self._inode: tuple[int, int] | None = None
        self._offset = 0
        self._partial = b""
        self._overlong = False
        self._apps: dict[str, set[int]] = {}
        self._confirmed: set[str] = set()
        self._timers: dict[str, int] = {}
        self._pids: dict[int, tuple[str, int, int]] = {}
        self._last: TitleObservation | None = None

    @property
    def running(self) -> bool:
        return self._running

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._emit(TitleObservation(TITLE_CONNECTING))
        if self._explicit_path is not None:
            self._path = self._explicit_path
        else:
            self._candidates = steam_log_candidates()
            if not self._candidates:
                self._unavailable(
                    "Steam's host activity log is unavailable. "
                    "Flatpak Steam logs are not read."
                )
                return
            self._path = next((path for path in self._candidates if path.is_file()), None)
            if self._path is None:
                self._unavailable("No native Steam activity log was found.")
                return
        if not _process_tracking_available():
            self._unavailable(
                "Steam process tracking is unavailable: pidfd or /proc access is required."
            )
            return
        self._cancellable = Gio.Cancellable()
        try:
            file = Gio.File.new_for_path(str(self._path))
            self._monitor = file.monitor_file(
                Gio.FileMonitorFlags.WATCH_MOVES, self._cancellable
            )
            self._monitor_handler = self._monitor.connect(
                "changed", self._file_changed
            )
        except (GLib.Error, RuntimeError) as exc:
            self._unavailable(f"Could not monitor Steam's activity log: {exc}")
            return
        self._sync(initial=True)

    def stop(self) -> None:
        self._running = False
        if self._cancellable is not None:
            self._cancellable.cancel()
        if self._monitor is not None:
            if self._monitor_handler:
                try:
                    self._monitor.disconnect(self._monitor_handler)
                except (TypeError, ValueError):
                    pass
            self._monitor.cancel()
        self._monitor = None
        self._monitor_handler = 0
        self._cancellable = None
        self._close_log()
        self._clear_tracking()
        self._last = None

    # -- file handling -----------------------------------------------------
    def _file_changed(self, _monitor, _file, _other, _event) -> None:
        if self._running:
            self._sync(initial=False)

    def _close_log(self) -> None:
        if self._fd >= 0:
            try:
                os.close(self._fd)
            except OSError:
                pass
        self._fd = -1
        self._inode = None
        self._offset = 0
        self._partial = b""
        self._overlong = False

    def _open_current(self) -> tuple[int, os.stat_result] | None:
        path = self._path
        if path is None:
            return None
        try:
            fd = os.open(
                path,
                os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK,
            )
        except OSError:
            return None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                os.close(fd)
                return None
            return fd, info
        except OSError:
            os.close(fd)
            return None

    def _sync(self, *, initial: bool) -> None:
        if not self._running or self._path is None:
            return
        try:
            os.stat(self._path, follow_symlinks=False)
        except FileNotFoundError:
            if initial and self._fd < 0:
                self._emit(
                    TitleObservation(
                        TITLE_CONNECTING,
                        reason="Waiting for Steam's activity log.",
                    )
                )
                return
            self._source_gone("Steam's activity log disappeared.")
            return
        except OSError:
            self._source_gone("Steam's activity log is not readable.")
            return
        opened = self._open_current()
        if opened is None:
            self._unavailable("Steam's activity log is not readable.")
            return
        fd, info = opened
        old_inode = self._inode
        new_inode = (info.st_dev, info.st_ino)
        if self._fd >= 0 and old_inode == new_inode:
            os.close(fd)
            fd = self._fd
        else:
            self._close_log()
            self._fd = fd
            self._inode = new_inode
            self._offset = info.st_size
            self._clear_tracking()
            self._seed_baseline(fd, info.st_size)
            if old_inode is not None and old_inode != new_inode:
                self._emit(TitleObservation(TITLE_UNKNOWN, reason="Steam activity was interrupted."))
                self._emit(
                    TitleObservation(
                        TITLE_WATCHING, self._running_apps(),
                        reason="Steam's activity log rotated; waiting for a new launch.",
                    )
                )
            elif initial:
                self._emit(
                    TitleObservation(
                        TITLE_WATCHING, self._running_apps(),
                        reason="Watching Steam launches.",
                    )
                )
            elif self._last is not None and self._last.state != TITLE_WATCHING:
                self._emit(
                    TitleObservation(
                        TITLE_WATCHING, self._running_apps(),
                        reason="Watching Steam launches.",
                    )
                )
            return
        if info.st_size < self._offset:
            self._offset = info.st_size
            self._partial = b""
            self._overlong = False
            self._clear_tracking()
            self._seed_baseline(fd, info.st_size)
            self._emit(TitleObservation(TITLE_UNKNOWN, reason="Steam activity was interrupted."))
            self._emit(
                TitleObservation(
                    TITLE_WATCHING, self._running_apps(),
                    reason="Steam's activity log was truncated; waiting for a new launch.",
                )
            )
            return
        if info.st_size > self._offset:
            self._read_new(fd, info.st_size)

    def _read_new(self, fd: int, size: int) -> None:
        remaining = size - self._offset
        if remaining <= 0:
            return
        if remaining > MAX_READ_BYTES:
            self._offset = size
            self._partial = b""
            self._overlong = False
            self._clear_tracking()
            self._seed_baseline(fd, size)
            self._emit(TitleObservation(TITLE_UNKNOWN, reason="Steam activity was interrupted."))
            self._emit(
                TitleObservation(
                    TITLE_WATCHING, self._running_apps(),
                    reason="Steam's activity log grew too quickly; waiting for a new launch.",
                )
            )
            return
        try:
            os.lseek(fd, self._offset, os.SEEK_SET)
            chunks: list[bytes] = []
            read = 0
            while read < remaining:
                chunk = os.read(fd, min(65536, remaining - read))
                if not chunk:
                    break
                chunks.append(chunk)
                read += len(chunk)
                if read > MAX_READ_BYTES:
                    break
        except OSError:
            self._source_gone("Steam's activity log could not be read.")
            return
        self._offset += read
        self._consume(b"".join(chunks))

    def _consume(self, data: bytes) -> None:
        # Scan once. Repeatedly copying the unread suffix makes a busy
        # launch quadratic on the GTK thread. Bound incomplete lines too.
        buffer = self._partial + data
        self._partial = b""
        start = 0
        while start < len(buffer):
            end = buffer.find(b"\n", start)
            if end < 0:
                self._overlong |= len(buffer) - start > MAX_LINE_BYTES
                if not self._overlong:
                    self._partial = buffer[start:]
                return
            if not self._overlong and end - start <= MAX_LINE_BYTES:
                self._parse_line(buffer[start:end])
            self._overlong = False
            start = end + 1

    # -- activity events ---------------------------------------------------
    def _seed_baseline(self, fd: int, size: int) -> None:
        """Replay a bounded log tail as the pre-existing baseline, not a launch."""
        start = max(0, size - MAX_BASELINE_BYTES)
        data = bytearray()
        position = start
        try:
            while position < size:
                chunk = os.pread(fd, min(65536, size - position), position)
                if not chunk:
                    break
                data.extend(chunk)
                position += len(chunk)
        except OSError:
            return
        if start > 0:
            first_newline = data.find(b"\n")
            if first_newline < 0:
                return
            del data[:first_newline + 1]
        end = data.rfind(b"\n")
        if end < 0:
            return
        del data[end + 1:]
        wanted = self._wanted_app_ids
        allowed: frozenset[str] | None = None
        if wanted is not None:
            try:
                allowed = wanted()
            except Exception:
                logger.exception("game-detection app filter failed")
                return
        active: dict[int, str] = {}
        for line in bytes(data).splitlines():
            activity = parse_activity_line(line)
            if activity is None or (allowed is not None and activity.app_id not in allowed):
                continue
            if activity.action == "adding":
                active.setdefault(activity.pid, activity.app_id)
            elif active.get(activity.pid) == activity.app_id:
                del active[activity.pid]
        for pid, app_id in active.items():
            if self._track_pid(app_id, pid):
                self._confirmed.add(app_id)

    def _parse_line(self, line: bytes) -> None:
        activity = parse_activity_line(line)
        if activity is None:
            return
        wanted = self._wanted_app_ids
        if wanted is not None:
            try:
                allowed = wanted()
            except Exception:
                logger.exception("game-detection app filter failed")
                return
            if activity.app_id not in allowed:
                return
        if activity.action == "adding":
            self._add_pid(activity.app_id, activity.pid)
        else:
            self._remove_pid(activity.app_id, activity.pid)

    def _track_pid(self, app_id: str, pid: int) -> bool:
        if pid in self._pids or len(self._pids) >= MAX_TRACKED_PIDS:
            return False
        identity = _process_identity(pid)
        if identity is None:
            return False
        try:
            pidfd = os.pidfd_open(pid, 0)
        except (AttributeError, OSError):
            return False
        try:
            after = _process_identity(pid)
            if after is None or after.starttime != identity.starttime:
                os.close(pidfd)
                return False
            source_id = GLibUnix.fd_add_full(
                GLib.PRIORITY_DEFAULT,
                pidfd,
                GLib.IOCondition.IN | GLib.IOCondition.HUP,
                self._pid_ready,
                (pid, app_id, pidfd),
            )
        except (GLib.Error, TypeError, ValueError):
            try:
                os.close(pidfd)
            except OSError:
                pass
            return False
        self._pids[pid] = (app_id, pidfd, int(source_id))
        self._apps.setdefault(app_id, set()).add(pid)
        return True

    def _add_pid(self, app_id: str, pid: int) -> None:
        if not self._track_pid(app_id, pid):
            return
        if app_id not in self._confirmed and app_id not in self._timers:
            self._timers[app_id] = GLib.timeout_add(
                max(1, int(CONFIRM_SECONDS * 1000)), self._confirm, app_id
            )

    def _pid_ready(self, _fd, _condition, user_data) -> bool:
        if not isinstance(user_data, tuple) or len(user_data) != 3:
            return False
        pid, app_id, pidfd = user_data
        tracked = self._pids.pop(pid, None)
        if tracked is not None and tracked[0] == app_id:
            self._apps.get(app_id, set()).discard(pid)
        try:
            os.close(int(pidfd))
        except (OSError, TypeError, ValueError):
            pass
        if self._running:
            self._after_pid_removed(app_id)
        return False

    def _remove_pid(self, app_id: str, pid: int) -> None:
        tracked = self._pids.get(pid)
        if tracked is None or tracked[0] != app_id:
            return
        self._pids.pop(pid, None)
        _, pidfd, source_id = tracked
        try:
            GLib.source_remove(source_id)
        except (GLib.Error, TypeError, ValueError):
            pass
        try:
            os.close(pidfd)
        except OSError:
            pass
        self._apps.get(app_id, set()).discard(pid)
        self._after_pid_removed(app_id)

    def _after_pid_removed(self, app_id: str) -> None:
        if self._apps.get(app_id):
            return
        self._apps.pop(app_id, None)
        timer = self._timers.pop(app_id, None)
        if timer is not None:
            try:
                GLib.source_remove(timer)
            except (GLib.Error, TypeError, ValueError):
                pass
        if app_id in self._confirmed:
            self._confirmed.discard(app_id)
            self._emit(
                TitleObservation(
                    TITLE_WATCHING,
                    self._running_apps(),
                    "No tracked Steam process remains.",
                )
            )

    def _confirm(self, app_id: str) -> bool:
        self._timers.pop(app_id, None)
        if not self._running:
            return False
        if self._apps.get(app_id):
            self._confirmed.add(app_id)
            self._emit(TitleObservation(TITLE_WATCHING, self._running_apps()))
        return False

    def _running_apps(self) -> frozenset[str]:
        return frozenset(app_id for app_id in self._confirmed if self._apps.get(app_id))

    # -- state helpers -----------------------------------------------------
    def _clear_tracking(self) -> None:
        for timer in self._timers.values():
            try:
                GLib.source_remove(timer)
            except (GLib.Error, TypeError, ValueError):
                pass
        self._timers.clear()
        for _app_id, pidfd, source_id in self._pids.values():
            try:
                GLib.source_remove(source_id)
            except (GLib.Error, TypeError, ValueError):
                pass
            try:
                os.close(pidfd)
            except OSError:
                pass
        self._pids.clear()
        self._apps.clear()
        self._confirmed.clear()

    def _source_gone(self, reason: str) -> None:
        self._close_log()
        self._clear_tracking()
        self._emit(TitleObservation(TITLE_UNKNOWN, reason=reason))

    def _unavailable(self, reason: str) -> None:
        self._close_log()
        self._clear_tracking()
        self._emit(TitleObservation(TITLE_UNAVAILABLE, reason=reason))

    def _emit(self, observation: TitleObservation) -> None:
        if not self._running or observation == self._last:
            return
        self._last = observation
        try:
            self.on_change(observation)
        except Exception:
            logger.exception("Steam activity observer callback failed")
