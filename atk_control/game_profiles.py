"""Local enrolled-mouse identity, profile names and game-profile data.

This module deliberately has no HID, D-Bus or GTK dependency.  It stores
private local metadata only: renaming a profile or linking a game can never
reach a mouse through this code.  The application/worker layers are the only
places allowed to request a guarded profile switch.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import math
import os
import secrets
import stat
import tempfile
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from . import config
from .protocol import DeviceInfo
from .state import MouseState

PROFILE_COUNT = 4
STORE_VERSION = 1
STORE_FILENAME = "game-profiles.json"
MAX_STORE_BYTES = 8 * 1024 * 1024
MAX_ENROLLMENTS = 512
NAME_CHAR_LIMIT = 24
DEFAULT_AUTOMATION_SOURCE = "gamemode"
AUTOMATION_SOURCES = ("gamemode",)
_DIGEST_LENGTH = 64
_SALT_LENGTH = 32
_LOAD_ERROR = "Could not read local profile data. It was left unchanged."
_NEWER_ERROR = "Local profile data is from a newer ATK Control version."


class _StoreVersionTooNew(ValueError):
    """Raised when a local store was written by a newer schema version."""


# ---------------------------------------------------------------------------
# User-facing labels


def default_profile_name(slot: int) -> str:
    return f"Profile {slot}"


def default_profile_names() -> tuple[str, ...]:
    return tuple(default_profile_name(slot) for slot in range(1, PROFILE_COUNT + 1))


def normalize_profile_names(
    values: Sequence[str], *, count: int = PROFILE_COUNT
) -> tuple[str, ...]:
    """Validate and normalize local profile names.

    Slot numbers are stable; empty fields fall back to their defaults.
    Names are local metadata, so Unicode is allowed but control, format and
    surrogate characters are not.  Comparison for collisions uses NFC and
    case-folding.
    """
    if isinstance(values, str) or len(values) != count:
        raise ValueError(f"Enter a name for each of the {count} profiles.")
    result: list[str] = []
    seen: set[str] = set()
    for slot, raw in enumerate(values, 1):
        if not isinstance(raw, str):
            raise ValueError("Profile names must be text.")
        name = unicodedata.normalize("NFC", raw.strip()) or default_profile_name(slot)
        if len(name) > NAME_CHAR_LIMIT:
            raise ValueError("Use up to 24 visible characters per name.")
        if any(unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in name):
            raise ValueError("Use up to 24 visible characters per name.")
        folded = name.casefold()
        if folded in seen:
            raise ValueError("Give each profile a different name.")
        seen.add(folded)
        result.append(name)
    return tuple(result)


def profile_name(names: Sequence[str], slot: int) -> str:
    """Return the validated name for one slot, falling back to its default."""
    if 1 <= slot <= len(names) and names[slot - 1]:
        return names[slot - 1]
    return default_profile_name(slot)


def profile_choice_label(
    names: Sequence[str], slot: int, *, separator: str = " · "
) -> str:
    """Show a slot number when the name differs from the built-in default."""
    name = profile_name(names, slot)
    if name == default_profile_name(slot):
        return name
    return f"{slot}{separator}{name}"


# ---------------------------------------------------------------------------
# Enrolled-mouse identity


@dataclass(frozen=True)
class DeviceIdentity:
    """The stable-enough facts used to match a local enrollment.

    ``rf_id`` and ``hid_unique`` are raw identifiers held only in memory for
    hashing.  They are excluded from repr so an exception or debug log cannot
    accidentally echo them; the store keeps only keyed digests.
    """

    protocol: str
    vendor_id: int
    product_id: int
    cid: int | None
    mid: int | None
    link: str
    receiver_pid: int | None
    rf_id: str = field(default="", repr=False)
    hid_unique: str = field(default="", repr=False)

    @property
    def has_strong(self) -> bool:
        return bool(self.rf_id or self.hid_unique)

    @property
    def strong_material(self) -> str:
        tokens: list[str] = []
        if self.rf_id:
            tokens.append("rf:" + self.rf_id)
        if self.hid_unique:
            tokens.append("hid:" + self.hid_unique)
        return "\n".join(sorted(tokens))

    @property
    def context_material(self) -> str:
        return json.dumps(
            {
                "version": 1,
                "protocol": self.protocol,
                "vendor_id": self.vendor_id,
                "product_id": self.product_id,
                "cid": self.cid,
                "mid": self.mid,
                "link": self.link,
                "receiver_pid": self.receiver_pid,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )


def identity_from_device(
    state: MouseState, info: DeviceInfo | None = None
) -> DeviceIdentity | None:
    """Build a local identity from the worker's current confirmed state.

    The receiver's pairing identifier is used only for a receiver link.  A
    non-empty HID_UNIQ is also used.  No raw identifier is written by this
    function or by the store.
    """
    vendor_id = int(state.vendor_id or 0)
    product_id = int(state.product_id or 0)
    if not vendor_id and info is not None:
        vendor_id = int(info.vendor_id or 0)
    if not product_id and info is not None:
        product_id = int(info.product_id or 0)
    if not vendor_id and not product_id and state.cid is None and state.mid is None:
        return None
    if state.via_receiver:
        link = "receiver"
        rf_id = (state.rf_id or "").strip()
        receiver_pid = state.receiver_pid
    elif state.wired:
        link = "wired"
        rf_id = ""
        receiver_pid = None
    else:
        link = "unknown"
        rf_id = ""
        receiver_pid = None
    hid_unique = (info.unique_id if info is not None else "").strip()
    return DeviceIdentity(
        protocol=(state.protocol or "v1"),
        vendor_id=vendor_id,
        product_id=product_id,
        cid=state.cid,
        mid=state.mid,
        link=link,
        receiver_pid=receiver_pid,
        rf_id=rf_id,
        hid_unique=hid_unique,
    )


def _keyed_digest(salt: str, kind: str, material: str) -> str:
    salt_bytes = bytes.fromhex(salt)
    message = kind.encode("ascii") + b"\x00" + material.encode("utf-8")
    return hmac.new(salt_bytes, message, hashlib.sha256).hexdigest()


def identity_keys(identity: DeviceIdentity, salt: str) -> tuple[str | None, str]:
    """Return ``(strong_key, weak_key)`` for one identity and store salt."""
    weak = _keyed_digest(salt, "weak", identity.context_material)
    strong = None
    if identity.has_strong:
        strong = _keyed_digest(
            salt,
            "strong",
            identity.context_material + "\x00" + identity.strong_material,
        )
    return strong, weak


# ---------------------------------------------------------------------------
# Store records and views


@dataclass(frozen=True)
class EnrollmentSummary:
    """A safe, display-only summary of one local enrollment."""

    id: str
    names: tuple[str, ...]
    created: float
    matched_strong: bool = False

    @property
    def label(self) -> str:
        return enrollment_label(self)


@dataclass(frozen=True)
class Resolution:
    """The outcome of matching the current identity against the store."""

    automatic: str | None
    candidates: tuple[EnrollmentSummary, ...]
    strong: bool


@dataclass(frozen=True)
class ProfileView:
    """Everything the UI needs to render the local identity section."""

    identity_available: bool
    strong_identity: bool
    active_id: str | None
    automatic: bool
    candidates: tuple[EnrollmentSummary, ...]
    names: tuple[str, ...]
    can_create: bool
    can_save: bool
    error: str | None


def enrollment_label(summary: EnrollmentSummary) -> str:
    """A short human label for an enrollment picker.

    Uses the first custom profile name and the local creation timestamp.  It
    is intentionally not stored: renaming a profile updates it immediately.
    """
    custom = [
        name
        for slot, name in enumerate(summary.names, 1)
        if name != default_profile_name(slot)
    ]
    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(summary.created))
    if custom:
        return f"{custom[0]} · saved {stamp}"
    return f"Saved mouse · {stamp}"


def _valid_digest(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == _DIGEST_LENGTH
        and all(char in "0123456789abcdefABCDEF" for char in value)
    )


def _valid_slot(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= PROFILE_COUNT


def _finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) >= 0.0
    )


def _empty_document() -> dict[str, Any]:
    return {
        "version": STORE_VERSION,
        "salt": secrets.token_hex(16),
        "enrollments": {},
        "games": {},
        "library_scanned": None,
    }


def _default_automation() -> dict[str, Any]:
    return {
        "enabled": False,
        "source": DEFAULT_AUTOMATION_SOURCE,
        "target": None,
    }


def _validate_automation(raw: object) -> dict[str, Any]:
    if raw is None:
        return _default_automation()
    if not isinstance(raw, dict):
        raise ValueError("Automation data is invalid.")
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("Automation data is invalid.")
    source = raw.get("source", DEFAULT_AUTOMATION_SOURCE)
    if source not in AUTOMATION_SOURCES:
        raise ValueError("Automation source is invalid.")
    target = raw.get("target")
    if target is not None and not _valid_slot(target):
        raise ValueError("Automation target is invalid.")
    return {"enabled": enabled, "source": source, "target": target}


def _validate_enrollment(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Enrollment data is invalid.")
    created = raw.get("created")
    if not _finite_number(created):
        raise ValueError("Enrollment timestamp is invalid.")
    strong = raw.get("strong")
    if strong is not None and not _valid_digest(strong):
        raise ValueError("Enrollment identity is invalid.")
    weak = raw.get("weak")
    if not _valid_digest(weak):
        raise ValueError("Enrollment identity is invalid.")
    names_raw = raw.get("names")
    if not isinstance(names_raw, list):
        raise ValueError("Enrollment names are invalid.")
    try:
        names = list(normalize_profile_names(names_raw))
    except ValueError as exc:
        raise ValueError("Enrollment names are invalid.") from exc
    snapshots = raw.get("snapshots", {})
    if not isinstance(snapshots, dict):
        raise ValueError("Profile snapshots are invalid.")
    links_raw = raw.get("links", {})
    if not isinstance(links_raw, dict):
        raise ValueError("Game links are invalid.")
    links: dict[str, int] = {}
    for game_id, slot in links_raw.items():
        if not isinstance(game_id, str) or not game_id or len(game_id) > 200:
            raise ValueError("Game links are invalid.")
        if not _valid_slot(slot):
            raise ValueError("Game links are invalid.")
        links[game_id] = slot
    automation = _validate_automation(raw.get("automation"))
    return {
        "created": float(created),
        "strong": strong,
        "weak": weak,
        "names": names,
        "snapshots": copy.deepcopy(snapshots),
        "links": links,
        "automation": automation,
    }


def _validate_game_map(raw: object) -> dict[str, dict[str, Any]]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("Game library is invalid.")
    games: dict[str, dict[str, Any]] = {}
    for game_id, record in raw.items():
        if not isinstance(game_id, str) or not game_id or len(game_id) > 200:
            raise ValueError("Game library is invalid.")
        if not isinstance(record, dict):
            raise ValueError("Game library is invalid.")
        games[game_id] = copy.deepcopy(record)
    return games


def _validate_document(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Local profile data has an unexpected format.")
    version = raw.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise ValueError("Local profile data has an unexpected format.")
    if version > STORE_VERSION:
        raise _StoreVersionTooNew("Local profile data is from a newer version.")
    if version != STORE_VERSION:
        raise ValueError("Local profile data has an unexpected format.")
    salt = raw.get("salt")
    if not (
        isinstance(salt, str)
        and len(salt) == _SALT_LENGTH
        and all(char in "0123456789abcdefABCDEF" for char in salt)
    ):
        raise ValueError("Local profile data has an unexpected format.")
    enrollments_raw = raw.get("enrollments")
    if not isinstance(enrollments_raw, dict):
        raise ValueError("Enrollment data is invalid.")
    enrollments: dict[str, dict[str, Any]] = {}
    for enrollment_id, record in enrollments_raw.items():
        if (
            not isinstance(enrollment_id, str)
            or not enrollment_id
            or len(enrollment_id) > 64
        ):
            raise ValueError("Enrollment data is invalid.")
        enrollments[enrollment_id] = _validate_enrollment(record)
    games = _validate_game_map(raw.get("games"))
    scanned = raw.get("library_scanned")
    if scanned is not None and not _finite_number(scanned):
        raise ValueError("Library timestamp is invalid.")
    return {
        "version": STORE_VERSION,
        "salt": salt.lower(),
        "enrollments": enrollments,
        "games": games,
        "library_scanned": None if scanned is None else float(scanned),
    }


def _atomic_write_json(path: Path, payload: bytes) -> None:
    """Write private JSON with the same durability guarantees as config."""
    parent = path.parent
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        info = parent.lstat()
        if stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid():
            mode = stat.S_IMODE(info.st_mode)
            tightened = mode & ~0o077
            if tightened != mode:
                os.chmod(parent, tightened)
    except OSError:
        pass
    temporary: str | None = None
    try:
        fd, temporary = tempfile.mkstemp(
            prefix=".game-profiles-", suffix=".json", dir=parent, text=False
        )
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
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


def store_path() -> Path:
    return config.config_dir() / STORE_FILENAME


class GameProfileStore:
    """Private local store for enrollment names, links and game metadata."""

    def __init__(
        self,
        *,
        path: Path,
        data: dict[str, Any],
        writable: bool = True,
        error: str | None = None,
    ) -> None:
        self.path = Path(path)
        self._data = data
        self.writable = writable
        self.error = error

    @classmethod
    def load(cls, path: Path | None = None) -> "GameProfileStore":
        target = Path(path) if path is not None else store_path()
        empty = _empty_document()
        try:
            info = target.stat()
        except FileNotFoundError:
            return cls(path=target, data=empty)
        except OSError:
            return cls(path=target, data=empty, writable=False, error=_LOAD_ERROR)
        try:
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("not a regular file")
            if info.st_size > MAX_STORE_BYTES:
                raise ValueError("file is too large")
            raw_bytes = target.read_bytes()
            if len(raw_bytes) > MAX_STORE_BYTES:
                raise ValueError("file is too large")
            raw = json.loads(raw_bytes.decode("utf-8"))
            data = _validate_document(raw)
        except _StoreVersionTooNew:
            return cls(path=target, data=empty, writable=False, error=_NEWER_ERROR)
        except (OSError, UnicodeError, ValueError, RecursionError):
            return cls(path=target, data=empty, writable=False, error=_LOAD_ERROR)
        return cls(path=target, data=data)

    @property
    def salt(self) -> str:
        return str(self._data["salt"])

    @property
    def data(self) -> dict[str, Any]:
        """A defensive copy of the persisted document."""
        return copy.deepcopy(self._data)

    @property
    def enrollments(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self._data["enrollments"])

    @property
    def games(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self._data["games"])

    def _commit(self, candidate: dict[str, Any]) -> bool:
        if not self.writable:
            return False
        try:
            validated = _validate_document(candidate)
            encoded = (
                json.dumps(validated, indent=2, ensure_ascii=False) + "\n"
            ).encode("utf-8")
            if len(encoded) > MAX_STORE_BYTES:
                raise ValueError("local profile data is too large")
        except _StoreVersionTooNew:
            self.error = "Local profile data is from a newer version."
            return False
        except (ValueError, TypeError, RecursionError):
            self.error = "Local profile data could not be saved."
            return False
        try:
            _atomic_write_json(self.path, encoded)
        except OSError:
            self.error = "Could not save local profile data."
            return False
        self._data = validated
        self.error = None
        return True

    # -- lookups -----------------------------------------------------------
    def names(self, enrollment_id: str | None) -> tuple[str, ...] | None:
        if not enrollment_id:
            return None
        record = self._data["enrollments"].get(enrollment_id)
        if record is None:
            return None
        return tuple(record["names"])

    def name(self, enrollment_id: str | None) -> str | None:
        names = self.names(enrollment_id)
        return names[0] if names else None

    def created(self, enrollment_id: str) -> float | None:
        record = self._data["enrollments"].get(enrollment_id)
        return None if record is None else float(record["created"])

    def summaries(self) -> tuple[EnrollmentSummary, ...]:
        records = self._data["enrollments"]
        result = [
            EnrollmentSummary(
                id=enrollment_id,
                names=tuple(record["names"]),
                created=float(record["created"]),
            )
            for enrollment_id, record in records.items()
        ]
        result.sort(key=lambda item: item.created, reverse=True)
        return tuple(result)

    def resolve(self, identity: DeviceIdentity | None) -> Resolution:
        if identity is None:
            return Resolution(None, (), False)
        strong_key, weak_key = identity_keys(identity, self.salt)
        records = self._data["enrollments"]
        strong_matches: list[tuple[str, dict[str, Any]]] = []
        weak_matches: list[tuple[str, dict[str, Any]]] = []
        for enrollment_id, record in records.items():
            if strong_key is not None and record.get("strong") == strong_key:
                strong_matches.append((enrollment_id, record))
            elif record.get("weak") == weak_key:
                weak_matches.append((enrollment_id, record))
        if len(strong_matches) == 1:
            enrollment_id, _record = strong_matches[0]
            return Resolution(enrollment_id, (), True)
        by_id: dict[str, tuple[dict[str, Any], bool]] = {}
        for enrollment_id, record in strong_matches:
            by_id[enrollment_id] = (record, True)
        for enrollment_id, record in weak_matches:
            by_id.setdefault(enrollment_id, (record, False))
        candidates = [
            EnrollmentSummary(
                id=enrollment_id,
                names=tuple(record["names"]),
                created=float(record["created"]),
                matched_strong=matched_strong,
            )
            for enrollment_id, (record, matched_strong) in by_id.items()
        ]
        candidates.sort(key=lambda item: (not item.matched_strong, -item.created))
        return Resolution(None, tuple(candidates), identity.has_strong)

    # -- mutations ---------------------------------------------------------
    def create_enrollment(
        self,
        identity: DeviceIdentity,
        values: Sequence[str] | None = None,
        *,
        now: float | None = None,
    ) -> str | None:
        if not self.writable:
            return None
        records = self._data["enrollments"]
        if len(records) >= MAX_ENROLLMENTS:
            self.error = "Too many saved mice for the local profile file."
            return None
        try:
            names = list(normalize_profile_names(values)) if values is not None else list(
                default_profile_names()
            )
        except ValueError as exc:
            self.error = str(exc)
            return None
        strong_key, weak_key = identity_keys(identity, self.salt)
        enrollment_id = uuid.uuid4().hex
        while enrollment_id in records:
            enrollment_id = uuid.uuid4().hex
        candidate = copy.deepcopy(self._data)
        candidate["enrollments"][enrollment_id] = {
            "created": float(time.time() if now is None else now),
            "strong": strong_key,
            "weak": weak_key,
            "names": names,
            "snapshots": {},
            "links": {},
            "automation": _default_automation(),
        }
        if not self._commit(candidate):
            return None
        return enrollment_id

    def set_names(self, enrollment_id: str, values: Sequence[str]) -> bool:
        if not self.writable:
            return False
        if enrollment_id not in self._data["enrollments"]:
            self.error = "This local mouse is no longer saved."
            return False
        try:
            names = list(normalize_profile_names(values))
        except ValueError as exc:
            self.error = str(exc)
            return False
        if tuple(self._data["enrollments"][enrollment_id]["names"]) == tuple(names):
            self.error = None
            return True
        candidate = copy.deepcopy(self._data)
        candidate["enrollments"][enrollment_id]["names"] = names
        return self._commit(candidate)

    # -- future-facing data accessors used by the Game Profiles page --------
    def game(self, game_id: str) -> dict[str, Any] | None:
        record = self._data["games"].get(game_id)
        return None if record is None else copy.deepcopy(record)

    def library_timestamp(self) -> float | None:
        value = self._data.get("library_scanned")
        return None if value is None else float(value)

    def links(self, enrollment_id: str | None) -> dict[str, int]:
        if not enrollment_id:
            return {}
        record = self._data["enrollments"].get(enrollment_id)
        return {} if record is None else dict(record["links"])

    def automation(self, enrollment_id: str | None) -> dict[str, Any]:
        if not enrollment_id:
            return _default_automation()
        record = self._data["enrollments"].get(enrollment_id)
        if record is None:
            return _default_automation()
        return dict(record["automation"])

    def snapshot(self, enrollment_id: str, slot: int) -> dict[str, Any] | None:
        if not enrollment_id:
            return None
        record = self._data["enrollments"].get(enrollment_id)
        if record is None:
            return None
        snapshot = record["snapshots"].get(str(slot))
        return None if snapshot is None else copy.deepcopy(snapshot)


class GameProfileService:
    """Stateful app-facing selection layer over :class:`GameProfileStore`.

    The service never talks to a mouse.  ``observe`` receives fresh worker
    state, resolves the connection's local enrollment, and exposes a
    display-only view.  Strong identities may be selected automatically; weak
    identities require ``confirm`` for this connection.  The app owns the
    callback used to refresh the window and tray after a local mutation.
    """

    def __init__(self, store: GameProfileStore) -> None:
        self.store = store
        self.on_change: Callable[[], None] | None = None
        self.revision = 0
        self._identity: DeviceIdentity | None = None
        self._generation: int | None = None
        self._resolution = Resolution(None, (), False)
        self._active: str | None = None
        self._automatic = False
        self._names = default_profile_names()
        self._confirmed: str | None = None
        self._creation_attempted: DeviceIdentity | None = None
        self._view = self._make_view()

    # -- read API ----------------------------------------------------------
    @property
    def identity(self) -> DeviceIdentity | None:
        return self._identity

    @property
    def active_id(self) -> str | None:
        return self._active

    @property
    def names(self) -> tuple[str, ...]:
        return self._names

    @property
    def view(self) -> ProfileView:
        return self._view

    def _make_view(self) -> ProfileView:
        return ProfileView(
            identity_available=self._identity is not None,
            strong_identity=bool(self._identity is not None and self._identity.has_strong),
            active_id=self._active,
            automatic=self._automatic,
            candidates=self._resolution.candidates,
            names=self._names,
            can_create=bool(
                self._identity is not None
                and self.store.writable
                and self._resolution.automatic is None
                and not any(
                    candidate.matched_strong
                    for candidate in self._resolution.candidates
                )
            ),
            can_save=bool(self._active is not None and self.store.writable),
            error=self.store.error,
        )

    def _publish(self, *, notify: bool) -> bool:
        before = self._view
        after = self._make_view()
        changed = before != after
        self._view = after
        if changed:
            self.revision += 1
        if notify and self.on_change is not None:
            self.on_change()
        return changed

    # -- observation -------------------------------------------------------
    def _resolve(self) -> None:
        if self._identity is None:
            self._resolution = Resolution(None, (), False)
            self._active = None
            self._automatic = False
            self._names = default_profile_names()
            return
        resolution = self.store.resolve(self._identity)
        active: str | None = None
        automatic = False
        if resolution.automatic is not None:
            active = resolution.automatic
            automatic = True
        elif self._confirmed is not None and any(
            candidate.id == self._confirmed for candidate in resolution.candidates
        ):
            active = self._confirmed
        elif (
            resolution.strong
            and not resolution.candidates
            and self.store.writable
            and self._creation_attempted != self._identity
        ):
            # A new strongly identified mouse gets a local enrollment at first
            # sight.  An ambiguous or weak match is never auto-created.
            self._creation_attempted = self._identity
            created = self.store.create_enrollment(self._identity)
            if created is not None:
                resolution = self.store.resolve(self._identity)
                active = created
                automatic = True
        if active is None:
            self._resolution = resolution
            self._active = None
            self._automatic = False
            self._names = default_profile_names()
            return
        self._resolution = resolution
        self._active = active
        self._automatic = automatic
        self._names = self.store.names(active) or default_profile_names()

    def observe(
        self,
        state: MouseState,
        info: DeviceInfo | None = None,
        generation: int | None = None,
    ) -> bool:
        """Resolve names for a fresh worker state.

        Returns True when the rendered local-profile view changed.  It never
        calls ``on_change`` because it runs inside the app's state callback.
        """
        if generation != self._generation:
            self._generation = generation
            self._confirmed = None
        identity = identity_from_device(state, info)
        if identity != self._identity:
            self._identity = identity
            self._creation_attempted = None
            if identity is None:
                self._confirmed = None
        self._resolve()
        return self._publish(notify=False)

    def disconnect(self) -> bool:
        self._identity = None
        self._generation = None
        self._confirmed = None
        self._creation_attempted = None
        self._resolution = Resolution(None, (), False)
        self._active = None
        self._automatic = False
        self._names = default_profile_names()
        return self._publish(notify=False)

    # -- user actions ------------------------------------------------------
    def confirm(self, enrollment_id: str) -> bool:
        if not any(candidate.id == enrollment_id for candidate in self._resolution.candidates):
            return False
        self._confirmed = enrollment_id
        self._creation_attempted = None
        self._resolve()
        self._publish(notify=True)
        return True

    def create_new(self) -> str | None:
        if self._identity is None or not self.store.writable:
            return None
        if self._resolution.automatic is not None:
            return None
        if any(candidate.matched_strong for candidate in self._resolution.candidates):
            self.store.error = "This mouse already has a strongly identified local identity."
            self._publish(notify=True)
            return None
        self._creation_attempted = self._identity
        created = self.store.create_enrollment(self._identity)
        if created is None:
            self._publish(notify=True)
            return None
        self._confirmed = created
        self._resolve()
        self._publish(notify=True)
        return created

    def save_names(self, values: Sequence[str]) -> bool:
        if self._active is None:
            self.store.error = "Choose the saved mouse for this connection first."
            self._publish(notify=True)
            return False
        if not self.store.writable:
            self._publish(notify=True)
            return False
        saved = self.store.set_names(self._active, values)
        self._resolve()
        self._publish(notify=True)
        return saved


def names_for_device(
    store: GameProfileStore, state: MouseState, info: DeviceInfo | None = None
) -> tuple[str, ...] | None:
    """CLI helper: names for a strongly matched device, without mutating."""
    identity = identity_from_device(state, info)
    if identity is None:
        return None
    resolution = store.resolve(identity)
    if resolution.automatic is None:
        return None
    return store.names(resolution.automatic)
