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
    detectable_title,
)
from atk_control.game_files import (
    GameObserver,
    detectable_file,
    game_path_exists,
    running_files,
    shortcut_file,
    unsupported_launch_form,
)


class FileDetectionTests(unittest.TestCase):
    def test_appimage_and_shebang_scripts_are_not_detectable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            appimage = root / "Game.AppImage"
            appimage.write_bytes(b"\x7fELF")
            script = root / "run-game"
            script.write_text("#!/bin/sh\nexec /games/Game\n", encoding="utf-8")
            self.assertTrue(unsupported_launch_form(str(appimage)))
            self.assertTrue(unsupported_launch_form(str(script)))
            self.assertFalse(detectable_file(str(appimage)))
            self.assertFalse(detectable_file(str(script)))
            self.assertFalse(detectable_title("file", "file:" + str(appimage)))
            self.assertFalse(detectable_title("file", "file:" + str(script)))

    def test_renamed_appimage_is_recognised_by_its_magic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            appimage = root / "Game.run"
            appimage.write_bytes(
                b"\x7fELF\x02\x01\x01\x00AI\x02" + b"\x00" * 16
            )
            self.assertTrue(unsupported_launch_form(str(appimage)))
            self.assertFalse(detectable_file(str(appimage)))

    def test_launch_form_classification_refreshes_when_the_file_changes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run-game"
            path.write_text("#!/bin/sh\nexec /games/Game\n", encoding="utf-8")
            self.assertTrue(unsupported_launch_form(str(path)))
            path.write_bytes(b"\x7fELF\x02\x01\x01" + b"\x00" * 16)
            self.assertFalse(unsupported_launch_form(str(path)))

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
                ("/games/NativeGame.bin", []),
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
                "/games/NativeGame.bin", "/games/fake/native", "/games/b.gba",
            }), proc)
            self.assertEqual(
                hits,
                {
                    "/games/native",
                    "/games/test.exe",
                    "/games/a.gba",
                    "/games/NativeGame.bin",
                },
            )
            self.assertEqual(
                eligible,
                {"/games/native", "/games/a.gba", "/games/NativeGame.bin"},
            )

    def test_archive_members_validate_their_container(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bundle.zip").write_bytes(b"PK")
            (root / "real.gba").write_bytes(b"ROM")
            self.assertTrue(game_path_exists(str(root / "real.gba")))
            self.assertTrue(game_path_exists(str(root / "bundle.zip#game.gba")))
            self.assertFalse(game_path_exists(str(root / "lost.zip#game.gba")))
            self.assertFalse(game_path_exists(str(root / "missing.gba")))
            self.assertTrue(detectable_file(str(root / "bundle.zip#game.gba")))
            self.assertFalse(detectable_file(str(root / "lost.zip#game.gba")))

    def test_common_emulator_formats_and_process_names(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            for pid, (exe, args) in enumerate([
                ("/usr/bin/PPSSPPSDL", ["/games/disc.cso"]),
                ("/usr/bin/dolphin-emu", ["/games/disc.wbfs"]),
            ], start=1):
                root = proc / str(pid)
                root.mkdir()
                (root / "exe").symlink_to(exe)
                (root / "cmdline").write_bytes(
                    b"".join(arg.encode() + b"\0" for arg in args)
                )
            hits, eligible = running_files(
                frozenset({"/games/disc.cso", "/games/disc.wbfs"}), proc
            )
        self.assertEqual(hits, {"/games/disc.cso", "/games/disc.wbfs"})
        self.assertFalse(eligible)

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

    def test_symlinked_path_matches_the_resolved_proc_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "bin" / "game"
            binary.parent.mkdir()
            binary.touch()
            selected = root / "game-link"
            selected.symlink_to(binary)
            proc = root / "proc"
            process = proc / "42"
            process.mkdir(parents=True)
            (process / "exe").symlink_to(binary)
            (process / "cmdline").write_bytes(b"")
            hits, eligible = running_files(frozenset({str(selected)}), proc)
        self.assertEqual(hits, {str(selected)})
        self.assertEqual(eligible, {str(selected)})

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
