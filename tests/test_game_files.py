"""Synthetic process directories only. No actual launchers are invoked."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from atk_control.game_detection import (
    TITLE_UNKNOWN,
    TITLE_WATCHING,
    TitleDetectionController,
    TitleDetectionRule,
    TitleLink,
    TitleObservation,
)
from atk_control.game_files import GameObserver, running_files, shortcut_file


class FileDetectionTests(unittest.TestCase):
    def test_shortcuts_reject_generic_launchers(self):
        for command in ("lutris lutris:rungameid/1", "/usr/bin/flatpak run app",
                        "/bin/sh -c '/games/Foo'", "wine C:/foo.exe", '"bad',
                        "/usr/bin/heroic launch game", "/usr/bin/steam steam://rungameid/1"):
            self.assertEqual(shortcut_file(command), "")
        self.assertEqual(shortcut_file('"/games/My Game" %u'), "/games/My Game")
        self.assertEqual(shortcut_file('wine "/games/My Game.exe"'), "/games/My Game.exe")
        self.assertEqual(shortcut_file('retroarch -L /core.so /roms/Test.gba'), "/roms/Test.gba")

    def test_native_wine_and_rom_require_exact_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            for pid, (exe, args) in enumerate([
                ("/games/native", []),
                ("/games/test.exe", []),
                ("/games/a.gba", []),
                ("/usr/bin/wine64-preloader", [r"Z:\games\test.exe"]),
                ("/usr/bin/retroarch", ["/games/a.gba"]),
                ("/usr/bin/other", ["/games/other"]),
                ("/tmp/native", []),
            ], start=1):
                root = proc / str(pid)
                root.mkdir()
                (root / "exe").symlink_to(exe)
                (root / "cmdline").write_bytes(b"".join(a.encode() + b"\0" for a in args))
            hits, eligible = running_files(frozenset({
                "/games/native", "/games/test.exe", "/games/a.gba", "/games/other",
                "/games/fake/native", "/games/b.gba",
            }), proc)
            self.assertEqual(hits, {"/games/native", "/games/test.exe", "/games/a.gba"})
            self.assertEqual(eligible, {"/games/native"})

    def test_permission_loss_is_not_a_game_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            root = proc / "23"
            root.mkdir()
            (root / "exe").symlink_to("/games/native")
            tracked = set()
            wanted = frozenset({"/games/native"})
            running_files(wanted, proc, tracked=tracked)
            self.assertEqual(tracked, {"23"})
            with patch("atk_control.game_files.os.readlink", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    running_files(wanted, proc, tracked=tracked)
            self.assertEqual(tracked, {"23"})
            (root / "exe").unlink()
            running_files(wanted, proc, tracked=tracked)
            self.assertFalse(tracked)

    def test_combined_baseline_and_loss(self):
        links = (TitleLink("file", "file:/game", "Local", 2), TitleLink("steam", "73", "Steam", 3))
        controller = TitleDetectionController(
            rule_provider=lambda: TitleDetectionRule(True, links, "mouse"),
            observer_factories=(GameObserver,),
        )
        with patch("atk_control.game_files.SteamProcessLogObserver"), patch.object(
            GameObserver, "_sample"
        ):
            controller.set_link(True)
            controller.refresh_rule()
            observer = controller._observer
            observer._steam(TitleObservation(TITLE_WATCHING))
            observer._finish(TitleObservation(TITLE_WATCHING, frozenset({"file:/game"})))
            self.assertFalse(controller.view.match.games)
            observer._finish(TitleObservation(TITLE_WATCHING))
            observer._steam(TitleObservation(TITLE_WATCHING, frozenset({"73"})))
            self.assertEqual(controller.view.eligible, {"73"})
            observer._finish(TitleObservation(TITLE_WATCHING, frozenset({"file:/game"})))
            self.assertTrue(controller.view.match.conflict)
            observer._finish(TitleObservation(TITLE_UNKNOWN))
            self.assertEqual(controller.view.state, TITLE_UNKNOWN)
            controller.close()
            observer._finish(TitleObservation(TITLE_WATCHING))
            self.assertEqual(controller.view.state, TITLE_UNKNOWN)

    def test_steam_only_has_no_file_timer_and_scopes_are_suggestion_only(self):
        callback = Mock()
        with patch("atk_control.game_files.SteamScopeObserver"), patch.object(
            GameObserver, "_sample"
        ) as sample:
            observer = GameObserver(callback, lambda: frozenset({"73"}), fallback=True)
            observer.start()
            observer._steam(TitleObservation(TITLE_WATCHING, frozenset({"73"})))
            self.assertFalse(callback.call_args.args[0].eligible)
            sample.assert_not_called()
            observer.stop()
