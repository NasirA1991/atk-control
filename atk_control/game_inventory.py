"""On-demand inventory from known local metadata. No launcher code is executed."""

from __future__ import annotations

import json
import re
import shlex
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import replace
from itertools import islice
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .game_files import game_file
from .game_library import _clean_title, _digest, _read_bytes
from .game_profiles import GameCandidate

MAX_ITEMS = 5000
MAX_METADATA = 8 * 1024 * 1024
CLIENTS = {"ea-app", "ubisoft-connect", "epic-games", "battle-net", "battlenet", "steam", "gog-galaxy"}


def _text(path: Path, limit: int = 256 * 1024) -> str:
    return (_read_bytes(path, limit) or b"").decode("utf-8-sig", errors="replace")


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


def _candidate(source, root, key, title, exe=None, icon=None):
    name = _clean_title(title)
    if not name or not _clean_title(key):
        return
    context = _digest(str(root))[:16]
    ident = f"launcher:{source.lower()}:{context}:{_digest(key)[:24]}"
    path = str(exe) if exe and game_file(str(exe)) and len(str(exe)) <= 4096 and exe.is_file() else ""
    # Keep the existing desktop provider compatible with older local stores.
    yield GameCandidate(ident, name, source, "desktop", key, context, icon, path)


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
                                  _icon(icons / f"{key}.jpg", icons / f"{key}.png"))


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
        yield from _candidate("Heroic", root / "gog_store", key, names.get(key) or row.get("title"),
                              _path(row.get("executable"), directory),
                              _icon(directory / "support/icon.png", root / "icons" / f"{key}.png"))


def _faugus(root: Path):
    for row in _rows(_json(root / "games.json")):
        key = _component(row.get("gameid"))
        exe = _path(row.get("path"))
        if not key or key.lower() in CLIENTS or row.get("hidden") or row.get("category"):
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
        bottle = _component(entry["bottle"].get("path"))
        key = _component(entry.get("id"))
        if not bottle or not key:
            continue
        directory = root / "bottles" / bottle
        if bottle not in cache:
            records = _mapping(directory / "bottle.yml").get("External_Programs")
            cache[bottle] = records if isinstance(records, dict) else {}
        program = cache[bottle].get(key)
        if not isinstance(program, dict):
            continue
        exe = _wine(program.get("path"), directory)
        if exe and exe.is_file():
            yield from _candidate("Bottles", directory, key, entry.get("name") or program.get("name"),
                                  exe, _icon(_path(entry.get("icon"))))


def _wine(value, prefix: Path) -> Path | None:
    if isinstance(value, str) and value[:3].lower() in ("c:/", "c:\\"):
        return _path(value[3:].lstrip("/\\"), prefix / "drive_c")
    return _path(value)


def _lutris(root: Path, config: Path):
    db = root / "pga.db"
    if not db.is_absolute() or db.is_symlink() or not db.is_file() or db.stat().st_size > 128 * 1024 * 1024:
        return
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='games'").fetchone():
            return
        query = ("SELECT id,name,slug,configpath,directory,executable FROM games "
                 "WHERE installed=1 AND configpath != '' LIMIT ?")
        for ident, title, slug, configpath, directory, executable in conn.execute(query, (MAX_ITEMS,)):
            key = _component(configpath)
            if not key:
                continue
            game = _mapping(config / "games" / f"{key}.yml").get("game")
            if not isinstance(game, dict):
                continue
            value = game.get("exe") or executable
            prefix = _path(game.get("prefix"))
            exe = (_wine(value, prefix) if prefix else None) or _path(value, _path(directory))
            icon = root.parent / "icons/hicolor/128x128/apps" / f"lutris_{_component(slug)}.png"
            yield from _candidate("Lutris", root, str(ident), title, exe, _icon(icon))


def _children(root: Path):
    if root.is_dir() and not root.is_symlink():
        yield from (p for p in islice(root.iterdir(), MAX_ITEMS) if not p.is_symlink())


def _prism(root: Path):
    for instance in _children(root / "instances"):
        cfg = dict(line.split("=", 1) for line in _text(instance / "instance.cfg").splitlines() if "=" in line)
        if not cfg or cfg.get("InstanceType") not in (None, "", "OneSix") or not (instance / "mmc-pack.json").is_file():
            continue
        icon = _component(cfg.get("iconKey"))
        yield from _candidate("Prism Launcher", root, cfg.get("uuid") or instance.name,
                              cfg.get("name") or instance.name, None,
                              _icon(instance / "icon.png", root / "icons" / f"{icon}.png"))


def _gog(root: Path):
    for directory in _children(root):
        if not directory.is_dir():
            continue
        info = _text(directory / "gameinfo").splitlines()
        icon = _icon(directory / "support/icon.png", directory / "thumbnail.jpg")
        if len(info) >= 5 and info[4].isdecimal():
            yield from _candidate("Minigalaxy", root, info[4], info[0], None, icon)
            continue
        for manifest in islice(directory.glob("goggame-*.info"), 32):
            data = _json(manifest)
            if not isinstance(data, dict) or not str(data.get("gameId")).isdecimal():
                continue
            task = next((t for t in _rows(data.get("playTasks"))
                         if t.get("type") == "FileTask" and t.get("path")), None)
            if task:
                yield from _candidate("Minigalaxy", root, str(data["gameId"]), data.get("name"),
                                      _path(task["path"], directory), icon)
                break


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
    apps = home / ".var/app"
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
        ])
        settings = _json(root("io.github.sharkwouter.Minigalaxy", "config") / "minigalaxy/config.json")
        directory = _path(settings.get("install_dir")) if isinstance(settings, dict) else None
        if directory or not sandbox:
            scans.append(_gog(directory or home / "GOG Games"))

    games: dict[str, GameCandidate] = {}
    warnings = []
    for reader in scans:
        try:
            for game in reader:
                games.setdefault(game.id, game)
        except (OSError, ValueError, sqlite3.Error):
            warnings.append("Some launcher entries could not be read.")
    return list(games.values()), warnings


def shortcut_key(source: str, command: str) -> str:
    """Extract stable IDs from known exports, without invoking the command."""
    try:
        args = shlex.split(command)
        for index, arg in enumerate(args):
            if source == "Heroic" and arg.startswith("heroic://launch?"):
                query = parse_qs(urlsplit(arg).query, max_num_fields=32)
                return _component(query.get("appName", [""])[0])
            if source == "Lutris" and arg.startswith("lutris:rungameid/"):
                return _component(arg.rsplit("/", 1)[-1])
            if (source, arg) in {("Faugus", "--game"), ("Prism Launcher", "--launch")}:
                return _component(args[index + 1])
    except (ValueError, IndexError):
        pass
    return ""


def combine_shortcuts(shortcuts: list[GameCandidate], installed: list[GameCandidate]):
    """Preserve shortcut IDs already used in links. Skip ambiguous joins."""
    matches: dict[tuple[str, str], list[GameCandidate]] = {}
    for game in installed:
        matches.setdefault((game.source, game.provider_id), []).append(game)
    merged = set()
    for shortcut in shortcuts:
        candidates = matches.get((shortcut.source, shortcut.context), [])
        if len(candidates) == 1:
            game = candidates[0]
            merged.add(game.id)
            yield replace(shortcut, icon=shortcut.icon or game.icon,
                          context_path=shortcut.context_path or game.context_path)
        else:
            yield shortcut
    yield from (game for game in installed if game.id not in merged)
