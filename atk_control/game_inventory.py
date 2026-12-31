"""On-demand inventory from known local metadata. No launcher code is executed."""

from __future__ import annotations

import configparser
import json
import re
import shlex
import sqlite3
import struct
from collections.abc import Mapping
from contextlib import closing
from dataclasses import replace
from itertools import islice
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .game_files import game_file
from .game_profiles import GameCandidate
from .game_scan_utils import clean_title, read_bounded_bytes, sha256_digest

MAX_ITEMS = 5000
MAX_METADATA = 8 * 1024 * 1024
CLIENTS = {"ea-app", "ubisoft-connect", "epic-games", "battle-net", "battlenet", "steam", "gog-galaxy"}


def _text(path: Path, limit: int = 256 * 1024) -> str:
    return (read_bounded_bytes(path, limit) or b"").decode("utf-8-sig", errors="replace")


def _json(path: Path):
    try:
        return json.loads(_text(path, MAX_METADATA))
    except (ValueError, RecursionError):
        return {}


def _rows(value):
    if isinstance(value, list):
        yield from (row for row in value[:MAX_ITEMS] if isinstance(row, dict))


def _component(value: object) -> str:
    return value if isinstance(value, str) and value.isprintable() and 0 < len(value) <= 200 and (
        value not in {".", ".."} and "/" not in value and "\\" not in value
    ) else ""


def _path(value: object, base: Path | None = None) -> Path | None:
    if not isinstance(value, str) or not value.isprintable() or not 0 < len(value) <= 4096:
        return None
    path = Path(value.replace("\\", "/"))
    if ".." in path.parts:
        return None
    if path.is_absolute():
        return path
    return base / path if base else None


def _icon(*paths: Path | None) -> dict[str, str] | None:
    for path in paths:
        if (path and path.is_absolute() and len(str(path)) <= 4096
                and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
                and not path.is_symlink() and path.is_file() and path.stat().st_size <= 524288):
            return {"kind": "file", "value": str(path)}
    return None


# Lutris service IDs and Heroic runners identify stores independently of the
# launcher. Never infer a store from a title, prefix name or Wine executable.
LUTRIS_STORES = {
    "egs": "Epic Games Store", "gog": "GOG", "steam": "Steam", "ea_app": "EA app",
    "ubisoft": "Ubisoft Connect", "battlenet": "Battle.net", "amazon": "Amazon Games",
    "itchio": "itch.io", "humblebundle": "Humble Bundle",
}
HEROIC_STORES = {"legendary": "Epic Games Store", "gog": "GOG", "nile": "Amazon Games"}


def _candidate(source, root, key, title, exe=None, icon=None, *, storefront=""):
    name = clean_title(title)
    if not name or not clean_title(key):
        return
    context = sha256_digest(str(root))[:16]
    ident = f"launcher:{source.lower()}:{context}:{sha256_digest(key)[:24]}"
    path = str(exe) if exe and game_file(str(exe)) and len(str(exe)) <= 4096 and exe.is_file() else ""
    # Keep the existing desktop provider compatible with older local stores.
    yield GameCandidate(ident, name, source, "desktop", key, context, icon, path, storefront=storefront)


def _legendary(root: Path, source: str, icons: Path):
    installed = _json(root / "installed.json")
    if not isinstance(installed, dict):
        return
    for key, row in islice(installed.items(), MAX_ITEMS):
        if not isinstance(row, dict) or not _component(key):
            continue
        if any(row.get(k) for k in ("is_dlc", "is_preloaded", "needs_verification")):
            continue
        directory = _path(row.get("install_path"))
        if directory and directory.is_dir():
            exe = _path(row.get("executable"), directory)
            yield from _candidate(source, root, key, row.get("title"), exe,
                                  _icon(icons / f"{key}.jpg", icons / f"{key}.png"),
                                  storefront="Epic Games Store")


def _heroic(root: Path):
    yield from _legendary(root / "legendaryConfig/legendary", "Heroic", root / "icons")
    installed = _json(root / "gog_store/installed.json")
    if not isinstance(installed, dict) or not installed.get("installed"):
        return
    library = _json(root / "store_cache/gog_library.json")
    if not isinstance(library, dict):
        return
    names = {str(row.get("app_name")): row.get("title") for row in _rows(library.get("games"))}
    for row in _rows(installed["installed"]):
        key = str(row.get("appName"))
        directory = _path(row.get("install_path"))
        if row.get("is_dlc") or not key.isdecimal() or not directory or not directory.is_dir():
            continue
        title = names.get(key) or row.get("title") or _gog_local_title(directory, key)
        if not title:
            continue
        yield from _candidate("Heroic", root / "gog_store", key, title,
                              _path(row.get("executable"), directory),
                              _icon(directory / "support/icon.png", root / "icons" / f"{key}.png"),
                              storefront="GOG")


