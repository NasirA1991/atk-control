"""Bounded local game-icon decoding and private icon import.

Only local files are read.  No network image fetch or remote icon theme exists.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib  # noqa: E402

from . import config  # noqa: E402

MAX_ICON_BYTES = 512 * 1024
STEAM_ICON_BYTES = 65_536
ICON_IMPORT_SIZE = 64


def _read_regular(path: Path, limit: int) -> bytes | None:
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


def _image_type(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8"):
        return "jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def load_icon_pixbuf(
    path: Path | str | None,
    *,
    size: int = 32,
    limit: int = MAX_ICON_BYTES,
) -> GdkPixbuf.Pixbuf | None:
    """Decode a bounded PNG/JPEG/WebP file into a square preview."""
    if path is None or not 8 <= size <= 256:
        return None
    data = _read_regular(Path(path), limit)
    if data is None:
        return None
    kind = _image_type(data)
    if kind is None:
        return None
    try:
        loader = GdkPixbuf.PixbufLoader.new_with_type(kind)
    except GLib.Error:
        return None
    dimensions: list[tuple[int, int]] = []

    def prepare(image, width: int, height: int) -> None:
        dimensions.append((width, height))
        image.set_size(size, size)

    loader.connect("size-prepared", prepare)
    try:
        try:
            loader.write(data)
        finally:
            loader.close()
    except GLib.Error:
        return None
    if not dimensions or any(width <= 0 or height <= 0 for width, height in dimensions):
        return None
    if max(max(width, height) for width, height in dimensions) > 16_384:
        return None
    try:
        return loader.get_pixbuf()
    except GLib.Error:
        return None


def import_game_icon(source: Path | str) -> str | None:
    """Validate a user-chosen image and copy it into ATK Control's private data.

    The copy is needed in Flatpak, where a file-chooser grant may not survive
    a restart.  It also ensures later previews never reopen the original file.
    """
    pixbuf = load_icon_pixbuf(source, size=ICON_IMPORT_SIZE)
    if pixbuf is None:
        return None
    directory = config.config_dir() / "game-icons"
    temporary: str | None = None
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(
            prefix=".game-icon-", suffix=".png", dir=directory, text=False
        )
        os.close(fd)
        pixbuf.savev(temporary, "png", [], [])
        os.chmod(temporary, 0o600)
        target = directory / f"{uuid.uuid4().hex}.png"
        os.replace(temporary, target)
        temporary = None
        return str(target)
    except (OSError, GLib.Error, TypeError):
        return None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def icon_initials(title: str) -> str:
    """Return at most two initials for a local game title."""
    tokens = re.findall(r"[^\W_]+", title, flags=re.UNICODE)
    if not tokens:
        return "?"
    if len(tokens) == 1:
        letters = tokens[0][:2]
    else:
        letters = tokens[0][:1] + tokens[1][:1]
    return letters.upper() or "?"


def avatar_color_index(game_id: str) -> int:
    digest = hashlib.sha256(game_id.encode("utf-8")).digest()
    return digest[0] % 6
