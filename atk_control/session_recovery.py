"""Private, atomic recovery record for an owned game-profile session."""

from __future__ import annotations

import json
import math
import os
import stat
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping

from . import config

RECOVERY_VERSION = 1
RECOVERY_FILENAME = "game-session-recovery.json"
MAX_RECOVERY_BYTES = 64 * 1024
_RECOVERY_SOURCES = ("manual", "gamemode", "linked")
_RECOVERY_ERROR = "Could not write the game-session recovery record; no profile was switched."


def recovery_path() -> Path:
    return config.config_dir() / RECOVERY_FILENAME


def _valid_slot(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 4


def _validate(record: object) -> dict[str, Any]:
    if not isinstance(record, Mapping):
        raise ValueError("Recovery record is invalid.")
    if record.get("version") != RECOVERY_VERSION:
        raise ValueError("Recovery record version is invalid.")
    session_id = record.get("session_id")
    if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
        raise ValueError("Recovery record session is invalid.")
    enrollment_id = record.get("enrollment_id")
    if enrollment_id is not None and (
        not isinstance(enrollment_id, str) or len(enrollment_id) > 64
    ):
        raise ValueError("Recovery record enrollment is invalid.")
    source = record.get("source", "manual")
    if source not in _RECOVERY_SOURCES:
        raise ValueError("Recovery record source is invalid.")
    baseline = record.get("baseline")
    target = record.get("target")
    if not _valid_slot(baseline) or not _valid_slot(target) or baseline == target:
        raise ValueError("Recovery record profiles are invalid.")
    created_at = record.get("created_at")
    if (
        not isinstance(created_at, (int, float))
        or isinstance(created_at, bool)
        or not math.isfinite(float(created_at))
        or float(created_at) < 0
    ):
        raise ValueError("Recovery record timestamp is invalid.")
    generation = record.get("generation", 0)
    if not isinstance(generation, int) or isinstance(generation, bool) or generation < 0:
        raise ValueError("Recovery record generation is invalid.")
    return {
        "version": RECOVERY_VERSION,
        "session_id": session_id,
        "enrollment_id": enrollment_id,
        "source": source,
        "baseline": baseline,
        "target": target,
        "created_at": float(created_at),
        "generation": generation,
    }


def write_record(
    *,
    session_id: str,
    enrollment_id: str | None,
    source: str,
    baseline: int,
    target: int,
    generation: int,
    created_at: float | None = None,
) -> bool:
    """Atomically write the private record; failure must block a start."""
    try:
        record = _validate({
            "version": RECOVERY_VERSION,
            "session_id": session_id,
            "enrollment_id": enrollment_id,
            "source": source,
            "baseline": baseline,
            "target": target,
            "created_at": float(time.time() if created_at is None else created_at),
            "generation": generation,
        })
        payload = (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if len(payload) > MAX_RECOVERY_BYTES:
            return False
        target_path = recovery_path()
        parent = target_path.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary: str | None = None
        try:
            fd, temporary = tempfile.mkstemp(
                prefix=".game-session-", suffix=".json", dir=parent, text=False
            )
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target_path)
            temporary = None
            try:
                directory_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                pass
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
        return True
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def load_record() -> dict[str, Any] | None:
    """Return the last unresolved record, never replaying its mutation."""
    path = recovery_path()
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECOVERY_BYTES:
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        return _validate(raw)
    except (OSError, ValueError, UnicodeError, RecursionError, TypeError):
        return None


def record_exists() -> bool:
    return recovery_path().exists()


def clear_record(session_id: str | None = None) -> bool:
    """Remove a resolved record, optionally only for one session."""
    path = recovery_path()
    try:
        if not path.exists():
            return True
        if session_id is not None:
            record = load_record()
            if record is None or record["session_id"] != session_id:
                # An unreadable or newer record cannot prove session ownership.
                # Only the explicit, session-free dismissal may remove it.
                return False
        path.unlink()
        return True
    except OSError:
        return False


def clear_if_session(session_id: str) -> bool:
    return clear_record(session_id)


def recovery_error() -> str:
    return _RECOVERY_ERROR