def _faugus(root: Path):
    for row in _rows(_json(root / "games.json")):
        key = _component(row.get("gameid"))
        exe = _path(row.get("path"))
        if not key or key.lower() in CLIENTS or row.get("hidden"):
            continue
        if exe and exe.is_file() and game_file(str(exe)):
            yield from _candidate("Faugus", root, key, row.get("title"), exe,
                                  _icon(_path(row.get("icon")), root / "icons" / f"{key}.png"))


def _mapping(path: Path) -> dict:
    """Read only indented scalar mappings from Bottles and Lutris configs."""
    result: dict = {}
    stack = [(-1, result)]
    for line in _text(path, 2 * 1024 * 1024).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.strip().partition(":")
        indent = len(line) - len(line.lstrip(" "))
        if not sep or indent > 16 or not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            continue
        while indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        value = value.strip()
        if not value:
            parent[key] = {}
            stack.append((indent, parent[key]))
        elif value.startswith('"'):
            try:
                decoded = json.loads(value)
                if isinstance(decoded, str):
                    parent[key] = decoded
            except ValueError:
                continue
        elif value.startswith("'") and value.endswith("'"):
            parent[key] = value[1:-1].replace("''", "'")
        else:
            parent[key] = value
    return result


def _bottles(root: Path):
    cache: dict[str, dict] = {}
    for entry in islice(_mapping(root / "library.yml").values(), MAX_ITEMS):
        if not isinstance(entry, dict) or not isinstance(entry.get("bottle"), dict):
            continue
        raw_path = entry["bottle"].get("path")
        bottle = _component(raw_path)
        key = _component(entry.get("id"))
        if not key:
            continue
        directory: Path | None = None
        program_root: Path | None = None
        absolute = (
            Path(raw_path)
            if isinstance(raw_path, str) and Path(raw_path).is_absolute()
            else None
        )
        steam_name = (
            _component(entry["bottle"].get("name"))
            if entry.get("steam") else ""
        )
        if steam_name:
            virtual = root / "steam" / steam_name
            if (virtual / "bottle.yml").is_file():
                directory = virtual
                program_root = (
                    absolute if absolute is not None and absolute.is_dir()
                    else virtual
                )
        if directory is None and absolute is not None:
            program_root = absolute
            if entry.get("steam") and (absolute.parent / "bottle.yml").is_file():
                directory = absolute.parent
            else:
                directory = absolute
        elif directory is None and bottle:
            directory = program_root = root / "bottles" / bottle
        if (directory is None or program_root is None or not directory.is_dir()
                or not (directory / "bottle.yml").is_file()):
            continue
        cache_key = str(directory)
        if cache_key not in cache:
            records = _mapping(directory / "bottle.yml").get("External_Programs")
            cache[cache_key] = records if isinstance(records, dict) else {}
        program = cache[cache_key].get(key)
        if not isinstance(program, dict):
            continue
        exe = _wine(program.get("path"), program_root)
        if exe and exe.is_file():
            name = entry.get("name") or program.get("name")
            title_part = _component(name)
            yield from _candidate("Bottles", directory, key, entry.get("name") or program.get("name"),
                                  exe, _icon(
                                      _path(entry.get("icon")),
                                      directory / "icons" / f"{title_part}.png" if title_part else None,
                                      directory / "icons" / f"{key}.png",
                                  ))


def _wine(value, prefix: Path) -> Path | None:
    if isinstance(value, str) and value[:3].lower() in ("c:/", "c:\\"):
        return _path(value[3:].lstrip("/\\"), prefix / "drive_c")
    return _path(value)


