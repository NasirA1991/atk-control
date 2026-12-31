"""Read-only matching of linked local game files, independent of launcher."""

from __future__ import annotations

import functools
import os
import shlex
import stat
import threading
from pathlib import Path
from typing import Callable

from gi.repository import GLib

from .game_detection import (
    TITLE_CONNECTING,
    TITLE_UNAVAILABLE,
    TITLE_UNKNOWN,
    TITLE_WATCHING,
    SteamScopeObserver,
    TitleObservation,
)
from .game_steam_log import SteamProcessLogObserver

_EMULATORS = {
    "retroarch", "dolphin-emu", "pcsx2", "pcsx2-qt", "duckstation-qt", "rpcs3",
    "mgba", "mgba-qt", "ppssppqt", "ryujinx", "yuzu", "cemu", "snes9x-gtk",
    "ppssppsdl", "ppsspp", "snes9x", "desmume", "melonds", "mupen64plus",
    "flycast", "xemu", "mednafen", "redream", "duckstation", "sameboy",
    "bsnes", "mesen",
}
_WINE = {"wine", "wine64", "wine-preloader", "wine64-preloader"}
_WRAPPERS = _WINE | _EMULATORS | {
    "env", "flatpak", "sh", "bash", "java", "steam", "lutris", "heroic",
    "faugus-launcher", "bottles", "bottles-cli", "gamemoderun", "gamescope",
    "proton", "umu-run", "electron", "mangohud", "mono", "prismlauncher",
    "xdg-open", "gio", "dash", "zsh", "fish", "node", "ruby", "perl",
    "epicgameslauncher.exe", "minigalaxy", "legendary", "heroic.appimage",
}
_ROM = {".iso", ".chd", ".cue", ".rvz", ".gcm", ".nes", ".gba", ".gb", ".gbc",
        ".smc", ".sfc", ".z64", ".n64", ".nds", ".3ds", ".nsp", ".xci", ".zip",
        ".7z", ".wbfs", ".wad", ".cso", ".pbp", ".bin", ".m3u", ".gdi", ".dol",
        ".elf"}

_DESKTOP_FIELD_CODES = frozenset({
    "%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%i", "%c", "%k", "%v", "%m",
})


def suggestion_only(path: str) -> bool:
    suffix = os.path.splitext(path)[1].lower()
    return suffix == ".exe" or suffix in _ROM


def game_file(path: str) -> bool:
    name = os.path.basename(path).casefold()
    return bool(path.startswith("/") and name and name not in _WRAPPERS
                and not name.startswith("python") and not name.endswith(".desktop"))


def _archive_member(path: str) -> tuple[str, str] | None:
    container, separator, member = path.partition("#")
    if (
        separator
        and member
        and os.path.splitext(container)[1].lower() in {".zip", ".7z"}
    ):
        return container, member
    return None


def game_path_exists(path: str) -> bool:
    """Whether a selected file or an archive member's container exists."""
    if Path(path).is_file():
        return True
    member = _archive_member(path)
    return bool(member is not None and Path(member[0]).is_file())


def unsupported_launch_form(path: str) -> bool:
    """Launch forms whose /proc executable is not the selected file.

    A type-2 AppImage re-executes its mounted payload and a shebang script
    runs through an interpreter.  Exact /proc/exe matching can never identify
    those selections, so do not promise automatic or suggested detection.
    """
    if os.path.splitext(path)[1].casefold() == ".appimage":
        return True
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return False
    return _unsupported_launch_form_cached(
        path,
        (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
         info.st_ctime_ns, stat.S_IFMT(info.st_mode)),
    )


@functools.lru_cache(maxsize=32768)
def _unsupported_launch_form_cached(path: str, _signature: tuple) -> bool:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not info.st_size:
            return False
        header = os.read(fd, 11)
        return header.startswith(b"#!") or header[8:11] in (b"AI\x01", b"AI\x02")
    except OSError:
        return False
    finally:
        os.close(fd)


def detectable_file(path: str) -> bool:
    member = _archive_member(path)
    if member is not None and not Path(member[0]).is_file():
        return False
    return game_file(path) and not unsupported_launch_form(path)


def shortcut_file(command: str) -> str:
    """Accept direct absolute paths only. Never expand or execute a shortcut."""
    try:
        args = shlex.split(command)
    except ValueError:
        return ""
    if not args:
        return ""
    runner = os.path.basename(args[0]).casefold()
    if runner in _WINE | _EMULATORS:
        files = [arg for arg in args[1:] if game_file(arg)
                 and os.path.splitext(arg)[1].lower() in (_ROM if runner in _EMULATORS else {".exe"})]
        return files[0] if len(files) == 1 else ""
    # Additional non-field arguments select content inside a shared runner.
    # Without a recognized runner rule, that content is the game identity,
    # never the runner binary itself.
    if any(arg not in _DESKTOP_FIELD_CODES for arg in args[1:]):
        return ""
    return args[0] if game_file(args[0]) else ""


# Per-sample only. A symlink or executable can change between scans.
_ARGUMENT_CACHE_LIMIT = 512


