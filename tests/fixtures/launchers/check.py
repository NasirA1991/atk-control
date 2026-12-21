#!/usr/bin/env python3
"""Validate the synthetic launcher fixture contract without running a launcher.

Run from any directory:

    python3 tests/fixtures/launchers/check.py

This does not import the ATK Control application or inspect a real home. It
validates the manifest, referenced files, image headers, the Lutris SQLite
fixture and the shared synthetic-home invariant.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CASES_PATH = ROOT / "cases.json"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
TEXT_SUFFIXES = {
    ".json",
    ".item",
    ".lpl",
    ".desktop",
    ".yml",
    ".yaml",
    ".cfg",
    ".txt",
    ".info",
    ".md",
}
TEXT_NAMES = {"gameinfo"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}


def has_image_signature(path: Path) -> bool:
    data = path.read_bytes()[:8]
    if path.suffix.lower() == ".png":
        return data.startswith(PNG_SIGNATURE)
    if path.suffix.lower() in {".jpg", ".jpeg"}:
        return data.startswith(JPEG_SIGNATURE)
    return False


def main() -> int:
    errors: list[str] = []
    checks = 0

    def require(condition: bool, message: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            errors.append(message)

    try:
        manifest = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"cases.json could not be read: {error}")
        return 1

    require(manifest.get("schema") == 1, "cases.json schema must be 1")
    require(manifest.get("synthetic") is True, "cases.json must be marked synthetic")
    virtual_home = manifest.get("virtual_home")
    fixture_home = manifest.get("fixture_home", "home")
    require(
        isinstance(virtual_home, str) and virtual_home.startswith("/home/"),
        "virtual_home must be an absolute /home path",
    )
    require(
        fixture_home == "home" and (ROOT / "home").is_dir() and not (ROOT / "home").is_symlink(),
        "fixture_home must exist below this directory",
    )
    if errors:
        for item in errors:
            print(f"error: {item}")
        return 1

    assert isinstance(virtual_home, str)
    assert isinstance(fixture_home, str)
    home = ROOT / fixture_home

    def fixture_path(value: object) -> Path | None:
        if not isinstance(value, str) or not value or "\x00" in value:
            return None
        relative = Path(value)
        if relative.is_absolute() or ".." in relative.parts:
            return None
        return home / relative

    def virtual_path(value: object) -> Path | None:
        prefix = virtual_home.rstrip("/") + "/"
        if not isinstance(value, str) or not value.startswith(prefix):
            return None
        return fixture_path(value[len(prefix):])

    # No fixture path may escape the synthetic fixture home. The ATK Control
    # repository itself lives under a real /home path; file *contents* must not.
    path_pattern = re.compile(r"/home/(?!synthetic(?:/|$))[A-Za-z0-9_.-]+")
    for path in sorted(home.rglob("*")):
        if path.is_symlink():
            errors.append(f"symlink in synthetic fixture home: {path.relative_to(ROOT)}")
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name in TEXT_NAMES:
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                errors.append(f"non-UTF-8 text fixture: {path.relative_to(ROOT)}")
                continue
            if path_pattern.search(text):
                errors.append(
                    "non-synthetic /home path in "
                    f"{path.relative_to(ROOT)}: {path_pattern.search(text).group(0)}"
                )
            if path.suffix.lower() in {".json", ".item", ".lpl"}:
                try:
                    json.loads(text)
                except ValueError as error:
                    errors.append(f"invalid JSON fixture {path.relative_to(ROOT)}: {error}")

    if errors:
        for error in errors:
            print(f"error: {error}")
        return 1

    cases = manifest.get("cases")
    require(isinstance(cases, list) and bool(cases), "cases must be a non-empty list")
    if not isinstance(cases, list):
        cases = []

    seen_case_ids: set[str] = set()
    match_count = 0
    false_positive_count = 0

    for case in cases:
        if not isinstance(case, dict):
            errors.append("a case is not an object")
            continue
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id:
            errors.append("a case has no string id")
            continue
        require(case_id not in seen_case_ids, f"duplicate case id: {case_id}")
        seen_case_ids.add(case_id)

        files = case.get("files", [])
        require(files, f"{case_id}: no input files recorded")
        for file in files:
            require(
                (path := fixture_path(file)) is not None and path.is_file(),
                f"{case_id}: missing input fixture file {file}",
            )

        matches = case.get("expected_matches", [])
        false_positives = case.get("expected_false_positives", [])
        require(isinstance(matches, list), f"{case_id}: expected_matches must be a list")
        require(
            isinstance(false_positives, list),
            f"{case_id}: expected_false_positives must be a list",
        )
        match_count += len(matches) if isinstance(matches, list) else 0
        false_positive_count += (
            len(false_positives) if isinstance(false_positives, list) else 0
        )

        identities: set[tuple[object, object, object]] = set()
        for kind, records in (
            ("match", matches if isinstance(matches, list) else []),
            ("false positive", false_positives if isinstance(false_positives, list) else []),
        ):
            for record in records:
                if not isinstance(record, dict):
                    errors.append(f"{case_id}: {kind} record is not an object")
                    continue
                provider = record.get("provider")
                provider_id = record.get("provider_id")
                scope = record.get("scope")
                require(
                    isinstance(provider, str) and provider,
                    f"{case_id}: {kind} without a provider",
                )
                require(
                    isinstance(provider_id, str) and provider_id,
                    f"{case_id}: {kind} without a provider_id",
                )
                require(
                    isinstance(scope, str) and scope,
                    f"{case_id}: {kind} without a scope",
                )
                identity = (provider, provider_id, scope)
                if identity in identities:
                    errors.append(
                        f"{case_id}: duplicate identity {provider}:{provider_id} ({scope})"
                    )
                identities.add(identity)

                if provider == "retroarch" and isinstance(record.get("rom_path"), str):
                    rom_path = record["rom_path"]
                    require(
                        provider_id == hashlib.sha256(rom_path.encode("utf-8")).hexdigest()[:24],
                        f"{case_id}: RetroArch provider_id does not match rom_path",
                    )
                    if isinstance(record.get("context"), str):
                        playlist = record.get("playlist_path")
                        require(
                            isinstance(playlist, str)
                            and record["context"]
                            == hashlib.sha256(playlist.encode("utf-8")).hexdigest()[:16],
                            f"{case_id}: RetroArch context does not match playlist_path",
                        )

                evidence = record.get("evidence", [])
                require(
                    isinstance(evidence, list) and evidence,
                    f"{case_id}: {kind} has no evidence paths",
                )
                for item in evidence if isinstance(evidence, list) else []:
                    require(
                        (path := fixture_path(item)) is not None and path.exists(),
                        f"{case_id}: missing evidence {item}",
                    )

                if kind == "match":
                    if record.get("title") is None:
                        require(
                            bool(record.get("title_source")),
                            f"{case_id}: match has no title or title_source",
                        )
                    else:
                        require(
                            isinstance(record.get("title"), str)
                            and bool(record["title"]),
                            f"{case_id}: match title must be a non-empty string or null",
                        )
                    for field in ("install_path", "wine_prefix"):
                        value = record.get(field)
                        if value is None:
                            continue
                        path = virtual_path(value)
                        if path is None:
                            errors.append(
                                f"{case_id}: {field} is outside {virtual_home}: {value}"
                            )
                        elif not path.exists():
                            errors.append(
                                f"{case_id}: missing {field} fixture path {value}"
                            )
                    executable = record.get("executable")
                    if isinstance(executable, str) and executable.startswith(
                        virtual_home.rstrip("/") + "/"
                    ):
                        path = virtual_path(executable)
                        if path is None or not path.is_file():
                            errors.append(
                                f"{case_id}: missing executable fixture path {executable}"
                            )
                    rom_path = record.get("rom_path")
                    if isinstance(rom_path, str):
                        path = virtual_path(rom_path)
                        if path is None or not path.is_file():
                            errors.append(
                                f"{case_id}: missing ROM fixture path {rom_path}"
                            )
                    desktop_file = record.get("desktop_file")
                    if isinstance(desktop_file, str):
                        require(
                            (path := fixture_path(desktop_file)) is not None and path.is_file(),
                            f"{case_id}: missing desktop_file {desktop_file}",
                        )
                    icon = record.get("icon")
                    if icon is not None:
                        if not isinstance(icon, dict):
                            errors.append(f"{case_id}: icon must be an object or null")
                        elif icon.get("kind") == "file":
                            value = icon.get("value")
                            path = virtual_path(value)
                            if path is None or not path.is_file():
                                errors.append(
                                    f"{case_id}: missing icon fixture path {value}"
                                )
                            elif not has_image_signature(path):
                                errors.append(
                                    f"{case_id}: icon is not a valid PNG/JPEG: {value}"
                                )
                        elif icon.get("kind") == "theme":
                            require(
                                isinstance(icon.get("value"), str)
                                and bool(icon.get("value")),
                                f"{case_id}: theme icon needs a value",
                            )
                            resolved = icon.get("resolved_file")
                            if resolved is not None:
                                path = virtual_path(resolved)
                                if path is None or not path.is_file():
                                    errors.append(
                                        f"{case_id}: missing resolved theme icon {resolved}"
                                    )
                                elif not has_image_signature(path):
                                    errors.append(
                                        f"{case_id}: resolved icon is not valid: {resolved}"
                                    )
                        else:
                            errors.append(f"{case_id}: unsupported icon kind")
                else:
                    for field in ("kind", "reason"):
                        require(
                            isinstance(record.get(field), str) and bool(record[field]),
                            f"{case_id}: false positive missing {field}",
                        )

        if case_id == "lutris-installed-rows":
            try:
                database = home / ".local/share/lutris/pga.db"
                with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
                    rows = {
                        row[0]: row[1:]
                        for row in connection.execute(
                            "SELECT id, name, installed, configpath FROM games"
                        )
                    }
            except sqlite3.Error as error:
                errors.append(f"{case_id}: cannot read pga.db: {error}")
            else:
                require(set(rows) == {42, 43, 44, 45}, f"{case_id}: unexpected Lutris rows")
                for row_id, (name, installed, configpath) in rows.items():
                    require(
                        isinstance(name, str) and bool(name),
                        f"{case_id}: row {row_id} has no name",
                    )
                require(rows.get(42, (None, None, None))[1] == 1, "row 42 must be installed")
                require(
                    rows.get(42, (None, None, None))[2]
                    == "synthetic-lutris-game-1766300000",
                    "row 42 configpath must match the fixture YAML",
                )
                require(rows.get(43, (None, None, None))[1] == 0, "row 43 must be uninstalled")
                require(
                    rows.get(44, (None, None, None))[1] == 1
                    and not rows.get(44, (None, None, None))[2],
                    "row 44 must have installed=1 and an empty configpath",
                )
                require(
                    rows.get(45, (None, None, None))[1] == 1
                    and rows.get(45, (None, None, None))[2],
                    "row 45 must have installed=1 and a configpath",
                )

    runtime_hints = manifest.get("runtime_hints", [])
    require(isinstance(runtime_hints, list), "runtime_hints must be a list")
    for hint in runtime_hints if isinstance(runtime_hints, list) else []:
        if not isinstance(hint, dict):
            errors.append("runtime hint is not an object")
            continue
        require(
            (path := fixture_path(hint.get("fixture"))) is not None and path.is_file(),
            f"{hint.get('id', 'runtime hint')}: missing fixture file",
        )
        require(
            isinstance(hint.get("trust"), str) and bool(hint["trust"]),
            f"{hint.get('id', 'runtime hint')}: missing trust note",
        )
        require(
            isinstance(hint.get("use"), str) and bool(hint["use"]),
            f"{hint.get('id', 'runtime hint')}: missing use note",
        )

    if errors:
        for error in errors:
            print(f"error: {error}")
        print(f"{len(errors)} error(s) after {checks} checks")
        return 1

    print(
        f"OK: {len(cases)} cases, {match_count} expected matches, "
        f"{false_positive_count} expected false positives, "
        f"{len(runtime_hints)} runtime hints; {checks} checks"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