def _lutris(root: Path, config: Path):
    settings = _lutris_settings(root, config)
    custom_db = _path(settings.get("pga_path")) if settings else None
    db = custom_db if custom_db is not None and custom_db.is_absolute() else root / "pga.db"
    if not db.is_absolute() or db.is_symlink() or not db.is_file() or db.stat().st_size > 128 * 1024 * 1024:
        return
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='games'").fetchone():
            return
        columns = {row[1] for row in conn.execute("PRAGMA table_info(games)")}
        service = "service" if "service" in columns else "NULL"
        query = (f"SELECT id,name,slug,configpath,directory,executable,{service} FROM games "
                 "WHERE installed=1 AND configpath != '' LIMIT ?")
        for ident, title, slug, configpath, directory, executable, store in conn.execute(query, (MAX_ITEMS,)):
            key = _component(configpath)
            if not key:
                continue
            game = None
            for base in (config, root):
                game = _mapping(base / "games" / f"{key}.yml").get("game")
                if isinstance(game, dict):
                    break
            if not isinstance(game, dict):
                continue
            value = game.get("exe") or executable
            prefix = _path(game.get("prefix"))
            exe = (_wine(value, prefix) if prefix else None) or _path(value, _path(directory))
            icon = root.parent / "icons/hicolor/128x128/apps" / f"lutris_{_component(slug)}.png"
            yield from _candidate("Lutris", root, str(ident), title, exe, _icon(icon),
                                  storefront=LUTRIS_STORES.get(store, ""))


def _lutris_settings(root: Path, config: Path) -> dict[str, str]:
    """Read the user's pga_path override without following config symlinks."""
    for directory in (config, root):
        data = read_bounded_bytes(directory / "lutris.conf", 64 * 1024)
        if data is None:
            continue
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string(data.decode("utf-8"))
            return dict(parser.items("lutris"))
        except (UnicodeError, configparser.Error):
            continue
    return {}


def _children(root: Path):
    if root.is_dir() and not root.is_symlink():
        yield from (p for p in islice(root.iterdir(), MAX_ITEMS) if not p.is_symlink())


