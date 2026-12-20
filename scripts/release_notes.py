#!/usr/bin/env python3
"""Render GitHub release notes from the matching CHANGELOG.md section."""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "NasirA1991/atk-control"
HEADING_RE = re.compile(r"^##\s+(.*)$", re.MULTILINE)
VERSION_RE = re.compile(r"^v?(\d+\.\d+\.\d+)(?=\s|$)")


def extract_section(text: str, version: str) -> str:
    headings = list(HEADING_RE.finditer(text))
    for index, heading in enumerate(headings):
        match = VERSION_RE.match(heading.group(1).strip())
        if match is None or match.group(1) != version:
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[heading.end():end].strip()
        if not body:
            raise ValueError(f"CHANGELOG section {version} is empty")
        return body
    raise ValueError(f"CHANGELOG has no section for {version}")


def render(body: str, version: str, repo: str) -> str:
    # GitHub Releases has no repository-relative base for changelog links.
    def expand_link(match: re.Match[str]) -> str:
        label, path = match.groups()
        base = (
            f"https://raw.githubusercontent.com/{repo}"
            if label.startswith("!")
            else f"https://github.com/{repo}/blob"
        )
        return f"{label}({base}/v{version}/{path})"

    body = re.sub(r"(!?\[[^\]\n]*\])\(((?:docs/|README\.md)[^\s)]*)\)", expand_link, body)
    return (
        f"## ATK Control {version}\n\n"
        f"{body}\n\n"
        "---\n\n"
        f"**Full changelog:** https://github.com/{repo}/blob/main/CHANGELOG.md\n"
        f"**Install and supported hardware:** https://github.com/{repo}#install\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="release version, with or without a leading v")
    parser.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md")
    parser.add_argument("--output", type=Path, help="write the notes here instead of stdout")
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="GitHub repository used for release links and images",
    )
    args = parser.parse_args(argv)
    version = args.version.removeprefix("v")
    try:
        body = extract_section(args.changelog.read_text(encoding="utf-8"), version)
    except (OSError, ValueError) as exc:
        print(f"release_notes.py: {exc}", file=sys.stderr)
        return 2
    notes = render(body, version, args.repo)
    if args.output is None:
        print(notes)
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(notes, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
