"""Local icon candidates for the design study. No network, command execution or game scan."""

import os
import re
import stat
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")


def steam_candidate(cache, app_id):
    """A narrow cache heuristic for a known ID, never evidence of installation."""
    if not re.fullmatch(r"[1-9][0-9]{0,9}", app_id):
        return None
    directory = cache / app_id
    if directory.is_symlink():
        return None
    try:
        matches = []
        with os.scandir(directory) as entries:
            for i, entry in enumerate(entries):
                if i >= 128:
                    return None
                if re.fullmatch(r"[a-fA-F0-9]{40}\.jpg", entry.name) and entry.is_file(
                    follow_symlinks=False
                ):
                    matches.append(Path(entry.path))
        return matches[0] if len(matches) == 1 else None
    except OSError:
        return None


def candidates(provider, root, key):
    """Suggest files under an approved icon directory. This never grants file access."""
    if (
        not isinstance(key, str)
        or not 1 <= len(key.encode("utf8")) <= 160
        or key in {".", ".."}
        or key != key.strip()
        or any(c in key for c in ("/", "\\", ":"))
        or not key.isprintable()
    ):
        return ()
    if provider == "minigalaxy" and not re.fullmatch(r"[0-9]+", key):
        return ()
    stems = {"lutris": "lutris_" + key}
    extensions = {
        "heroic": ("png", "jpg"),
        "lutris": ("png",),
        "faugus": ("png",),
        "minigalaxy": ("png",),
        "dolphin": ("png",),
        "pcsx2": ("png", "jpg"),
        "retroarch": ("png",),
    }
    return tuple(root / f"{stems.get(provider, key)}.{ext}" for ext in extensions.get(provider, ()))


def desktop_icon(metadata):
    """Read a preselected desktop entry from bounded bytes. Never evaluate Exec."""
    from gi.repository import GLib

    if not metadata or len(metadata) > 65536:
        return None
    entry = GLib.KeyFile()
    try:
        entry.load_from_data(metadata.decode("utf-8"), len(metadata), GLib.KeyFileFlags.NONE)
        if entry.get_string("Desktop Entry", "Type") != "Application":
            return None
        value = entry.get_string("Desktop Entry", "Icon")
    except (UnicodeError, GLib.Error, ValueError):
        return None
    if not value or not value.isprintable():
        return None
    if Path(value).is_absolute():
        return ("requires-approved-root", value)
    if re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", value):
        return ("theme", value)
    return None


def steam_pixbuf(path):
    """Decode a bounded Steam thumbnail only. Return None for any unexpected input."""
    from gi.repository import GdkPixbuf, GLib

    if path is None:
        return None
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 65536:
                return None
            data = f.read(65537)
        if len(data) != info.st_size or not data.startswith(b"\xff\xd8"):
            return None
        loader = GdkPixbuf.PixbufLoader.new_with_type("jpeg")
        size = []

        def limit(image, width, height):
            size.append((width, height))
            image.set_size(32, 32)

        loader.connect("size-prepared", limit)
        try:
            loader.write(data)
        finally:
            loader.close()
        return loader.get_pixbuf() if size == [(32, 32)] else None
    except (OSError, GLib.Error):
        return None
