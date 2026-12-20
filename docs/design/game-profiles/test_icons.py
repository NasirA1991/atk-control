"""Fixture tests for the offline picker."""

import tempfile
import unittest
from pathlib import Path

from icons import candidates, desktop_icon, steam_candidate, steam_pixbuf


class IconTests(unittest.TestCase):
    def test_steam_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            game = cache / "7"
            game.mkdir()
            (game / "header.jpg").touch()
            self.assertIsNone(steam_candidate(cache, "7"))
            thumb = game / ("a" * 40 + ".jpg")
            thumb.write_bytes(b"bad jpeg")
            self.assertEqual(steam_candidate(cache, "7"), thumb)
            self.assertIsNone(steam_pixbuf(thumb))
            (game / ("b" * 40 + ".jpg")).touch()
            self.assertIsNone(steam_candidate(cache, "7"))
            self.assertIsNone(steam_candidate(cache, "../7"))

    def test_file_types(self):
        from gi.repository import GdkPixbuf

        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "icon.jpg"
            for width in (32, 64):
                icon = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, width, 32)
                icon.fill(0xFF9900FF)
                icon.savev(str(image), "jpeg", [], [])
                self.assertEqual(steam_pixbuf(image) is not None, width == 32)
            link = image.with_suffix(".link")
            link.symlink_to(image)
            self.assertIsNone(steam_pixbuf(link))
            image.write_bytes(b"x" * 65537)
            self.assertIsNone(steam_pixbuf(image))

    def test_known_keys(self):
        root = Path("/example")
        self.assertEqual(len(candidates("heroic", root, "Ab-12")), 2)
        self.assertEqual(candidates("lutris", root, "title")[0].name, "lutris_title.png")
        for key in (".", "../../foo", "/other", "https://example.org/game"):
            self.assertFalse(candidates("heroic", root, key))

    def test_launchers(self):
        root = Path("/icons")
        for provider, key in (
            ("faugus", "test-id"),
            ("minigalaxy", "100"),
            ("dolphin", "AB1234"),
            ("retroarch", "Test (USA)"),
            ("pcsx2", "TEST-001_ABCDEF01"),
        ):
            self.assertIn(root / (key + ".png"), candidates(provider, root, key))
        self.assertFalse(candidates("minigalaxy", root, "title"))
        self.assertFalse(candidates("untrusted", root, "1"))

    def test_shortcut_metadata_is_inert(self):
        entry = b"[Desktop Entry]\nType=Application\nExec=do-not-run\nIcon="
        self.assertEqual(desktop_icon(entry + b"lutris_game"), ("theme", "lutris_game"))
        self.assertEqual(desktop_icon(entry + b"/tmp/test.png")[0], "requires-approved-root")
        for value in (b"../bad", b"https://example.org", b"\xff", b"x" * 65537):
            self.assertIsNone(desktop_icon(entry + value))


if __name__ == "__main__":
    unittest.main()
