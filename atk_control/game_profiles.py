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
import re
import secrets
import stat
import tempfile
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence, cast

from . import config
from .game_preview import snapshot_from_state, validate_snapshot
from .protocol import DeviceInfo
from .state import MouseState

PROFILE_COUNT = 4
STORE_VERSION = 1
STORE_FILENAME = "game-profiles.json"
MAX_STORE_BYTES = 8 * 1024 * 1024
MAX_ENROLLMENTS = 512
MAX_GAMES = 20_000
NAME_CHAR_LIMIT = 24
DEFAULT_AUTOMATION_SOURCE = "gamemode"
AUTOMATION_SOURCES = ("gamemode",)
_DIGEST_LENGTH = 64
_SALT_LENGTH = 32
_ASCII_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_ID_FORBIDDEN_RE = re.compile(r"[\r\n\t\x00]")
_LOAD_ERROR = "Could not read local profile data. It was left unchanged."
_NEWER_ERROR = "Local profile data is from a newer ATK Control version."
_UNSET = object()

GAME_PROVIDERS = frozenset({"steam", "desktop", "retroarch", "manual"})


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


def effective_target_slot(stored: object, current: int | None) -> int:
    """Resolve an unset automation target to a different starting profile."""
    if isinstance(stored, int) and not isinstance(stored, bool) and 1 <= stored <= 4:
        return stored
    return 2 if current == 1 else 1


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
        # A dongle's USB serial stays the same when its paired mouse changes.
        return bool(self.rf_id if self.link == "receiver" else self.hid_unique)

    @property
    def strong_material(self) -> str:
        # A receiver's USB serial identifies the dongle, not the mouse paired
        # to it.  Only the pairing token may form a strong receiver key.
        if self.link == "receiver":
            return "rf:" + self.rf_id if self.rf_id else ""
        return "hid:" + self.hid_unique if self.hid_unique else ""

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
    info_is_receiver = bool(getattr(info, "is_receiver", False))
    if state.via_receiver or info_is_receiver:
        link = "receiver"
        rf_id = _normalize_rf_id(state.rf_id)
        receiver_pid = state.receiver_pid
        if receiver_pid is None and info_is_receiver and info is not None:
            receiver_pid = info.product_id
    elif state.wired:
        link = "wired"
        rf_id = ""
        receiver_pid = None
    else:
        link = "unknown"
        rf_id = ""
        receiver_pid = None
    # A receiver's HID_UNIQ belongs to the dongle.  It must not make a mouse
    # unique, nor make the same pairing look like a new device after a dongle
    # serial change.
    hid_unique = ""
    if link != "receiver":
        hid_unique = _normalize_hid_unique(info.unique_id if info is not None else "")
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


def _normalize_rf_id(value: object) -> str:
    """Return a stable three-byte pairing token, or empty when unreliable."""
    if not isinstance(value, str):
        return ""
    if pairing_token_status(value) != "usable":
        return ""
    compact = "".join(value.split()).upper()
    return " ".join(compact[index:index + 2] for index in range(0, 6, 2))


def pairing_token_status(value: object) -> str:
    """Classify a receiver pairing token without returning it.

    The result is one of ``missing``, ``placeholder``, ``malformed`` or
    ``usable``.  This lets a local diagnostic explain why a receiver has no
    strong identity without printing, hashing or storing the raw token.
    """
    if not isinstance(value, str):
        return "missing" if value is None else "malformed"
    compact = "".join(value.split()).upper()
    if not compact:
        return "missing"
    if len(compact) != 6 or any(
        char not in "0123456789ABCDEF" for char in compact
    ):
        return "malformed"
    if compact in {"000000", "FFFFFF"}:
        return "placeholder"
    return "usable"


