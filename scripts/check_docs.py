#!/usr/bin/env python3
"""Validate documentation links, anchors and download version placeholders."""

from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
DOCS = [ROOT / "README.md", CHANGELOG, *sorted((ROOT / "docs").rglob("*.md"))]
VERSION_RE = re.compile(r"atk-control-(\d+\.\d+\.\d+)-x86_64")
PLACEHOLDER_RE = re.compile(r"atk-control-X\.Y\.Z")
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IMG_SRC_RE = re.compile(r"<img\b[^>]*\bsrc=[\"']([^\"']+)[\"']", re.IGNORECASE)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$", re.MULTILINE)


def slug(text: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = unicodedata.normalize("NFKC", text).strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s+", "-", text)


def anchors(path: Path) -> set[str]:
    return {slug(match.group(2)) for match in HEADING_RE.finditer(path.read_text(encoding="utf-8"))}


def source_version() -> str:
    match = re.search(
        r'^VERSION = "([^"]+)"',
        (ROOT / "atk_control/config.py").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if match is None:
        raise SystemExit("could not read VERSION from atk_control/config.py")
    return match.group(1)


def main() -> int:
    version = source_version()
    problems: list[str] = []
    checked_links = 0
    checked_versions = 0
    checked_placeholders = 0

    for doc in DOCS:
        if not doc.exists():
            problems.append(f"{doc.relative_to(ROOT)}: file is missing")
            continue
        text = doc.read_text(encoding="utf-8")
        doc_anchors = anchors(doc)
        for match in LINK_RE.finditer(text):
            target = match.group(1)
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            checked_links += 1
            if target.startswith("#"):
                if target[1:] not in doc_anchors:
                    problems.append(f"{doc.relative_to(ROOT)}: missing anchor {target}")
                continue
            relative, _, fragment = target.partition("#")
            target_path = (doc.parent / relative).resolve()
            if not target_path.exists():
                problems.append(f"{doc.relative_to(ROOT)}: missing path {relative}")
                continue
            if fragment:
                if target_path.suffix != ".md":
                    problems.append(f"{doc.relative_to(ROOT)}: anchor on non-Markdown {target}")
                elif fragment not in anchors(target_path):
                    problems.append(f"{doc.relative_to(ROOT)}: missing anchor {target}")

        for match in IMG_SRC_RE.finditer(text):
            target = match.group(1)
            if target.startswith(("data:", "http://", "https://")):
                continue
            checked_links += 1
            target_path = (doc.parent / target).resolve()
            if not target_path.exists():
                problems.append(
                    f"{doc.relative_to(ROOT)}: missing image {target}"
                )

        if doc == CHANGELOG:  # Historical downloads retain their own versions.
            continue
        for match in VERSION_RE.finditer(text):
            checked_versions += 1
            if match.group(1) != version:
                problems.append(
                    f"{doc.relative_to(ROOT)}: pinned {match.group(0)} "
                    f"does not match VERSION {version}"
                )

        checked_placeholders += len(PLACEHOLDER_RE.findall(text))

    if checked_placeholders == 0:
        problems.append("no atk-control-X.Y.Z download placeholder found")

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"documentation check failed with {len(problems)} problem(s)", file=sys.stderr)
        return 1

    print(
        f"documentation checks passed: {len(DOCS)} files, "
        f"{checked_links} local links and images, {checked_versions} pinned versions, "
        f"{checked_placeholders} version placeholders"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
