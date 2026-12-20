from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402

from atk_control.game_icons import (  # noqa: E402
    avatar_color_index,
    icon_initials,
    import_game_icon,
    load_icon_pixbuf,
)


def write_png(path: Path, width: int = 4, height: int = 4) -> None:
    pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, width, height)
    pixbuf.fill(0xFF3355FF)
    pixbuf.savev(str(path), "png", [], [])


class GameIconTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.config = self.folder / "config"
        self.env = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.config)})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.temp.cleanup()

    def test_load_png_scales_to_requested_size(self) -> None:
        path = self.folder / "source.png"
        write_png(path, 5, 3)
        pixbuf = load_icon_pixbuf(path, size=32)
        assert pixbuf is not None
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()), (32, 32))

    def test_invalid_oversized_and_symlinked_images_are_rejected(self) -> None:
        bad = self.folder / "bad.png"
        bad.write_bytes(b"not an image")
        self.assertIsNone(load_icon_pixbuf(bad))
        huge = self.folder / "huge.png"
        huge.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * (512 * 1024))
        self.assertIsNone(load_icon_pixbuf(huge))
        source = self.folder / "source.png"
        write_png(source)
        link = self.folder / "link.png"
        link.symlink_to(source)
        self.assertIsNone(load_icon_pixbuf(link))

    def test_import_creates_private_local_png(self) -> None:
        source = self.folder / "source.png"
        write_png(source, 6, 6)
        imported = import_game_icon(source)
        assert imported is not None
        target = Path(imported)
        self.assertTrue(target.exists())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(target.parent, self.config / "atk-control" / "game-icons")
        pixbuf = GdkPixbuf.Pixbuf.new_from_file(imported)
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()), (64, 64))
        self.assertTrue(source.exists())

    def test_import_rejects_non_images(self) -> None:
        source = self.folder / "bad.png"
        source.write_bytes(b"not an image")
        self.assertIsNone(import_game_icon(source))
        self.assertFalse((self.config / "atk-control" / "game-icons").exists())

    def test_initials_and_colors_are_stable(self) -> None:
        self.assertEqual(icon_initials("Counter-Strike 2"), "CS")
        self.assertEqual(icon_initials("Dota 2"), "D2")
        self.assertEqual(icon_initials("Hades"), "HA")
        self.assertEqual(icon_initials("Amber Summit"), "AS")
        self.assertEqual(icon_initials("??"), "?")
        self.assertEqual(avatar_color_index("game-one"), avatar_color_index("game-one"))
        self.assertIn(avatar_color_index("game-one"), range(6))


if __name__ == "__main__":
    unittest.main()