def _normalize_hid_unique(value: object) -> str:
    """Reject empty and obvious placeholder serials before using HID_UNIQ."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if len(value) < 4:
        return ""
    if any(unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in value):
        return ""
    compact = re.sub(r"[\s:.\-]", "", value).casefold()
    if len(compact) < 4 or len(set(compact)) == 1:
        return ""
    if compact in {"unknown", "none", "null", "default", "notset", "n/a"}:
        return ""
    return value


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


def identity_diagnosis(
    state: MouseState,
    info: DeviceInfo | None = None,
    *,
    resolution: "Resolution | None" = None,
) -> dict[str, object]:
    """Return a safe local explanation of the current identity.

    Only booleans, counts and a token classification are returned.  Raw RF
    tokens, HID serials and keyed digests are deliberately absent so the
    result can be shown in a terminal or support note.
    """
    identity = identity_from_device(state, info)
    if identity is None:
        return {
            "identity_available": False,
            "link": None,
            "receiver_pairing_token": "unknown",
            "strong_identity": False,
            "automatic_identity_eligible": False,
            "candidate_count": 0 if resolution is None else len(resolution.candidates),
            "automatic_selected": bool(
                resolution is not None and resolution.automatic is not None
            ),
        }
    token = (
        pairing_token_status(state.rf_id)
        if identity.link == "receiver" else "not applicable"
    )
    return {
        "identity_available": True,
        "link": identity.link,
        "receiver_pairing_token": token,
        "strong_identity": identity.has_strong,
        "automatic_identity_eligible": identity.has_strong,
        "candidate_count": 0 if resolution is None else len(resolution.candidates),
        "automatic_selected": bool(
            resolution is not None and resolution.automatic is not None
        ),
    }


# ---------------------------------------------------------------------------
# Store records and views


@dataclass(frozen=True)
class EnrollmentSummary:
    """A safe, display-only summary of one local enrollment.

    ``link_count`` and the weak-match flag are derived from the existing
    enrollment record.  Building a summary never reads the game library and
    never includes raw device identifiers.
    """

    id: str
    names: tuple[str, ...]
    created: float
    matched_strong: bool = False
    matched_weak: bool = False
    link_count: int = 0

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


@dataclass(frozen=True)
class GameCandidate:
    """One game returned by an on-demand library scan."""

    id: str
    title: str
    source: str
    provider: str
    provider_id: str
    context: str = ""
    icon: dict[str, str] | None = None
    context_path: str = ""
    storefront: str = ""


@dataclass(frozen=True)
class GameRecord:
    """A locally stored game-library entry."""

    id: str
    title: str
    source: str
    provider: str
    provider_id: str
    context: str
    icon: dict[str, str] | None
    title_custom: bool
    icon_custom: bool
    manual: bool
    context_path: str
    added: float
    missing: bool = False
    context_custom: bool = False
    storefront: str = ""

    @property
    def categories(self) -> tuple[str, ...]:
        """Display-only labels. Never used to match processes or change links."""
        source = {"Epic Games": "Epic Games Store", "Desktop shortcut": "Desktop",
                  "Manual": "Added manually"}.get(self.source, self.source)
        store = self.storefront or {"Minigalaxy": "GOG", "Legendary": "Epic Games Store"}.get(source)
        return (source, store) if store and store != source else (source,)


def profile_setup_prompt(view: ProfileView) -> str:
    """Explain the local choice without implying a hardware reset."""
    if view.error:
        return view.error
    if not view.candidates:
        if not view.can_create:
            return "Local profile names and game links are unavailable."
        return "Set up profile names and game links on this computer. Onboard settings stay unchanged."
    return "Choose a setup to see its game links. Your mouse settings stay unchanged."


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
    label = f"{custom[0] if custom else 'Game setup'} · created {stamp}"
    if summary.link_count <= 0:
        label += " · no linked games"
    else:
        suffix = "game" if summary.link_count == 1 else "games"
        label += f" · {summary.link_count} linked {suffix}"
    if summary.matched_strong:
        label += " · pairing match"
    elif summary.matched_weak:
        label += " · model/receiver match"
    return label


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


def _game_text(value: object, limit: int, *, required: bool) -> str:
    if not isinstance(value, str):
        raise ValueError("Game library data is invalid.")
    text = unicodedata.normalize("NFC", value.strip())
    if required and not text:
        raise ValueError("Game library data is invalid.")
    if len(text) > limit:
        raise ValueError("Game library data is invalid.")
    # ASCII has only C0 and DEL controls. Keep Unicode format and surrogate checks.
    if text.isascii():
        invalid = _ASCII_CONTROL_RE.search(text) is not None
    else:
        invalid = any(unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in text)
    if invalid:
        raise ValueError("Game library data is invalid.")
    return text


def _valid_game_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value.encode("utf-8")) <= 200
        and value == value.strip()
        and _ID_FORBIDDEN_RE.search(value) is None
    )


def _validate_icon(raw: object) -> dict[str, str] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("Game icon is invalid.")
    kind = raw.get("kind")
    value = raw.get("value")
    if kind == "theme":
        if (
            not isinstance(value, str)
            or not value
            or len(value) > 160
            or not value.isprintable()
            or any(char in "/\\" for char in value)
        ):
            raise ValueError("Game icon is invalid.")
    elif kind == "file":
        if (
            not isinstance(value, str)
            or not value.startswith("/")
            or len(value) > 4096
            or any(ord(char) < 0x20 or ord(char) == 0x7F for char in value)
        ):
            raise ValueError("Game icon is invalid.")
    else:
        raise ValueError("Game icon is invalid.")
    return {"kind": str(kind), "value": str(value)}


def _validate_game_record(game_id: str, raw: object) -> dict[str, Any]:
    if not _valid_game_id(game_id) or not isinstance(raw, dict):
        raise ValueError("Game library data is invalid.")
    title = _game_text(raw.get("title"), 200, required=True)
    source = _game_text(raw.get("source"), 60, required=True)
    provider = _game_text(raw.get("provider"), 32, required=True)
    if provider not in GAME_PROVIDERS:
        raise ValueError("Game library provider is invalid.")
    provider_id = _game_text(raw.get("provider_id"), 200, required=True)
    context = _game_text(raw.get("context", ""), 200, required=False)
    icon = _validate_icon(raw.get("icon"))
    title_custom = raw.get("title_custom", False)
    icon_custom = raw.get("icon_custom", False)
    manual = raw.get("manual", False)
    missing = raw.get("missing", False)
    context_custom = raw.get("context_custom", False)
    if not all(isinstance(flag, bool) for flag in (
        title_custom, icon_custom, manual, missing, context_custom
    )):
        raise ValueError("Game library flags are invalid.")
    context_path = _game_text(raw.get("context_path", ""), 4096, required=False)
    added = raw.get("added")
    if not _finite_number(added):
        raise ValueError("Game library timestamp is invalid.")
    return {
        "title": title,
        "source": source,
        "storefront": _game_text(raw.get("storefront", ""), 48, required=False),
        "provider": provider,
        "provider_id": provider_id,
        "context": context,
        "icon": icon,
        "title_custom": title_custom,
        "icon_custom": icon_custom,
        "manual": manual,
        "context_path": context_path,
        "added": float(cast(float, added)),
        "missing": missing,
        "context_custom": context_custom,
    }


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


def _default_detection() -> dict[str, Any]:
    return {"enabled": False, "consent": False}


def _validate_detection(raw: object) -> dict[str, Any]:
    if raw is None:
        return _default_detection()
    if not isinstance(raw, dict):
        raise ValueError("Game detection data is invalid.")
    enabled = raw.get("enabled", False)
    consent = raw.get("consent", False)
    if not isinstance(enabled, bool) or not isinstance(consent, bool):
        raise ValueError("Game detection data is invalid.")
    result = {"enabled": enabled and consent, "consent": consent}
    for key in ("files", "asked", "automatic", "hints"):
        value = raw.get(key, False)
        if not isinstance(value, bool):
            raise ValueError("Game detection data is invalid.")
        result[key] = value
    result["automatic"] = result["automatic"] and result["enabled"] and result["files"]
    return result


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
    validated_snapshots: dict[str, dict[str, Any]] = {}
    for slot_key, snapshot_raw in snapshots.items():
        if slot_key not in {"1", "2", "3", "4"}:
            raise ValueError("Profile snapshots are invalid.")
        try:
            validated_snapshots[slot_key] = validate_snapshot(
                snapshot_raw, slot=int(slot_key)
            )
        except ValueError as exc:
            raise ValueError("Profile snapshots are invalid.") from exc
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
    # Only explicitly opted-in games follow the default. Older files have none.
    default = raw.get("game_default")
    followers = raw.get("use_default", [])
    if default is not None and not _valid_slot(default):
        raise ValueError("Invalid default profile.")
    if (not isinstance(followers, list) or len(followers) > MAX_GAMES
            or any(not isinstance(key, str) or key in links for key in followers)
            or len(set(followers)) != len(followers) or (followers and default is None)):
        raise ValueError("Invalid default game assignments.")
    automation = _validate_automation(raw.get("automation"))
    detection = _validate_detection(raw.get("detection"))
    return {
        "created": float(cast(float, created)),
        "strong": strong,
        "weak": weak,
        "names": names,
        "snapshots": validated_snapshots,
        "links": links,
        "game_default": default,
        "use_default": list(followers),
        "automation": automation,
        "detection": detection,
    }


def _validate_game_map(
    raw: object, known: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("Game library is invalid.")
    if len(raw) > MAX_GAMES:
        raise ValueError("Game library is too large.")
    if raw is known:
        return raw
    games: dict[str, dict[str, Any]] = {}
    for game_id, record in raw.items():
        if known is not None and game_id in known and record is known[game_id]:
            games[game_id] = record
            continue
        if not _valid_game_id(game_id):
            raise ValueError("Game library is invalid.")
        games[game_id] = _validate_game_record(game_id, record)
    return games


def _validate_document(
    raw: object, known_games: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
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
    games = _validate_game_map(raw.get("games"), known_games)
    for enrollment in enrollments.values():
        if (any(game_id not in games for game_id in enrollment["links"])
                or any(key not in games for key in enrollment["use_default"])):
            raise ValueError("Game links are invalid.")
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
        self._revision = 0
        self.library_revision = 0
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

    def _candidate(self, *, edit_games: bool = False) -> dict[str, Any]:
        """Copy mutable enrollment data, sharing only validated game records.

        Game edits must replace entire records so the live store remains
        unchanged until the atomic write succeeds. File loads never reuse data.
        """
        candidate = self._data.copy()
        candidate["enrollments"] = copy.deepcopy(self._data["enrollments"])
        if edit_games:
            candidate["games"] = self._data["games"].copy()
        return candidate

    def _commit(self, candidate: dict[str, Any]) -> bool:
        if not self.writable:
            return False
        try:
            validated = _validate_document(candidate, self._data["games"])
            encoded = (
                json.dumps(validated, indent=2, ensure_ascii=False) + "\n"
            ).encode("utf-8")
        except _StoreVersionTooNew:
            self.error = "Local profile data is from a newer version."
            return False
        except (ValueError, TypeError, RecursionError):
            self.error = "Local profile data could not be saved."
            return False
        if len(encoded) > MAX_STORE_BYTES:
            # The size bound can bind before the game-count bound when
            # records carry context paths; name that cause specifically so
            # it is not mistaken for a validation or disk failure.
            self.error = (
                "The local profile file is too large for this game library."
            )
            return False
        try:
            _atomic_write_json(self.path, encoded)
        except OSError:
            self.error = "Could not save local profile data."
            return False
        if self._data["games"] != validated["games"]:
            self.library_revision += 1
        self._data = validated
        self._revision += 1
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
                link_count=len(record["links"]) + len(record["use_default"]),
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
                matched_weak=not matched_strong,
                link_count=len(record["links"]) + len(record["use_default"]),
            )
            for enrollment_id, (record, matched_strong) in by_id.items()
        ]
        candidates.sort(
            key=lambda item: (not item.matched_strong, -item.created, item.id)
        )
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
        candidate = self._candidate()
        candidate["enrollments"][enrollment_id] = {
            "created": float(time.time() if now is None else now),
            "strong": strong_key,
            "weak": weak_key,
            "names": names,
            "snapshots": {},
            "links": {},
            "automation": _default_automation(),
            "detection": _default_detection(),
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
        candidate = self._candidate()
        candidate["enrollments"][enrollment_id]["names"] = names
        return self._commit(candidate)

    # -- game library ------------------------------------------------------
    @staticmethod
    def _game_record(game_id: str, record: Mapping[str, Any]) -> GameRecord:
        icon = record.get("icon")
        return GameRecord(
            id=game_id,
            title=record["title"],
            source=record["source"],
            storefront=record.get("storefront", ""),
            provider=record["provider"],
            provider_id=record["provider_id"],
            context=record["context"],
            icon=None if icon is None else dict(icon),
            title_custom=bool(record["title_custom"]),
            icon_custom=bool(record["icon_custom"]),
            manual=bool(record["manual"]),
            context_path=record["context_path"],
            added=float(record["added"]),
            missing=bool(record.get("missing", False)),
            context_custom=bool(record.get("context_custom", False)),
        )

    def game_records(self) -> tuple[GameRecord, ...]:
        records = [
            self._game_record(game_id, record)
            for game_id, record in self._data["games"].items()
        ]
        records.sort(key=lambda item: (item.title.casefold(), item.id))
        return tuple(records)

    def game_count(self) -> int:
        return len(self._data["games"])

    def game(self, game_id: str) -> GameRecord | None:
        record = self._data["games"].get(game_id)
        return None if record is None else self._game_record(game_id, record)

    def merge_scan(
        self,
        candidates: Sequence[GameCandidate],
        *,
        scanned_at: float | None = None,
        complete: bool = True,
    ) -> bool:
        """Merge an on-demand scan without touching manual entries or overrides."""
        if not self.writable:
            return False
        now = float(time.time() if scanned_at is None else scanned_at)
        candidate = self._candidate(edit_games=True)
        linked = {key for entry in candidate["enrollments"].values()
                  for key in (*entry["links"], *entry["use_default"])}
        manual_paths = {record["context_path"] for record in candidate["games"].values()
                        if record["manual"] and record["context_path"]}
        seen: set[str] = set()
        for item in candidates:
            try:
                game_id = _game_text(item.id, 200, required=True)
                if not _valid_game_id(game_id):
                    raise ValueError("Game ID is invalid.")
                raw = {
                    "title": item.title,
                    "source": item.source,
                    "storefront": item.storefront,
                    "provider": item.provider,
                    "provider_id": item.provider_id,
                    "context": item.context,
                    "icon": item.icon,
                    "title_custom": False,
                    "icon_custom": False,
                    "manual": False,
                    "context_path": item.context_path,
                    "added": now,
                }
                normalized = _validate_game_record(game_id, raw)
            except (AttributeError, TypeError, ValueError):
                self.error = "The scanned game library contains invalid data."
                return False
            if game_id.startswith("steam-shortcut:") and normalized["context_path"] in manual_paths:
                continue
            existing = candidate["games"].get(game_id)
            seen.add(game_id)
            if existing is None:
                candidate["games"][game_id] = normalized
                continue
            if existing.get("manual"):
                continue
            updated = existing.copy()
            if not existing["title_custom"]:
                updated["title"] = normalized["title"]
            if not existing["icon_custom"]:
                updated["icon"] = normalized["icon"]
            if not existing.get("context_custom", False) and game_id not in linked:
                updated["context_path"] = normalized["context_path"]
            updated["missing"] = False
            updated["source"] = normalized["source"]
            updated["storefront"] = normalized["storefront"]
            updated["provider"] = normalized["provider"]
            updated["provider_id"] = normalized["provider_id"]
            updated["context"] = normalized["context"]
            if updated != existing:
                candidate["games"][game_id] = updated
        if complete:
            for game_id, record in candidate["games"].items():
                if game_id not in seen and not record.get("manual") and not record["missing"]:
                    candidate["games"][game_id] = {**record, "missing": True}
        groups = self._move_groups(candidate["games"])
        move_targets = self._possible_move_targets(groups, seen)
        self._default_new_games(candidate, exclude=move_targets)
        if complete:
            self._merge_moved_games(candidate, seen, groups)
        candidate["library_scanned"] = now
        if len(candidate["games"]) > MAX_GAMES:
            self.error = "Too many games for the local profile file."
            return False
        return self._commit(candidate)

    @staticmethod
    def _move_groups(games: dict[str, dict[str, Any]]) -> dict[
        tuple[str, str, str], list[str]
    ]:
        """Group records that can be reconciled by stable identity only."""
        groups: dict[tuple[str, str, str], list[str]] = {}
        # Steam shortcuts can appear before or after another launcher takes
        # ownership of the same file. Never match by title or a shared runner.
        shortcut_paths = {g["context_path"] for key, g in games.items()
                          if key.startswith("steam-shortcut:") and g["context_path"]
                          and not g["context_custom"]}
        for key, game in games.items():
            source, app = game["source"], game["provider_id"]
            if game["manual"] or not app:
                continue
            if game["context_path"] in shortcut_paths and not game["context_custom"]:
                groups.setdefault(("shortcut", "", game["context_path"]), []).append(key)
                continue
            if game["provider"] == "steam":
                if not app.isdecimal():
                    continue
            elif not (key.startswith("launcher:") and source in {
                "Heroic", "Legendary", "Epic Games", "Minigalaxy", "RPCS3",
            }):
                # Local database IDs, filenames and titles can be reused.
                continue
            groups.setdefault((source, game["storefront"], app), []).append(key)
        return groups

    def _possible_move_targets(
        self, groups: dict[tuple[str, str, str], list[str]], seen: set[str]
    ) -> set[str]:
        """New IDs that may replace an existing record missing from this scan."""
        previous = self._data["games"]
        targets: set[str] = set()
        for keys in groups.values():
            new_keys = [key for key in keys if key not in previous]
            old_keys = [key for key in keys if key in previous]
            if new_keys and any(key not in seen for key in old_keys):
                targets.update(new_keys)
        return targets

    def _merge_moved_games(
        self, candidate: dict[str, Any], seen: set[str],
        groups: dict[tuple[str, str, str], list[str]],
    ) -> None:
        """Reconcile unambiguous store moves and exact Steam shortcut aliases."""
        games = candidate["games"]

        for keys in groups.values():
            live = [key for key in keys if key in seen]
            if len(keys) != 2 or len(live) != 1:
                continue
            new = live[0]
            old = next(key for key in keys if key != new)
            previous, current = games[old], games[new]
            fields = ("title", "icon", "context_path")
            flags = ("title_custom", "icon_custom", "context_custom")
            if any(previous[flag] and current[flag] and previous[attr] != current[attr]
                   for attr, flag in zip(fields, flags)):
                continue
            entries = candidate["enrollments"].values()
            if any(old in e["links"] and new in e["links"]
                   and e["links"][old] != e["links"][new] for e in entries):
                continue
            # A game link must never silently authorize a new executable.
            if previous["context_path"] != current["context_path"] and any(
                old in e["links"] or old in e["use_default"]
                or new in e["links"] or new in e["use_default"] for e in entries
            ):
                continue
            merged = {**current, "added": min(previous["added"], current["added"])}
            for attr, flag in zip(fields, flags):
                if previous[flag]:
                    merged[attr], merged[flag] = previous[attr], True
            for entry in entries:
                links, defaults = entry["links"], entry["use_default"]
                if old in links:
                    links[new] = links.pop(old)
                if new in defaults and (new in links or new not in self._data["games"]):
                    defaults.remove(new)
                if old in defaults:
                    defaults.remove(old)
                    if new not in links and new not in defaults:
                        defaults.append(new)
            games[new] = merged
            del games[old]

    def add_manual_game(
        self,
        title: str,
        *,
        context_path: str = "",
        icon: dict[str, str] | None = None,
        now: float | None = None,
    ) -> str | None:
        if not self.writable:
            return None
        if len(self._data["games"]) >= MAX_GAMES:
            self.error = "Too many games for the local profile file."
            return None
        try:
            title_text = _game_text(title, 200, required=True)
            context_text = _game_text(context_path, 4096, required=False)
            icon_value = _validate_icon(icon)
        except ValueError as exc:
            self.error = str(exc)
            return None
        game_id = "manual:" + uuid.uuid4().hex
        while game_id in self._data["games"]:
            game_id = "manual:" + uuid.uuid4().hex
        record = {
            "title": title_text,
            "source": "Manual",
            "provider": "manual",
            "provider_id": game_id.split(":", 1)[1],
            "context": "",
            "icon": icon_value,
            "title_custom": True,
            "icon_custom": icon_value is not None,
            "manual": True,
            "context_path": context_text,
            "context_custom": bool(context_text),
            "missing": False,
            "added": float(time.time() if now is None else now),
        }
        candidate = self._candidate(edit_games=True)
        candidate["games"][game_id] = _validate_game_record(game_id, record)
        self._default_new_games(candidate)
        if not self._commit(candidate):
            return None
        return game_id

    def edit_game(
        self,
        game_id: str,
        *,
        title: str | None = None,
        icon: object = _UNSET,
        context_path: str | None = None,
    ) -> bool:
        if not self.writable:
            return False
        if game_id not in self._data["games"]:
            self.error = "That game is no longer in the local library."
            return False
        candidate = self._candidate(edit_games=True)
        record = candidate["games"][game_id].copy()
        candidate["games"][game_id] = record
        try:
            if title is not None:
                record["title"] = _game_text(title, 200, required=True)
                record["title_custom"] = True
            if icon is not _UNSET:
                record["icon"] = _validate_icon(icon)
                record["icon_custom"] = True
            if context_path is not None:
                record["context_path"] = _game_text(
                    context_path, 4096, required=False
                )
                record["context_custom"] = True
        except ValueError as exc:
            self.error = str(exc)
            return False
        if record == self._data["games"][game_id]:
            self.error = None
            return True
        return self._commit(candidate)

    def remove_game(self, game_id: str) -> bool:
        if not self.writable:
            return False
        if game_id not in self._data["games"]:
            self.error = "That game is no longer in the local library."
            return False
        candidate = self._candidate(edit_games=True)
        del candidate["games"][game_id]
        for enrollment in candidate["enrollments"].values():
            enrollment["links"].pop(game_id, None)
            if game_id in enrollment["use_default"]:
                enrollment["use_default"].remove(game_id)
        return self._commit(candidate)

    def set_game_links(
        self,
        enrollment_id: str,
        slot: int,
        game_ids: Sequence[str],
    ) -> bool:
        if not self.writable:
            return False
        if enrollment_id not in self._data["enrollments"] or not _valid_slot(slot):
            self.error = "That local mouse or profile is not available."
            return False
        desired = set(game_ids)
        if any(
            not isinstance(game_id, str) or game_id not in self._data["games"]
            for game_id in desired
        ):
            self.error = "A linked game is no longer in the local library."
            return False
        candidate = self._candidate()
        record = candidate["enrollments"][enrollment_id]
        links = record["links"]
        record["use_default"] = [key for key in record["use_default"] if key not in desired]
        for game_id in list(links):
            if links[game_id] == slot and game_id not in desired:
                del links[game_id]
        for game_id in desired:
            links[game_id] = slot
        if links == self._data["enrollments"][enrollment_id]["links"]:
            self.error = None
            return True
        return self._commit(candidate)

    def set_automation(
        self,
        enrollment_id: str,
        *,
        enabled: object = _UNSET,
        source: object = _UNSET,
        target: object = _UNSET,
    ) -> bool:
        if not self.writable:
            return False
        if enrollment_id not in self._data["enrollments"]:
            self.error = "That local mouse is not available."
            return False
        candidate = self._candidate()
        automation = candidate["enrollments"][enrollment_id]["automation"]
        try:
            if enabled is not _UNSET:
                if not isinstance(enabled, bool):
                    raise ValueError("Automation enabled state is invalid.")
                if enabled and candidate["enrollments"][enrollment_id]["detection"].get("automatic"):
                    self.error = "Turn off automatic game detection first."
                    return False
                automation["enabled"] = enabled
            if source is not _UNSET:
                if source not in AUTOMATION_SOURCES:
                    raise ValueError("Automation source is invalid.")
                automation["source"] = source
            if target is not _UNSET:
                if target is not None and not _valid_slot(target):
                    raise ValueError("Automation target is invalid.")
                automation["target"] = target
        except ValueError as exc:
            self.error = str(exc)
            return False
        if automation == self._data["enrollments"][enrollment_id]["automation"]:
            self.error = None
            return True
        return self._commit(candidate)

    # -- game-profile compatibility accessors ------------------------------

    def library_timestamp(self) -> float | None:
        value = self._data.get("library_scanned")
        return None if value is None else float(value)

    def links(self, enrollment_id: str | None) -> dict[str, int]:
        if not enrollment_id:
            return {}
        record = self._data["enrollments"].get(enrollment_id)
        if not record:
            return {}
        links = dict(record["links"])
        if record["use_default"]:
            links.update(dict.fromkeys(record["use_default"], record["game_default"]))
        return links

    def _default_new_games(
        self, candidate: dict[str, Any], *, exclude: set[str] | None = None
    ) -> None:
        """Apply only to new library IDs, never re-enroll an excluded rescan."""
        added = candidate["games"].keys() - self._data["games"].keys()
        if exclude:
            added = added - exclude
        if added:
            for record in candidate["enrollments"].values():
                if record["game_default"] is not None:
                    record["use_default"].extend(sorted(added))

    def game_default(self, enrollment_id: str | None) -> int | None:
        record = self._data["enrollments"].get(enrollment_id)
        return record["game_default"] if record else None

    def followers(self, enrollment_id: str | None) -> set[str]:
        record = self._data["enrollments"].get(enrollment_id)
        return set(record["use_default"]) if record else set()

    def set_game_default(self, enrollment_id: str, slot: int | None, *, include_existing: bool = False) -> bool:
        if (not self.writable or enrollment_id not in self._data["enrollments"]
                or (slot is not None and not _valid_slot(slot))):
            return False
        candidate = self._candidate()
        record = candidate["enrollments"][enrollment_id]
        if slot is None:
            record["use_default"] = []
        elif include_existing and record["game_default"] is None:
            record["use_default"] = sorted(candidate["games"].keys() - record["links"].keys())
        record["game_default"] = slot
        return self._commit(candidate)

    def assign_one(self, enrollment_id: str, key: str, slot: int, *, inherit: bool) -> bool:
        if (not self.writable or enrollment_id not in self._data["enrollments"]
                or key not in self._data["games"] or type(slot) is not int
                or not 0 <= slot <= PROFILE_COUNT or (inherit and (slot or not self.game_default(enrollment_id)))):
            return False
        candidate = self._candidate()
        record = candidate["enrollments"][enrollment_id]
        record["links"].pop(key, None)
        if key in record["use_default"]:
            record["use_default"].remove(key)
        if inherit:
            record["use_default"].append(key)
        elif slot:
            record["links"][key] = slot
        return self._commit(candidate)

    def automation(self, enrollment_id: str | None) -> dict[str, Any]:
        if not enrollment_id:
            return _default_automation()
        record = self._data["enrollments"].get(enrollment_id)
        if record is None:
            return _default_automation()
        return dict(record["automation"])

    def detection(self, enrollment_id: str | None) -> dict[str, Any]:
        if not enrollment_id:
            return _default_detection()
        record = self._data["enrollments"].get(enrollment_id)
        if record is None:
            return _default_detection()
        return dict(record["detection"])

    def has_detection_enabled(self) -> bool:
        """True if any enrolled mouse has local title detection enabled."""
        return any(
            bool(record["detection"].get("enabled"))
            for record in self._data["enrollments"].values()
        )

    def set_launch_mode(self, enrollment_id: str, mode: int, *, consent: bool) -> bool:
        if not self.writable or enrollment_id not in self._data["enrollments"]:
            return False
        if type(mode) is not int or mode not in (0, 1, 2):
            return False
        candidate = self._candidate()
        record = candidate["enrollments"][enrollment_id]
        settings = record["detection"]
        if mode and consent is not True and not (settings.get("files") or settings.get("enabled")):
            return False
        if mode == 2 and (consent is not True or record["automation"]["enabled"]):
            return False
        settings.update(asked=True, enabled=bool(mode), automatic=mode == 2)
        if consent is True:
            settings.update(consent=True, files=True, hints=True)
        return self._commit(candidate)

    def set_detection_enabled(
        self,
        enrollment_id: str,
        enabled: object,
        *,
        consent: object = _UNSET,
    ) -> bool:
        if not self.writable:
            return False
        if enrollment_id not in self._data["enrollments"]:
            self.error = "That local mouse is not available."
            return False
        if not isinstance(enabled, bool):
            self.error = "Game detection state is invalid."
            return False
        detection = self._data["enrollments"][enrollment_id]["detection"]
        if consent is not _UNSET and not isinstance(consent, bool):
            self.error = "Game detection state is invalid."
            return False
        effective_consent = detection["consent"] if consent is _UNSET else consent
        if enabled and not effective_consent:
            self.error = "Confirm the local detection notice before enabling it."
            return False
        if detection["enabled"] == enabled and (
            consent is _UNSET or detection["consent"] == consent
        ):
            self.error = None
            return True
        candidate = self._candidate()
        candidate["enrollments"][enrollment_id]["detection"]["enabled"] = enabled
        if consent is not _UNSET:
            candidate["enrollments"][enrollment_id]["detection"]["consent"] = consent
        return self._commit(candidate)

    def snapshot(self, enrollment_id: str, slot: int) -> dict[str, Any] | None:
        if not enrollment_id:
            return None
        record = self._data["enrollments"].get(enrollment_id)
        if record is None:
            return None
        snapshot = record["snapshots"].get(str(slot))
        return None if snapshot is None else copy.deepcopy(snapshot)

    def capture_snapshot(
        self,
        enrollment_id: str,
        state: MouseState,
        *,
        now: float | None = None,
    ) -> bool:
        if not self.writable or enrollment_id not in self._data["enrollments"]:
            return False
        if state.profile not in (1, 2, 3, 4) or state.telemetry_only:
            return False
        try:
            snapshot = validate_snapshot(
                snapshot_from_state(state, now), slot=int(state.profile)
            )
        except ValueError:
            self.error = "The current profile settings could not be saved for preview."
            return False
        current = self._data["enrollments"][enrollment_id]["snapshots"].get(
            str(state.profile)
        )
        if current is not None:
            current_without_time = {
                key: value for key, value in current.items() if key != "captured_at"
            }
            new_without_time = {
                key: value for key, value in snapshot.items() if key != "captured_at"
            }
            if current_without_time == new_without_time:
                self.error = None
                return True
        candidate = self._candidate()
        candidate["enrollments"][enrollment_id]["snapshots"][str(state.profile)] = snapshot
        return self._commit(candidate)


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
        self._last_observe_key: tuple[object, ...] | None = None
        self._last_snapshot_key: tuple[object, ...] | None = None
        self._view = self._make_view()

    # -- read API ----------------------------------------------------------
    @property
    def connection_generation(self) -> int | None:
        return self._generation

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
                and self._active is None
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
        if notify:
            self._last_observe_key = None
            self._last_snapshot_key = None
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

    def _observe_key(
        self,
        state: MouseState,
        info: DeviceInfo | None,
        generation: int | None,
    ) -> tuple[object, ...]:
        info_key: tuple[object, ...] | None
        if info is None:
            info_key = None
        else:
            info_key = (
                getattr(info, "vendor_id", 0),
                getattr(info, "product_id", 0),
                getattr(info, "product_name", ""),
                bool(getattr(info, "is_receiver", False)),
                getattr(info, "unique_id", ""),
            )
        return (
            generation,
            state.protocol,
            state.vendor_id,
            state.product_id,
            state.cid,
            state.mid,
            state.via_receiver,
            state.rf_id,
            state.receiver_pid,
            state.wired,
            info_key,
            self.store._revision,
            self.store.writable,
            self.store.error,
        )

    def _snapshot_key(self, state: MouseState) -> tuple[object, ...]:
        return (
            self._active,
            self.store._revision,
            self.store.writable,
            state.profile,
            state.firmware,
            state.receiver_pid,
            state.protocol,
            state.dpi,
            state.dpi_y,
            state.active_stage,
            state.stage_count,
            state.polling_rate,
            tuple(state.stages[:8]),
            tuple(state.stage_colors[:8]),
            state.lod_code,
            state.debounce_ms,
            state.sleep_seconds,
            state.sensor_mode,
            state.led_mode,
            state.led_brightness,
            state.led_speed,
            state.lod_mm,
            state.motion_sync,
            state.ripple_control,
            state.straight_line,
            state.angle_enabled,
            state.performance_mode,
            state.angle_degrees,
            tuple(
                (button.name, button.action, button.action_id, button.readable)
                for button in state.buttons[:8]
            ),
        )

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
        observe_key = self._observe_key(state, info, generation)
        if observe_key == self._last_observe_key:
            return False
        if generation != self._generation:
            self._generation = generation
            self._confirmed = None
        identity = identity_from_device(state, info)
        if identity != self._identity:
            self._identity = identity
            self._creation_attempted = None
            self._confirmed = None
        self._resolve()
        changed = self._publish(notify=False)
        self._last_observe_key = self._observe_key(state, info, generation)
        return changed

    def disconnect(self) -> bool:
        self._identity = None
        self._generation = None
        self._confirmed = None
        self._creation_attempted = None
        self._last_observe_key = None
        self._last_snapshot_key = None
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
        self._last_observe_key = None
        self._last_snapshot_key = None
        self._resolve()
        self._publish(notify=True)
        return True

    def create_new(self) -> str | None:
        if self._identity is None or not self.store.writable:
            return None
        if self._active is not None:
            self.store.error = "A saved mouse is already selected for this connection."
            self._publish(notify=True)
            return None
        if self._resolution.automatic is not None:
            return None
        if any(candidate.matched_strong for candidate in self._resolution.candidates):
            self.store.error = "This mouse already has a strongly identified local identity."
            self._publish(notify=True)
            return None
        self._creation_attempted = self._identity
        self._last_observe_key = None
        self._last_snapshot_key = None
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

    # -- game library and profile links ------------------------------------
    def games(self) -> tuple[GameRecord, ...]:
        return self.store.game_records()

    def game(self, game_id: str) -> GameRecord | None:
        return self.store.game(game_id)

    def game_count(self) -> int:
        return self.store.game_count()

    def links(self) -> dict[str, int]:
        return self.store.links(self._active)

    def target_slot(self) -> int | None:
        return self.store.automation(self._active).get("target")

    def set_target_slot(self, slot: int) -> bool:
        if self._active is None or not self.store.writable:
            return False
        saved = self.store.set_automation(self._active, target=slot)
        self._publish(notify=True)
        return saved

    def automation(self) -> dict[str, Any]:
        return self.store.automation(self._active)

    def automation_enabled(self) -> bool:
        return bool(self.store.automation(self._active).get("enabled", False))

    def set_automation_enabled(self, enabled: bool) -> bool:
        if self._active is None or not self.store.writable:
            return False
        saved = self.store.set_automation(self._active, enabled=bool(enabled))
        self._publish(notify=True)
        return saved

    def detection_links(self) -> tuple[tuple[str, str, str, int], ...]:
        """Return linked games that a title detector can look up."""
        links = self.links()
        if not links:
            return ()
        files = self.store.detection(self._active).get("files", False)
        result: list[tuple[str, str, str, int]] = []
        for game_id, slot in links.items():
            game = self.game(game_id)
            if game is not None:
                if game.provider != "steam" and game.context_path and files:
                    result.append(("file", "file:" + game.context_path, game.title, slot))
                else:
                    result.append((game.provider, game.provider_id, game.title, slot))
        result.sort(key=lambda item: (item[2].casefold(), item[0], item[1], item[3]))
        return tuple(result)

    def launch_mode(self) -> int:
        settings = self.store.detection(self._active)
        if not settings["enabled"]:
            return 0
        return 2 if settings.get("automatic") else 1

    def set_launch_mode(self, mode: int, *, consent: bool = False) -> bool:
        if self._active is None:
            return False
        saved = self.store.set_launch_mode(self._active, mode, consent=consent)
        self._publish(notify=True)
        return saved

    def detection_enabled(self) -> bool:
        return bool(self.store.detection(self._active).get("enabled", False))

    def detection_consent(self) -> bool:
        return bool(self.store.detection(self._active).get("consent", False))

    def set_detection_enabled(self, enabled: bool, *, consent: bool | None = None) -> bool:
        if self._active is None or not self.store.writable:
            return False
        kwargs = {}
        if consent is not None:
            kwargs["consent"] = bool(consent)
        saved = self.store.set_detection_enabled(self._active, bool(enabled), **kwargs)
        self._publish(notify=True)
        return saved

    def merge_scan(
        self,
        candidates: Sequence[GameCandidate],
        *,
        scanned_at: float | None = None,
        complete: bool = True,
    ) -> bool:
        saved = self.store.merge_scan(
            candidates, scanned_at=scanned_at, complete=complete
        )
        self._publish(notify=True)
        return saved

    def add_manual_game(
        self,
        title: str,
        *,
        context_path: str = "",
        icon: dict[str, str] | None = None,
    ) -> str | None:
        game_id = self.store.add_manual_game(
            title, context_path=context_path, icon=icon
        )
        self._publish(notify=True)
        return game_id

    def edit_game(
        self,
        game_id: str,
        *,
        title: str | None = None,
        icon: object = _UNSET,
        context_path: str | None = None,
    ) -> bool:
        saved = self.store.edit_game(
            game_id, title=title, icon=icon, context_path=context_path
        )
        self._publish(notify=True)
        return saved

    def remove_game(self, game_id: str) -> bool:
        saved = self.store.remove_game(game_id)
        self._publish(notify=True)
        return saved

    def assign_game(self, game_id: str, slot: int, enrollment: str) -> bool:
        """Change one link in one atomic store update. Zero means unassigned."""
        if not enrollment or enrollment != self._active or type(slot) is not int:
            return False
        return self.assign_game_for(enrollment, game_id, slot)

    def set_game_default(self, enrollment_id: str, slot: int | None, *, include_existing: bool = False) -> bool:
        if not enrollment_id or enrollment_id != self._active:
            return False
        saved = self.store.set_game_default(enrollment_id, slot, include_existing=include_existing)
        self._resolve()
        self._publish(notify=True)
        return saved

    def assign_game_for(self, enrollment_id: str, game_id: str, slot: int, *, inherit: bool = False) -> bool:
        """Save a specific slot, an explicit exclusion or a default assignment."""
        if not enrollment_id or (self._active is not None and enrollment_id != self._active):
            return False
        saved = self.store.assign_one(enrollment_id, game_id, slot, inherit=inherit)
        self._publish(notify=True)
        return saved

    def set_game_links(self, slot: int, game_ids: Sequence[str]) -> bool:
        if self._active is None:
            return False
        saved = self.store.set_game_links(self._active, slot, game_ids)
        self._publish(notify=True)
        return saved

    def snapshot(self, slot: int) -> dict[str, Any] | None:
        if self._active is None:
            return None
        return self.store.snapshot(self._active, slot)

    def capture_snapshot(
        self, state: MouseState, *, now: float | None = None
    ) -> bool:
        if self._active is None:
            return False
        snap_key: tuple[object, ...] | None = None
        if (
            self.store.writable
            and state.profile in (1, 2, 3, 4)
            and not state.telemetry_only
        ):
            snap_key = self._snapshot_key(state)
            if snap_key == self._last_snapshot_key:
                self.store.error = None
                return True
        ok = self.store.capture_snapshot(self._active, state, now=now)
        if ok and snap_key is not None:
            self._last_snapshot_key = self._snapshot_key(state)
        return ok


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