def _ini_mapping(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in _text(path, 256 * 1024).splitlines():
        key, separator, value = line.strip().partition("=")
        if not separator or not key or key.startswith(("#", ";", "[")):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                value = value[1:-1]
        result[key.strip()] = value if isinstance(value, str) else ""
    return result


def _prism_root(root: Path, value: object) -> Path | None:
    if not isinstance(value, str) or not value.strip() or len(value) > 4096:
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else root / path


def _prism_icon(root: Path, instance: Path, icon_key: object) -> dict[str, str] | None:
    direct = _icon(instance / "icon.png")
    if direct is not None:
        return direct
    key = _component(icon_key)
    if not key:
        return None
    candidates = [key] if Path(key).suffix.casefold() in {".png", ".jpg", ".jpeg", ".webp"} else [
        key + extension for extension in (".png", ".jpg", ".jpeg", ".webp")
    ]
    for name in candidates:
        icon = _icon(root / name)
        if icon is not None:
            return icon
    return None


def _prism(root: Path):
    settings: dict[str, str] = {}
    for name in ("prismlauncher.cfg", "polymc.cfg", "multimc.cfg"):
        candidate = root / name
        if candidate.is_file() and not candidate.is_symlink():
            settings = _ini_mapping(candidate)
            if settings:
                break
    roots: list[Path] = []
    default = _prism_root(root, settings.get("InstanceDir", "instances"))
    if default is not None:
        roots.append(default)
    try:
        extra = json.loads(settings.get("AdditionalInstanceDirs", "[]"))
    except (TypeError, ValueError):
        extra = []
    if isinstance(extra, list):
        for value in extra[:16]:
            path = _prism_root(root, value)
            if path is not None and path not in roots:
                roots.append(path)
    icons = _prism_root(root, settings.get("IconsDir", "icons")) or root / "icons"
    seen: set[str] = set()
    for instance_root in roots:
        for instance in _children(instance_root):
            cfg = _ini_mapping(instance / "instance.cfg")
            if not cfg or cfg.get("InstanceType") not in (None, "", "OneSix"):
                continue
            key = cfg.get("uuid") or instance.name
            if key in seen:
                continue
            seen.add(key)
            yield from _candidate("Prism Launcher", root, key,
                                  cfg.get("name") or instance.name, None,
                                  _prism_icon(icons, instance, cfg.get("iconKey")))


def _gog_icon(directory: Path, caches: tuple[Path, ...], key: str) -> dict[str, str] | None:
    paths = [directory / "support/icon.png", directory / "thumbnail.jpg"]
    for cache in caches:
        paths.extend([
            cache / "icons" / f"{key}.png",
            cache / "thumbnails" / f"{key}.jpg",
        ])
    return _icon(*paths)


def _gog_local_title(directory: Path, key: str) -> str | None:
    data = _json(directory / f"goggame-{key}.info")
    if isinstance(data, dict):
        title = clean_title(data.get("name"))
        if title:
            return title
    info = _text(directory / "gameinfo").splitlines()
    if len(info) >= 5 and info[4] == key:
        return clean_title(info[0])
    return None


def _gog(root: Path, caches: tuple[Path, ...] = ()):
    for directory in _children(root):
        if not directory.is_dir():
            continue
        info = _text(directory / "gameinfo").splitlines()
        if len(info) >= 5 and info[4].isdecimal():
            yield from _candidate(
                "Minigalaxy", root, info[4], info[0], None,
                _gog_icon(directory, caches, info[4]),
            )
            continue
        for manifest in islice(directory.glob("goggame-*.info"), 32):
            data = _json(manifest)
            if not isinstance(data, dict) or not str(data.get("gameId")).isdecimal():
                continue
            task = next((t for t in _rows(data.get("playTasks"))
                         if t.get("type") == "FileTask" and t.get("path")), None)
            if task:
                yield from _candidate("Minigalaxy", root, str(data["gameId"]), data.get("name"),
                                      _path(task["path"], directory),
                                      _gog_icon(directory, caches, str(data["gameId"])))
                break


def _sfo_title(path: Path) -> str | None:
    """Read a UTF-8 TITLE value from a bounded PS3 PARAM.SFO."""
    data = read_bounded_bytes(path, 512 * 1024)
    if data is None or len(data) < 20 or data[:4] != b"\x00PSF":
        return None
    try:
        _version, key_start, data_start, count = struct.unpack_from("<IIII", data, 4)
    except struct.error:
        return None
    if count > 512 or 20 + count * 16 > len(data):
        return None
    entries: list[tuple[int, int, int, int, int]] = []
    for index in range(count):
        try:
            entries.append(struct.unpack_from("<HHIII", data, 20 + index * 16))
        except struct.error:
            return None
    titles: dict[str, str] = {}
    for key_offset, _format, length, _maximum, data_offset in entries:
        if length > 512 or key_offset >= len(data) or data_offset >= len(data):
            continue
        key_begin = key_start + key_offset
        value_begin = data_start + data_offset
        if key_begin < 0 or value_begin < 0 or key_begin >= len(data):
            continue
        key_end = data.find(b"\x00", key_begin, min(len(data), key_begin + 64))
        if key_end < 0 or value_begin + length > len(data):
            continue
        key = data[key_begin:key_end].decode("ascii", errors="ignore")
        if key != "TITLE" and not key.startswith("TITLE_"):
            continue
        value = data[value_begin:value_begin + length].split(b"\x00", 1)[0]
        title = clean_title(value.decode("utf-8-sig", errors="replace"))
        if title:
            titles[key] = title
    return titles.get("TITLE") or titles.get("TITLE_0") or next(iter(titles.values()), None)


def _rpcs3(config: Path):
    for key, value in islice(_mapping(config / "games.yml").items(), MAX_ITEMS):
        title_id = _component(key)
        directory = _path(value)
        if not title_id or directory is None or not directory.is_dir():
            continue
        title = (
            _sfo_title(directory / "PS3_GAME/PARAM.SFO")
            or clean_title(directory.name)
            or title_id
        )
        icon = _icon(
            directory / "PS3_GAME/ICON0.PNG",
            directory / "ICON0.PNG",
        )
        if title:
            yield from _candidate("RPCS3", config, title_id, title, None, icon)


def _epic(prefix: Path):
    root = prefix / "drive_c/ProgramData/Epic/EpicGamesLauncher/Data/Manifests"
    for path in _children(root):
        if path.suffix != ".item":
            continue
        row = _json(path)
        if not isinstance(row, dict) or not isinstance(row.get("AppCategories"), list):
            continue
        key = _component(row.get("AppName"))
        if ("games" not in row["AppCategories"] or row.get("bIsIncompleteInstall")
                or not row.get("bIsExecutable") or row.get("MainGameAppName") not in (None, "", key)):
            continue
        exe = _path(row.get("LaunchExecutable"), _wine(row.get("InstallLocation"), prefix))
        if exe and exe.is_file():
            yield from _candidate("Epic Games", root, key, row.get("DisplayName"), exe)


def scan_launchers(home: Path, env: Mapping[str, str]) -> tuple[list[GameCandidate], list[str]]:
    """Inspect only standard roots, including exported Flatpak launcher data."""
    config = _path(env.get("XDG_CONFIG_HOME")) or home / ".config"
    data = _path(env.get("XDG_DATA_HOME")) or home / ".local/share"
    cache = _path(env.get("XDG_CACHE_HOME")) or home / ".cache"
    apps = home / ".var/app"
    minigalaxy_caches = (
        cache / "minigalaxy",
        apps / "io.github.sharkwouter.Minigalaxy" / "cache" / "minigalaxy",
    )
    scans = [_legendary(config / "legendary", "Legendary", config / "legendary/icons"),
             _epic(_path(env.get("WINEPREFIX")) or home / ".wine")]
    for sandbox in (False, True):
        def root(app, kind):
            if sandbox:
                return apps / app / kind
            return data if kind == "data" else config

        prism = root("org.prismlauncher.PrismLauncher", "data") / "PrismLauncher"
        if not sandbox:
            prism = _path(env.get("PRISMLAUNCHER_DATA_DIR")) or prism
        scans.extend([
            _heroic(root("com.heroicgameslauncher.hgl", "config") / "heroic"),
            _faugus(root("io.github.Faugus.faugus-launcher", "data") / "faugus-launcher"),
            _bottles(root("com.usebottles.bottles", "data") / "bottles"),
            _lutris(root("net.lutris.Lutris", "data") / "lutris", root("net.lutris.Lutris", "config") / "lutris"),
            _prism(prism),
            _rpcs3(root("net.rpcs3.RPCS3", "config") / "rpcs3"),
        ])
        settings = _json(root("io.github.sharkwouter.Minigalaxy", "config") / "minigalaxy/config.json")
        directory = _path(settings.get("install_dir")) if isinstance(settings, dict) else None
        if directory or not sandbox:
            scans.append(_gog(directory or home / "GOG Games", minigalaxy_caches))

    games: dict[str, GameCandidate] = {}
    warnings = []
    for reader in scans:
        try:
            for game in reader:
                games.setdefault(game.id, game)
        except (OSError, ValueError, sqlite3.Error):
            warnings.append("Some launcher entries could not be read.")
    return list(games.values()), warnings


def shortcut_info(source: str, command: str) -> tuple[str, str]:
    """Extract stable IDs from known exports, without invoking the command."""
    try:
        args = shlex.split(command)
        for index, arg in enumerate(args):
            if source == "Heroic" and arg.startswith("heroic://launch?"):
                query = parse_qs(urlsplit(arg).query, max_num_fields=32)
                return (_component(query.get("appName", [""])[0]),
                        HEROIC_STORES.get(query.get("runner", [""])[0], ""))
            if source == "Heroic" and arg.startswith("heroic://launch/"):
                parts = urlsplit(arg).path.strip("/").split("/")
                if len(parts) == 2 and parts[0] in HEROIC_STORES:
                    return _component(parts[1]), HEROIC_STORES[parts[0]]
            if source == "Lutris" and arg.startswith("lutris:rungameid/"):
                return _component(arg.rsplit("/", 1)[-1]), ""
            if (source, arg) in {("Faugus", "--game"), ("Prism Launcher", "--launch")}:
                return _component(args[index + 1]), ""
    except (ValueError, IndexError):
        pass
    return "", ""


def combine_shortcuts(shortcuts: list[GameCandidate], installed: list[GameCandidate]):
    """Resolve unique shortcut aliases to the installed game's stable ID."""
    matches: dict[tuple[str, str], list[GameCandidate]] = {}
    for game in installed:
        matches.setdefault((game.source, game.provider_id), []).append(game)
    merged = set()
    for shortcut in shortcuts:
        candidates = matches.get((shortcut.source, shortcut.context), [])
        if shortcut.storefront:
            candidates = [g for g in candidates if not g.storefront or g.storefront == shortcut.storefront]
        if len(candidates) == 1:
            game = candidates[0]
            merged.add(game.id)
            yield replace(
                game,
                title=shortcut.title or game.title,
                icon=shortcut.icon or game.icon,
                storefront=shortcut.storefront or game.storefront,
                context_path=shortcut.context_path or game.context_path,
            )
        else:
            yield shortcut
    yield from (game for game in installed if game.id not in merged)
