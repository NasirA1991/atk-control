"""On-demand local game-library discovery.

Only bounded local launcher metadata, exported shortcuts and playlists are read.  No account databases, logs,
process lists, network requests or launch commands are used.  Callers choose
when to run this module; nothing here starts a background scan.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import stat
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402

from .game_profiles import GameCandidate  # noqa: E402

MAX_METADATA_BYTES = 2 * 1024 * 1024
MAX_DESKTOP_BYTES = 64 * 1024
MAX_MANIFESTS = 20_000
MAX_DESKTOP_FILES = 20_000
MAX_DESKTOP_DEPTH = 4
MAX_LIBRARIES = 64
MAX_ICON_BYTES = 65_536
MAX_PLAYLIST_BYTES = 8 * 1024 * 1024
MAX_PLAYLIST_ENTRIES = 20_000
MAX_PLAYLISTS = 512

_FLATPAK_NOTE = (
    "Installed-game scanning is unavailable inside Flatpak. Add games manually."
)
_OPEN = object()
_CLOSE = object()
_STEAM_APP_RE = re.compile(r"^[1-9][0-9]{0,12}$")
_STEAM_ICON_RE = re.compile(r"^[a-fA-F0-9]{40}\.jpg$")
_STEAM_ICON_NAME_RE = re.compile(r"^steam_icon_(\d+)$", re.IGNORECASE)
_STEAM_RUNGAME_RE = re.compile(r"steam://rungameid/(\d+)", re.IGNORECASE)
_THEME_ICON_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,159}$")

_STEAM_TOOL_APPIDS = {
    "228980",  # Steamworks Common Redistributables
    "2180100",  # Proton Hotfix
    "1391110",  # Steam Linux Runtime - Soldier
    "1628350",  # Steam Linux Runtime - Sniper
    "1070560",  # Steam Linux Runtime
    "250820",  # SteamVR
}
_STEAM_TOOL_NAME_RE = re.compile(
    r"^(?:proton(?:\s+(?:experimental|hotfix|[0-9]+(?:\.[0-9]+)*(?:-[0-9]+)?))?$|"
    r"steam linux runtime\b|steamworks common redistributables$|"
    r"steamvr(?:\s|$)|steam controller\b|steamworks shared\b|steam audio\b|"
    r"steam link\b)",
    re.IGNORECASE,
)

_LAUNCHER_DESKTOP_IDS = {
    "steam",
    "com.valvesoftware.steam",
    "net.lutris.lutris",
    "com.heroicgameslauncher.hgl",
    "io.github.faugus.faugus-launcher",
    "com.usebottles.bottles",
    "io.github.minigalaxy",
    "io.github.sharkwouter.minigalaxy",
    "epic-games-launcher",
    "org.libretro.retroarch",
    "org.prismlauncher.prismlauncher",
    "org.multimc.multimc",
    "org.polymc.polymc",
    "com.modrinth.modrinthapp",
    "com.xmcl.xmcl",
}

_SOURCE_HINTS: tuple[tuple[str, str], ...] = (
    ("com.heroicgameslauncher.hgl", "Heroic"),
    ("heroicgameslauncher", "Heroic"),
    ("heroic", "Heroic"),
    ("net.lutris.lutris", "Lutris"),
    ("lutris", "Lutris"),
    ("io.github.faugus.faugus-launcher", "Faugus"),
    ("faugus-launcher", "Faugus"),
    ("faugus", "Faugus"),
    ("com.usebottles.bottles", "Bottles"),
    ("bottles-cli", "Bottles"),
    ("bottles", "Bottles"),
    ("minigalaxy", "Minigalaxy"),
    ("legendary", "Legendary"),
    ("epic-games-launcher", "Epic Games"),
    ("com.epicgames.epicgameslauncher", "Epic Games"),
    ("epicgameslauncher", "Epic Games"),
    ("org.libretro.retroarch", "RetroArch"),
    ("retroarch", "RetroArch"),
    ("org.prismlauncher.prismlauncher", "Prism Launcher"),
    ("prismlauncher", "Prism Launcher"),
    ("org.multimc.multimc", "MultiMC"),
    ("multimc", "MultiMC"),
    ("org.polymc.polymc", "PolyMC"),
    ("polymc", "PolyMC"),
    ("com.modrinth.modrinthapp", "Modrinth"),
    ("modrinth-app", "Modrinth"),
    ("modrinth", "Modrinth"),
    ("xmcl", "XMCL"),
    ("dolphin-emu", "Dolphin"),
    ("pcsx2", "PCSX2"),
    ("rpcs3", "RPCS3"),
    ("cemu", "Cemu"),
    ("duckstation", "DuckStation"),
    ("ppsspp", "PPSSPP"),
    ("xemu", "xemu"),
)


@dataclass(frozen=True)
class LibraryScan:
    games: tuple[GameCandidate, ...]
    scanned_at: float
    warnings: tuple[str, ...] = ()
    available: bool = True


# ---------------------------------------------------------------------------
# Bounded local reads and Valve key-value parsing


def _read_bytes(path: Path, limit: int) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
                return None
            data = handle.read(limit + 1)
    except OSError:
        return None
    if len(data) > limit:
        return None
    return data


def _vdf_tokens(text: str) -> Iterable[object]:
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char == "/" and text.startswith("//", index):
            end = text.find("\n", index + 2)
            index = length if end < 0 else end + 1
            continue
        if char == "{":
            yield _OPEN
            index += 1
            continue
        if char == "}":
            yield _CLOSE
            index += 1
            continue
        if char == '"':
            index += 1
            out: list[str] = []
            while index < length:
                char = text[index]
                if char == '"':
                    index += 1
                    break
                if char == "\\" and index + 1 < length:
                    nxt = text[index + 1]
                    replacement = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}.get(nxt)
                    if replacement is not None:
                        out.append(replacement)
                    else:
                        out.append(nxt)
                    index += 2
                    continue
                out.append(char)
                index += 1
            else:
                raise ValueError("unterminated quoted VDF value")
            yield "".join(out)
            continue
        start = index
        while index < length and not text[index].isspace() and text[index] not in '{}"':
            index += 1
        if start == index:
            raise ValueError("invalid VDF token")
        yield text[start:index]


def parse_vdf(text: str) -> dict[str, object]:
    """Parse the small, text Valve key-value format used by Steam metadata."""
    tokens = list(_vdf_tokens(text))
    if not tokens:
        return {}
    index = 0
    if tokens[0] is _OPEN:
        index = 1

    def parse_object(position: int, depth: int) -> tuple[dict[str, object], int]:
        if depth > 32:
            raise ValueError("VDF nesting is too deep")
        result: dict[str, object] = {}
        while position < len(tokens):
            token = tokens[position]
            if token is _CLOSE:
                if depth == 0:
                    raise ValueError("unexpected closing VDF brace")
                return result, position + 1
            if token is _OPEN or not isinstance(token, str):
                raise ValueError("invalid VDF object")
            key = token
            position += 1
            if position >= len(tokens):
                raise ValueError("missing VDF value")
            value_token = tokens[position]
            value: object
            if value_token is _OPEN:
                value, position = parse_object(position + 1, depth + 1)
            elif value_token is _CLOSE or not isinstance(value_token, str):
                raise ValueError("invalid VDF value")
            else:
                value = value_token
                position += 1
            result[key] = value
        if depth:
            raise ValueError("unterminated VDF object")
        return result, position

    parsed, index = parse_object(index, 0)
    if index != len(tokens):
        raise ValueError("trailing VDF data")
    return parsed


def _parse_vdf_file(path: Path, limit: int = MAX_METADATA_BYTES) -> dict[str, object] | None:
    data = _read_bytes(path, limit)
    if data is None:
        return None
    try:
        return parse_vdf(data.decode("utf-8", errors="strict"))
    except (UnicodeError, ValueError, RecursionError):
        return None


def _clean_title(value: object, limit: int = 200) -> str | None:
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFC", value.strip())
    if not text or len(text) > limit:
        return None
    if any(unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in text):
        return None
    return text


# ---------------------------------------------------------------------------
# Steam appmanifest inventory


def _resolved_directory(path: Path) -> Path | None:
    try:
        resolved = path.expanduser().resolve()
    except OSError:
        return None
    try:
        if resolved.is_dir():
            return resolved
    except OSError:
        pass
    return None


def _steam_roots_for(home: Path, env: Mapping[str, str]) -> list[Path]:
    candidates = [
        home / ".steam" / "steam",
        home / ".steam" / "root",
        home / ".local" / "share" / "Steam",
        home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        home / ".var" / "app" / "com.valvesoftware.Steam" / "data" / "Steam",
        home / "snap" / "steam" / "common" / ".local" / "share" / "Steam",
    ]
    result: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = _resolved_directory(candidate)
        if resolved is None or resolved in seen:
            continue
        seen.add(resolved)
        result.append(resolved)
    return result


def _library_paths_from_vdf(path: Path) -> set[Path]:
    document = _parse_vdf_file(path)
    if document is None:
        return set()
    libraries = document.get("libraryfolders")
    if not isinstance(libraries, Mapping):
        # Pre-2021 Steam used the capitalised key and direct path strings.
        libraries = document.get("LibraryFolders")
    if not isinstance(libraries, Mapping):
        return set()
    result: set[Path] = set()
    for entry in libraries.values():
        raw_path = None
        if isinstance(entry, Mapping):
            raw_path = entry.get("path")
        elif isinstance(entry, str):
            raw_path = entry
        if not isinstance(raw_path, str) or not raw_path:
            continue
        library = _resolved_directory(Path(raw_path))
        if library is not None and (library / "steamapps").is_dir():
            result.add(library)
    return result


def _find_steam_icon(app_id: str, roots: Sequence[Path]) -> dict[str, str] | None:
    for root in roots:
        cache = root / "appcache" / "librarycache" / app_id
        if cache.is_symlink() or not cache.is_dir():
            continue
        try:
            matches: list[Path] = []
            with os.scandir(cache) as entries:
                for index, entry in enumerate(entries):
                    if index >= 128:
                        matches = []
                        break
                    if not _STEAM_ICON_RE.fullmatch(entry.name):
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if 0 < info.st_size <= MAX_ICON_BYTES:
                        matches.append(Path(entry.path))
            if len(matches) == 1:
                value = str(matches[0])
                if len(value) <= 4096:
                    return {"kind": "file", "value": value}
        except OSError:
            continue
    return None


def _steam_tool(name: str, app_id: str) -> bool:
    if app_id in _STEAM_TOOL_APPIDS:
        return True
    return bool(_STEAM_TOOL_NAME_RE.search(name.strip()))


def scan_steam_roots(
    roots: Sequence[Path],
) -> tuple[list[GameCandidate], list[str]]:
    """Read installed Steam appmanifests from explicit Steam/library roots."""
    games: list[GameCandidate] = []
    warnings: list[str] = []
    root_queue: list[Path] = []
    seen_roots: set[Path] = set()
    for root in roots:
        resolved = _resolved_directory(Path(root))
        if resolved is not None and resolved not in seen_roots:
            seen_roots.add(resolved)
            root_queue.append(resolved)
    icon_roots: list[Path] = list(root_queue)
    manifests = 0
    index = 0
    while index < len(root_queue) and index < MAX_LIBRARIES:
        root = root_queue[index]
        index += 1
        library_file = root / "steamapps" / "libraryfolders.vdf"
        if library_file.exists():
            if _parse_vdf_file(library_file) is None:
                warnings.append("Some Steam library metadata could not be read.")
            else:
                for library in _library_paths_from_vdf(library_file):
                    if library in seen_roots:
                        continue
                    seen_roots.add(library)
                    root_queue.append(library)
                    icon_roots.append(library)
                    if len(root_queue) > MAX_LIBRARIES:
                        warnings.append("Some Steam libraries were left unscanned.")
                        break
    for root in root_queue:
        steamapps = root / "steamapps"
        if not steamapps.is_dir():
            continue
        try:
            candidates = sorted(steamapps.glob("appmanifest_*.acf"))
        except OSError:
            warnings.append("Some Steam libraries could not be read.")
            continue
        for manifest in candidates:
            manifests += 1
            if manifests > MAX_MANIFESTS:
                warnings.append("Some Steam app entries were left unscanned.")
                break
            if manifest.is_symlink():
                continue
            filename_appid = manifest.name.removeprefix("appmanifest_").removesuffix(".acf")
            if not _STEAM_APP_RE.fullmatch(filename_appid):
                continue
            document = _parse_vdf_file(manifest, limit=MAX_METADATA_BYTES)
            if document is None:
                continue
            app_state = document.get("AppState")
            if not isinstance(app_state, Mapping):
                continue
            app_id = app_state.get("appid")
            name = app_state.get("name")
            flags = app_state.get("StateFlags")
            if not isinstance(app_id, str) or not _STEAM_APP_RE.fullmatch(app_id):
                continue
            if app_id != filename_appid:
                continue
            if not isinstance(name, str) or not name.strip() or not isinstance(flags, str):
                continue
            title = _clean_title(name)
            if title is None:
                continue
            try:
                installed = bool(int(flags) & 4)
            except ValueError:
                installed = False
            if not installed or _steam_tool(name, app_id):
                continue
            context = _digest(str(root))[:16]
            icon = _find_steam_icon(app_id, icon_roots)
            games.append(
                GameCandidate(
                    id=f"steam:{context}:{app_id}",
                    title=title,
                    source="Steam",
                    provider="steam",
                    provider_id=app_id,
                    context=context,
                    icon=icon,
                )
            )
    if manifests > MAX_MANIFESTS:
        warnings.append("Some Steam app entries were left unscanned.")
    return games, warnings


# ---------------------------------------------------------------------------
# Exported desktop shortcuts


def _desktop_id(relative: Path) -> str:
    return "-".join(relative.parts)


def _desktop_application_dirs(home: Path, env: Mapping[str, str]) -> list[Path]:
    data_home = env.get("XDG_DATA_HOME") or str(home / ".local" / "share")
    data_dirs = env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    candidates: list[Path] = []
    if os.path.isabs(data_home):
        candidates.append(Path(data_home) / "applications")
    for entry in data_dirs.split(":"):
        if os.path.isabs(entry):
            candidates.append(Path(entry) / "applications")
    candidates.extend([
        home / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
        Path("/var/lib/flatpak/exports/share/applications"),
        Path("/var/lib/snapd/desktop/applications"),
    ])
    result: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = _resolved_directory(candidate)
        if resolved is not None and resolved not in seen:
            seen.add(resolved)
            result.append(resolved)
    return result


def _desktop_source(exec_value: str) -> str:
    tokens: list[str] = []
    try:
        tokens = shlex.split(exec_value, posix=True)
    except ValueError:
        tokens = exec_value.split()
    candidates: set[str] = set()
    for token in tokens:
        if not token or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", token):
            continue
        lowered = token.casefold()
        candidates.add(lowered)
        candidates.add(os.path.basename(lowered))
        if ":" in lowered:
            candidates.add(lowered.split(":", 1)[0])
    for needle, label in _SOURCE_HINTS:
        if needle.casefold() in candidates:
            return label
    return "Desktop shortcut"


def _desktop_icon(icon_value: str) -> dict[str, str] | None:
    if not icon_value or not icon_value.isprintable():
        return None
    if Path(icon_value).is_absolute():
        if len(icon_value) > 4096:
            return None
        if _read_bytes(Path(icon_value), 512 * 1024) is None:
            return None
        return {"kind": "file", "value": icon_value}
    if _THEME_ICON_RE.fullmatch(icon_value):
        return {"kind": "theme", "value": icon_value}
    return None


def _scan_desktop_file(path: Path, directory: Path, desktop_id: str) -> GameCandidate | None:
    data = _read_bytes(path, MAX_DESKTOP_BYTES)
    if data is None:
        return None
    keyfile = GLib.KeyFile()
    try:
        keyfile.load_from_data(
            data.decode("utf-8", errors="strict"),
            len(data),
            GLib.KeyFileFlags.NONE,
        )
        if keyfile.get_string("Desktop Entry", "Type") != "Application":
            return None
        name = keyfile.get_locale_string("Desktop Entry", "Name")
        try:
            categories = set(keyfile.get_string_list("Desktop Entry", "Categories"))
        except GLib.Error:
            return None
        if "Game" not in categories or "Emulator" in categories:
            return None
        try:
            if keyfile.get_boolean("Desktop Entry", "NoDisplay"):
                return None
        except GLib.Error:
            pass
        try:
            if keyfile.get_boolean("Desktop Entry", "Hidden"):
                return None
        except GLib.Error:
            pass
        try:
            exec_value = keyfile.get_string("Desktop Entry", "Exec")
        except GLib.Error:
            exec_value = ""
        try:
            icon_value = keyfile.get_string("Desktop Entry", "Icon")
        except GLib.Error:
            icon_value = ""
    except (GLib.Error, UnicodeError):
        return None
    if not isinstance(name, str) or not name.strip():
        return None
    if _STEAM_ICON_NAME_RE.fullmatch(icon_value) or _STEAM_RUNGAME_RE.search(exec_value):
        return None
    launcher_id = desktop_id.removesuffix(".desktop").casefold()
    if launcher_id in _LAUNCHER_DESKTOP_IDS:
        return None
    if any(
        unicodedata.category(char) in {"Cc", "Cs", "Cf"}
        for char in desktop_id
    ):
        return None
    source = _desktop_source(exec_value)
    title = _clean_title(name)
    if title is None or len(f"desktop:{desktop_id}".encode("utf-8")) > 200:
        return None
    from .game_files import shortcut_file
    from .game_inventory import shortcut_info
    key, storefront = shortcut_info(source, exec_value)
    return GameCandidate(
        context=key,
        storefront=storefront,
        context_path=shortcut_file(exec_value),
        id=f"desktop:{desktop_id}",
        title=title,
        source=source,
        provider="desktop",
        provider_id=desktop_id,
        icon=_desktop_icon(icon_value),
    )


def scan_desktop_directories(
    directories: Sequence[Path],
) -> tuple[list[GameCandidate], list[str]]:
    """Read exported `.desktop` shortcuts with the Game category."""
    games: list[GameCandidate] = []
    warnings: list[str] = []
    seen_ids: set[str] = set()
    file_count = 0
    for directory in directories:
        root = Path(directory)
        if not root.is_dir():
            continue
        for current, dirs, files in os.walk(root, followlinks=False):
            current_path = Path(current)
            try:
                depth = len(current_path.relative_to(root).parts)
            except ValueError:
                depth = 0
            if depth > MAX_DESKTOP_DEPTH:
                dirs[:] = []
                continue
            dirs[:] = sorted(
                name for name in dirs if not (current_path / name).is_symlink()
            )
            for filename in sorted(files):
                if not filename.endswith(".desktop"):
                    continue
                file_count += 1
                if file_count > MAX_DESKTOP_FILES:
                    warnings.append("Some desktop shortcuts were left unscanned.")
                    return games, warnings
                path = current_path / filename
                if path.is_symlink():
                    continue
                relative = path.relative_to(root)
                desktop_id = _desktop_id(relative)
                if desktop_id in seen_ids:
                    continue
                seen_ids.add(desktop_id)
                try:
                    candidate = _scan_desktop_file(path, root, desktop_id)
                except OSError:
                    warnings.append("Some desktop shortcuts could not be read.")
                    continue
                if candidate is not None:
                    games.append(candidate)
    return games, warnings


# ---------------------------------------------------------------------------
# RetroArch playlists


def _retroarch_directories(home: Path, env: Mapping[str, str]) -> list[Path]:
    xdg_config = env.get("XDG_CONFIG_HOME")
    candidates: list[Path] = []
    if xdg_config and os.path.isabs(xdg_config):
        candidates.append(Path(xdg_config) / "retroarch" / "playlists")
    candidates.extend([
        home / ".config" / "retroarch" / "playlists",
        home / ".var" / "app" / "org.libretro.RetroArch" / "config" / "retroarch" / "playlists",
    ])
    result: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = _resolved_directory(candidate)
        if resolved is not None and resolved not in seen:
            seen.add(resolved)
            result.append(resolved)
    return result


def _local_rom(value: str, directory: Path) -> Path | None:
    """Check the file behind the playlist entry without opening ROMs or archives."""
    if (not value.strip() or len(value) > 4096
            or not value.isprintable() or "://" in value):
        return None
    path = directory / value
    try:
        if path.is_file():
            return path
        # RetroArch can identify an archive member as archive.zip#game.gba.
        archive, _, member = value.partition("#")
        if member and Path(archive).suffix.lower() in {".zip", ".7z"}:
            container = directory / archive
            if container.is_file():
                return path
    except (OSError, ValueError):
        pass
    return None


def scan_retroarch_directories(
    directories: Sequence[Path],
) -> tuple[list[GameCandidate], list[str]]:
    games: list[GameCandidate] = []
    warnings: list[str] = []
    entries_seen = 0
    for directory in directories:
        root = Path(directory)
        if not root.is_dir():
            continue
        playlists: list[Path] = []
        truncated = False
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    if not entry.name.endswith(".lpl"):
                        continue
                    if len(playlists) >= MAX_PLAYLISTS:
                        truncated = True
                        break
                    candidate = Path(entry.path)
                    if not candidate.is_symlink() and candidate.is_file():
                        playlists.append(candidate)
        except OSError:
            warnings.append("Some RetroArch playlists could not be read.")
            continue
        if truncated:
            warnings.append("Some RetroArch playlists were left unscanned.")
        playlists.sort()
        for playlist in playlists:
            data = _read_bytes(playlist, MAX_PLAYLIST_BYTES)
            if data is None:
                continue
            try:
                parsed = json.loads(data.decode("utf-8"))
            except (UnicodeError, ValueError, RecursionError):
                warnings.append("Some RetroArch playlists could not be read.")
                continue
            if isinstance(parsed, dict):
                parsed = parsed.get("items") or parsed.get("entries") or []
            if not isinstance(parsed, list):
                continue
            context = _digest(str(playlist))[:16]
            for entry in parsed:
                if not isinstance(entry, dict):
                    continue
                entries_seen += 1
                if entries_seen > MAX_PLAYLIST_ENTRIES:
                    warnings.append("Some RetroArch entries were left unscanned.")
                    return games, warnings
                title = entry.get("label")
                rom_path = entry.get("path")
                if not isinstance(rom_path, str):
                    continue
                local = _local_rom(rom_path, playlist.parent)
                if local is None:
                    continue
                if not isinstance(title, str) or not title.strip():
                    title = local.stem
                provider_id = _digest(rom_path)[:24]
                title = _clean_title(title)
                if title is None:
                    continue
                games.append(
                    GameCandidate(
                        id=f"retroarch:{context}:{provider_id}",
                        title=title,
                        source="RetroArch",
                        context_path=str(local),
                        provider="retroarch",
                        provider_id=provider_id,
                        context=context,
                    )
                )
    return games, warnings


# ---------------------------------------------------------------------------
# Combined on-demand scan


def _digest(value: str) -> str:
    import hashlib

    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _shortcut_rows(data: bytes) -> list[dict[bytes, bytes]]:
    """Read Steam's binary KeyValues subset, retaining only inventory fields."""
    offset = 0
    rows: list[dict[bytes, bytes]] = []

    def string() -> bytes:
        nonlocal offset
        end = data.index(b"\0", offset)
        value = data[offset:end]
        offset = end + 1
        return value

    def read_object(depth: int, row: dict[bytes, bytes]) -> None:
        nonlocal offset
        while offset < len(data):
            kind = data[offset]
            offset += 1
            if kind == 8:
                return
            key = string().lower()
            if kind == 0:
                if depth == 0 and key.isdigit() and len(rows) < 4096:
                    entry: dict[bytes, bytes] = {}
                    read_object(1, entry)
                    rows.append(entry)
                elif depth == 1 and key == b"tags":
                    read_object(2, {})
                else:
                    raise ValueError("Unsupported shortcut structure")
            elif kind in (1, 2) and depth:
                if kind == 1:
                    value = string()
                else:
                    value = data[offset:offset + 4]
                    offset += 4
                if depth == 1 and key in (b"appname", b"exe", b"icon", b"ishidden"):
                    if key in row or (kind == 2) != (key == b"ishidden"):
                        raise ValueError("Invalid shortcut field")
                    row[key] = value
            else:
                raise ValueError("Unsupported shortcut type")
        raise ValueError("Truncated shortcut list")

    if not data.startswith(b"\x00shortcuts\x00"):
        raise ValueError("Invalid shortcut list")
    offset = len(b"\x00shortcuts\x00")
    read_object(0, {})
    if data[offset:] not in (b"", b"\x08"):
        raise ValueError("Unexpected trailing shortcut data")
    return rows


