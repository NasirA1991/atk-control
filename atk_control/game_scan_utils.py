"""Shared standard-library helpers for bounded local game metadata scans."""

from __future__ import annotations

import hashlib
import os
import stat
import unicodedata
from pathlib import Path


def read_bounded_bytes(path: Path, limit: int) -> bytes | None:
    """Read a regular, non-symlink file up to ``limit`` bytes."""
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


def clean_title(value: object, limit: int = 200) -> str | None:
    """Normalize and validate a display title from local metadata."""
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFC", value.strip())
    if not text or len(text) > limit:
        return None
    if any(unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in text):
        return None
    return text


def sha256_digest(value: str) -> str:
    """Return the hex SHA-256 digest for a UTF-8 string."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
