"""Tests for the release-notes renderer."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from shutil import copy2

ROOT = Path(__file__).resolve().parents[1]


class ReleaseNotesTests(unittest.TestCase):
    def _run(self, changelog: Path, version: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "release_notes.py"),
             version, "--changelog", str(changelog), "--repo", "example/project"],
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

    def test_changelog_uses_local_files_and_release_pins_them_to_the_tag(self) -> None:
        changelog = ROOT / "CHANGELOG.md"
        body = changelog.read_text(encoding="utf-8").split("## 0.10.0 —", 1)[1].split("\n## ", 1)[0]
        self.assertIn("](docs/screenshots/tray-styles.png)", body)
        self.assertNotIn("/v0.10.0/", body)
        result = self._run(changelog, "0.10.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "https://raw.githubusercontent.com/example/project/v0.10.0/docs/screenshots/tray-styles.png",
            result.stdout,
        )
        base = "https://github.com/example/project/blob/v0.10.0/"
        self.assertIn(base + "docs/INSTALLATION.md#update-or-remove", result.stdout)
        self.assertIn(base + "README.md", result.stdout)
        self.assertIn("https://github.com/NasirA1991/atk-control/issues/29", result.stdout)

    def test_release_candidate_is_not_the_final_release(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            changelog = Path(temp) / "CHANGELOG.md"
            changelog.write_text("## 0.10.0-rc1 — draft\n- Preview only\n", encoding="utf-8")
            self.assertEqual(self._run(changelog, "0.10.0").returncode, 2)

    def test_missing_section_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            changelog = Path(temp) / "CHANGELOG.md"
            changelog.write_text("# Changelog\n\n## 0.9.7 — 2026-12-09\n\n- Current\n",
                                 encoding="utf-8")
            result = self._run(changelog, "0.9.8")
            self.assertEqual(result.returncode, 2)
            self.assertIn("no section for 0.9.8", result.stderr)


class ReleaseBumpTests(unittest.TestCase):
    TARGET = "99.0.0"
    FILES = (
        "scripts/bump-version.sh",
        "atk_control/config.py",
        "pyproject.toml",
        "PKGBUILD",
        "packaging/aur/atk-control-git/PKGBUILD.in",
        "data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml",
    )

    def _current(self, root: Path) -> str:
        text = (root / "atk_control/config.py").read_text(encoding="utf-8")
        return text.split('VERSION = "', 1)[1].split('"', 1)[0]

    def _metainfo(self, root: Path) -> str:
        return (root / "data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml").read_text(
            encoding="utf-8"
        )

    def _tree(self, temp: str, add_entry: bool = False) -> Path:
        root = Path(temp) / "tree"
        for relative in self.FILES:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(ROOT / relative, target)
        if add_entry:
            current = self._current(root)
            metainfo = root / "data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml"
            text = metainfo.read_text(encoding="utf-8")
            replacement = (
                f'    <release version="{self.TARGET}" date="2026-12-20">\n'
                "      <description><p>Test release.</p></description>\n"
                "    </release>\n"
                f'    <release version="{current}"'
            )
            self.assertIn(f'    <release version="{current}"', text)
            metainfo.write_text(
                text.replace(f'    <release version="{current}"', replacement, 1),
                encoding="utf-8",
            )
        return root

    def _bump(self, root: Path, version: str):
        return subprocess.run(
            ["/bin/bash", str(root / "scripts/bump-version.sh"), version],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_bump_refuses_to_overwrite_the_previous_appstream_entry(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self._tree(temp)
            current = self._current(root)
            result = self._bump(root, self.TARGET)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("add the new AppStream release entry", result.stderr)
            self.assertIn(f'VERSION = "{current}"', (root / "atk_control/config.py").read_text())
            self.assertIn(f'<release version="{current}"', self._metainfo(root))

    def test_bump_updates_every_version_source_and_preserves_history(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self._tree(temp, add_entry=True)
            current = self._current(root)
            result = self._bump(root, self.TARGET)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f'VERSION = "{self.TARGET}"', (root / "atk_control/config.py").read_text())
            self.assertIn(f'version = "{self.TARGET}"', (root / "pyproject.toml").read_text())
            self.assertIn(f'pkgver={self.TARGET}', (root / "PKGBUILD").read_text())
            self.assertIn(
                f'pkgver={self.TARGET}',
                (root / "packaging/aur/atk-control-git/PKGBUILD.in").read_text(),
            )
            metainfo = self._metainfo(root)
            self.assertEqual(metainfo.count(f'<release version="{self.TARGET}"'), 1)
            self.assertIn(f'<release version="{current}"', metainfo)

    def test_bump_rejects_relabelled_or_duplicate_history(self) -> None:
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate), tempfile.TemporaryDirectory() as temp:
                root = self._tree(temp, add_entry=duplicate)
                current = self._current(root)
                xml = root / self.FILES[-1]
                xml.write_text(self._metainfo(root).replace(
                    f'version="{current}"', f'version="{self.TARGET}"', 1
                ), encoding="utf-8")
                before = [(root / name).read_bytes() for name in self.FILES]
                self.assertNotEqual(self._bump(root, self.TARGET).returncode, 0)
                self.assertEqual(before, [(root / name).read_bytes() for name in self.FILES])

    def test_bump_rejects_an_invalid_version(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self._tree(temp)
            result = self._bump(root, "next")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("expected MAJOR.MINOR.PATCH", result.stderr)


if __name__ == "__main__":
    unittest.main()