def _scan_steam_shortcuts(roots: Sequence[Path], games: dict[str, GameCandidate]) -> list[str]:
    """Match direct game files only. Never interpret launch options or shortcut IDs."""
    from .game_files import game_file

    known = {game.context_path for game in games.values() if game.context_path}
    warning = ["Some Steam shortcuts could not be scanned."]
    incomplete = False
    remaining = 4096
    for root in roots:
        users = root / "userdata"
        if not users.is_dir() or users.is_symlink():
            continue
        try:
            with os.scandir(users) as accounts:
                for index, account in enumerate(accounts):
                    if index >= 64:
                        return warning
                    if not account.name.isdecimal() or not account.is_dir(follow_symlinks=False):
                        continue
                    config = Path(account.path) / "config"
                    path = config / "shortcuts.vdf"
                    if config.is_symlink() or not path.exists():
                        continue
                    data = _read_bytes(path, MAX_METADATA_BYTES)
                    try:
                        rows = _shortcut_rows(data or b"")
                    except ValueError:
                        incomplete = True
                        continue
                    remaining -= len(rows)
                    if remaining < 0:
                        return warning
                    for row in rows:
                        if int.from_bytes(row.get(b"ishidden", b""), "little"):
                            continue
                        try:
                            name = _clean_title(row.get(b"appname", b"").decode())
                            exe = row.get(b"exe", b"").decode().strip()
                        except UnicodeError:
                            incomplete = True
                            continue
                        if exe.startswith('"') and exe.endswith('"'):
                            exe = exe[1:-1]
                        if (not name or exe in known or not game_file(exe)
                                or _clean_title(exe, 4096) != exe or not Path(exe).is_file()):
                            continue
                        icon = row.get(b"icon", b"").decode(errors="replace").strip('"')
                        key = _digest(exe)
                        ident = f"steam-shortcut:{key}"
                        games[ident] = GameCandidate(
                            ident, name, "Steam shortcut", "desktop", key,
                            icon=_desktop_icon(icon), context_path=exe,
                        )
                        known.add(exe)
        except OSError:
            incomplete = True
    return warning if incomplete else []