def running_files(
    paths: frozenset[str], proc: Path = Path("/proc"), *, tracked: set[str] | None = None,
) -> tuple[frozenset[str], frozenset[str]]:
    """Keep only matched PIDs between samples to distinguish access loss from exit."""
    if proc == Path("/proc") and not (proc / "self").is_dir():
        raise OSError("Process information unavailable")
    matched: set[str] = set()
    wanted = frozenset(path for path in paths if detectable_file(path))
    if not wanted:
        if tracked is not None:
            tracked.clear()
        return frozenset(), frozenset()
    canonical: dict[str, set[str]] = {}
    for path in wanted:
        canonical.setdefault(os.path.realpath(path), set()).add(path)
    runners = set()
    if any(path.lower().endswith(".exe") for path in wanted):
        runners.update(_WINE)
    if any(os.path.splitext(path)[1].lower() in _ROM for path in wanted):
        runners.update(_EMULATORS)
    argument_cache: dict[str, set[str] | None] = {}
    found: set[str] = set()
    native: set[str] = set()
    uid = os.getuid()
    with os.scandir(proc) as entries:
        for index, entry in enumerate(entries):
            if index > 32768:
                raise OSError("Process list too large")
            if not entry.name.isdecimal():
                continue
            try:
                if entry.stat(follow_symlinks=False).st_uid != uid:
                    if tracked and entry.name in tracked:
                        raise PermissionError
                    continue
                directory = entry.path
                exe = os.readlink(directory + "/exe")
                if exe.endswith(" (deleted)") and tracked and entry.name in tracked:
                    raise OSError("Game executable changed")
                aliases = canonical.get(exe)
                if aliases:
                    matched.add(entry.name)
                    for path in aliases:
                        found.add(path)
                        # An exact /proc/exe match is direct evidence that the
                        # selected path is the running native executable.  A
                        # ROM-like suffix must not downgrade that match; only
                        # argument-based emulator/Wine evidence is a suggestion.
                        if not path.casefold().endswith(".exe"):
                            native.add(path)
                elif runners:
                    runner = os.path.basename(exe).casefold()
                    if runner not in runners:
                        continue
                    with open(directory + "/cmdline", "rb") as stream:
                        argv = stream.read(16384).split(b"\0")[:-1]
                    for raw in argv:
                        arg = os.fsdecode(raw)
                        if runner in _WINE and arg[:3].lower() == "z:\\":
                            arg = arg[2:].replace("\\", "/")
                        targets: set[str] | None
                        if arg in wanted:
                            targets = {arg}
                        elif arg in argument_cache:
                            targets = argument_cache[arg]
                        else:
                            targets = canonical.get(os.path.realpath(arg))
                            if len(argument_cache) < _ARGUMENT_CACHE_LIMIT and len(arg) <= 512:
                                argument_cache[arg] = targets
                        if targets:
                            matched.add(entry.name)
                            found.update(targets)
            except PermissionError:
                if tracked and entry.name in tracked:
                    raise
            except (FileNotFoundError, ProcessLookupError):
                continue
    if tracked is not None:
        tracked.clear()
        tracked.update(matched)
    return frozenset(found), frozenset(native)


class GameObserver:
    """Merge Steam and file observations before establishing a launch baseline."""

    def __init__(
        self, callback: Callable[[TitleObservation], None],
        wanted: Callable[[], frozenset[str]], *, fallback: bool = False,
    ) -> None:
        self.callback = callback
        ids = wanted()
        self.files = frozenset(key[5:] for key in ids if key.startswith("file:"))
        steam = frozenset(key for key in ids if key.isdecimal())
        factory = SteamScopeObserver if fallback else SteamProcessLogObserver
        self.steam = factory(self._steam, wanted_app_ids=lambda: steam) if steam else None
        self.source_label = factory.source_label if steam else ""
        if self.files:
            self.source_label = (self.source_label + "+files").lstrip("+")
        self.activity = TitleObservation(TITLE_CONNECTING if steam else TITLE_WATCHING)
        self.local = TitleObservation(TITLE_CONNECTING if self.files else TITLE_WATCHING)
        self.timer = 0
        self.stopped = False
        self.busy = False
        self.fallback = fallback
        self.seen_steam = False
        self._tracked: set[str] = set()
        self._thread: threading.Thread | None = None
        self._trigger = threading.Event()
        self._stop_event = threading.Event()

    def start(self) -> None:
        if self.steam:
            self.steam.start()
        if self.files and not self.stopped:
            self._ensure_thread()
            self.timer = GLib.timeout_add_seconds(4, self._sample)
            self._sample()

    def stop(self) -> None:
        self.stopped = True
        self._stop_event.set()
        self._trigger.set()
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.steam:
            self.steam.stop()

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop, daemon=True, name="atk-game-files"
            )
            self._thread.start()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self._trigger.wait()
            self._trigger.clear()
            if self._stop_event.is_set():
                return
            self._read()

    def _sample(self) -> bool:
        if not self.busy and not self.stopped:
            self.busy = True
            self._ensure_thread()
            self._trigger.set()
        return not self.stopped

    def _read(self) -> None:
        try:
            found, native = running_files(self.files, tracked=self._tracked)
            result = TitleObservation(
                TITLE_WATCHING, frozenset("file:" + p for p in found),
                eligible=frozenset("file:" + p for p in native),
            )
        except (OSError, ValueError):
            result = TitleObservation(TITLE_UNKNOWN, reason="Game files could not be checked.")
        GLib.idle_add(self._finish, result)

    def _finish(self, result: TitleObservation) -> bool:
        self.busy = False
        self.local = result
        self._publish()
        return False

    def _steam(self, observation: TitleObservation) -> None:
        if observation.state == TITLE_WATCHING:
            self.seen_steam = True
        if (self.files and self.fallback and not self.seen_steam
                and observation.state == TITLE_UNAVAILABLE):
            observation = TitleObservation(TITLE_WATCHING, reason="Steam unavailable. Checking game files.")
        self.activity = observation
        self._publish()

    def _publish(self) -> None:
        if self.stopped:
            return
        for result in (self.activity, self.local):
            if result.state != TITLE_WATCHING:
                self.callback(result)
                return
        self.callback(TitleObservation(
            TITLE_WATCHING, self.activity.running | self.local.running, self.activity.reason,
            self.local.eligible | (frozenset() if self.fallback else self.activity.running),
        ))
