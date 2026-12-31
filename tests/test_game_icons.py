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

try:
    from atk_control.game_icon_ui import GameIconLoader  # noqa: E402
except (ImportError, ValueError):
    GameIconLoader = None  # type: ignore[assignment,misc]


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


class _Future:
    def __init__(self) -> None:
        self.callbacks = []
        self.value = None

    def add_done_callback(self, callback) -> None:
        self.callbacks.append(callback)

    def result(self):
        return self.value

    def complete(self, value) -> None:
        self.value = value
        for callback in list(self.callbacks):
            callback(self)


class _Executor:
    def __init__(self) -> None:
        self.futures: list[_Future] = []

    def submit(self, _function, *_args, **_kwargs) -> _Future:
        future = _Future()
        self.futures.append(future)
        return future

    def shutdown(self, **_kwargs) -> None:
        pass


@unittest.skipIf(GameIconLoader is None, "GTK icon loader unavailable")
class GameIconLoaderTests(unittest.TestCase):
    def test_invalidation_discards_a_late_stale_texture(self) -> None:
        loader = GameIconLoader()
        real_executor = loader._executor
        loader._executor = _Executor()
        self.addCleanup(real_executor.shutdown, wait=False)
        self.addCleanup(loader.close)
        icon = {"kind": "file", "value": "/games/icon.png"}
        first: list[object] = []
        second: list[object] = []
        texture = object()
        with patch(
            "atk_control.game_icon_ui.game_icons.load_icon_pixbuf",
            return_value=object(),
        ), patch.object(
            GameIconLoader, "_texture_from_pixbuf", return_value=texture
        ), patch(
            "atk_control.game_icon_ui.GLib.idle_add",
            side_effect=lambda callback, *args: callback(*args),
        ):
            loader.request(icon, first.append)
            old = loader._executor.futures[0]
            loader.invalidate(icon["value"])
            loader.request(icon, second.append)
            new = loader._executor.futures[1]
            old.complete(object())
            self.assertEqual(first, [None])
            self.assertEqual(second, [])
            self.assertNotIn(icon["value"], loader._cache)
            new.complete(object())
        self.assertEqual(second, [texture])
        self.assertIs(loader._cache[icon["value"]], texture)

    def test_full_invalidation_discards_late_future_and_clears_versions(self) -> None:
        loader = GameIconLoader()
        real_executor = loader._executor
        loader._executor = _Executor()
        self.addCleanup(real_executor.shutdown, wait=False)
        self.addCleanup(loader.close)
        icon = {"kind": "file", "value": "/games/rescan.png"}
        first: list[object] = []
        second: list[object] = []
        texture = object()
        with patch(
            "atk_control.game_icon_ui.game_icons.load_icon_pixbuf",
            return_value=object(),
        ), patch.object(
            GameIconLoader, "_texture_from_pixbuf", return_value=texture
        ), patch(
            "atk_control.game_icon_ui.GLib.idle_add",
            side_effect=lambda callback, *args: callback(*args),
        ):
            loader.request(icon, first.append)
            old = loader._executor.futures[0]
            loader._versions[icon["value"]] = 3
            loader.invalidate()
            self.assertEqual(loader._versions, {})
            loader.request(icon, second.append)
            new = loader._executor.futures[1]
            old.complete(object())
            self.assertEqual(first, [None])
            self.assertEqual(second, [])
            self.assertNotIn(icon["value"], loader._cache)
            new.complete(object())
        self.assertEqual(second, [texture])
        self.assertIs(loader._cache[icon["value"]], texture)

    def test_reentrant_invalidate_stops_remaining_callbacks(self) -> None:
        loader = GameIconLoader()
        real_executor = loader._executor
        loader._executor = _Executor()
        self.addCleanup(real_executor.shutdown, wait=False)
        self.addCleanup(loader.close)
        icon = {"kind": "file", "value": "/games/reentrant.png"}
        first: list[object] = []
        second: list[object] = []
        texture = object()

        def first_callback(result: object) -> None:
            first.append(result)
            loader.invalidate(icon["value"])

        with patch(
            "atk_control.game_icon_ui.game_icons.load_icon_pixbuf",
            return_value=object(),
        ), patch.object(
            GameIconLoader, "_texture_from_pixbuf", return_value=texture
        ), patch(
            "atk_control.game_icon_ui.GLib.idle_add",
            side_effect=lambda callback, *args: callback(*args),
        ):
            loader.request(icon, first_callback)
            loader.request(icon, second.append)
            loader._executor.futures[0].complete(object())
        self.assertEqual(first, [texture])
        self.assertEqual(second, [])
        self.assertNotIn(icon["value"], loader._cache)

    def test_invalidate_then_close_discards_late_future(self) -> None:
        loader = GameIconLoader()
        real_executor = loader._executor
        loader._executor = _Executor()
        self.addCleanup(real_executor.shutdown, wait=False)
        icon = {"kind": "file", "value": "/games/closed.png"}
        results: list[object] = []
        with patch(
            "atk_control.game_icon_ui.game_icons.load_icon_pixbuf",
            return_value=object(),
        ), patch.object(
            GameIconLoader, "_texture_from_pixbuf", return_value=object()
        ), patch(
            "atk_control.game_icon_ui.GLib.idle_add",
            side_effect=lambda callback, *args: callback(*args),
        ):
            loader.request(icon, results.append)
            future = loader._executor.futures[0]
            loader.invalidate(icon["value"])
            loader.close()
            self.assertEqual(loader._versions, {})
            future.complete(object())
        self.assertEqual(results, [None])
        self.assertNotIn(icon["value"], loader._cache)


if __name__ == "__main__":
    unittest.main()