def scan_installed_games(
    now: float | None = None,
    *,
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    flatpak: bool | None = None,
) -> LibraryScan:
    """Run one bounded local scan.  It is deliberately never scheduled here."""
    timestamp = float(time.time() if now is None else now)
    environment = os.environ if env is None else env
    home_dir = Path.home() if home is None else Path(home)
    is_flatpak = bool(environment.get("FLATPAK_ID")) if flatpak is None else flatpak
    if is_flatpak:
        return LibraryScan((), timestamp, (_FLATPAK_NOTE,), available=False)
    games: dict[str, GameCandidate] = {}
    warnings: list[str] = []
    steam_roots = _steam_roots_for(home_dir, environment)
    steam_games, steam_warnings = scan_steam_roots(steam_roots)
    for candidate in steam_games:
        games.setdefault(candidate.id, candidate)
    warnings.extend(steam_warnings)
    desktop_games, desktop_warnings = scan_desktop_directories(
        _desktop_application_dirs(home_dir, environment)
    )
    from .game_inventory import combine_shortcuts, scan_launchers

    installed, launcher_warnings = scan_launchers(home_dir, environment)
    warnings.extend(launcher_warnings)
    for candidate in combine_shortcuts(desktop_games, installed):
        games.setdefault(candidate.id, candidate)
    warnings.extend(desktop_warnings)
    retroarch_games, retroarch_warnings = scan_retroarch_directories(
        _retroarch_directories(home_dir, environment)
    )
    for candidate in retroarch_games:
        games.setdefault(candidate.id, candidate)
    warnings.extend(retroarch_warnings)
    warnings.extend(_scan_steam_shortcuts(steam_roots, games))
    ordered = tuple(sorted(games.values(), key=lambda item: (item.title.casefold(), item.id)))
    return LibraryScan(ordered, timestamp, tuple(dict.fromkeys(warnings)), available=True)
