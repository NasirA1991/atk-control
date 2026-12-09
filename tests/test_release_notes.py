"""Tests for the release-notes renderer."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ReleaseNotesTests(unittest.TestCase):
    def _run(self, changelog: Path, version: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "release_notes.py"),
             version, "--changelog", str(changelog)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_renders_only_the_requested_section(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            changelog = Path(temp) / "CHANGELOG.md"
            changelog.write_text(
                "# Changelog\n\n"
                "## 0.9.8 — 2026-12-10\n\n- Next change\n\n"
                "## 0.9.7 — 2026-12-09\n\n- Current change\n",
                encoding="utf-8",
            )
            result = self._run(changelog, "v0.9.7")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("## ATK Control 0.9.7", result.stdout)
            self.assertIn("- Current change", result.stdout)
            self.assertNotIn("- Next change", result.stdout)
            self.assertIn("**Full changelog:**", result.stdout)

    def test_missing_section_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            changelog = Path(temp) / "CHANGELOG.md"
            changelog.write_text("# Changelog\n\n## 0.9.7 — 2026-12-09\n\n- Current\n",
                                 encoding="utf-8")
            result = self._run(changelog, "0.9.8")
            self.assertEqual(result.returncode, 2)
            self.assertIn("no section for 0.9.8", result.stderr)


if __name__ == "__main__":
    unittest.main()
