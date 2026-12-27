"""Synthetic process directories only. No actual launchers are invoked."""

import os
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

ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 24


def _process(proc: Path, pid: int, exe: str, args=()) -> Path:
    """Create one synthetic /proc/<pid> entry."""
    root = proc / str(pid)
    root.mkdir(parents=True, exist_ok=True)
    link = root / "exe"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(exe)
    (root / "cmdline").write_bytes(
        b"".join(os.fsencode(arg) + b"\0" for arg in args)
    )
    return root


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
        self.assertEqual(shortcut_file("/opt/flycast /roms/GameA.cdi"), "")
        self.assertEqual(shortcut_file("/opt/custom-runner /games/Game"), "")
        self.assertEqual(shortcut_file("/games/native --fullscreen"), "")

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

    def test_non_ascii_and_symlinked_parent_paths_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            real = root / "游戏" / "目录"
            real.mkdir(parents=True)
            binary = real / "启动-é.bin"
            binary.write_bytes(ELF)
            linkdir = root / "链接"
            linkdir.symlink_to(real)
            selected = str(linkdir / "启动-é.bin")
            proc = root / "proc"
            proc.mkdir()
            _process(proc, 11, str(binary))
            hits, eligible = running_files(frozenset({selected}), proc)
            self.assertEqual(hits, {selected})
            self.assertEqual(eligible, {selected})

    def test_archive_member_is_matched_through_emulator_argument_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            container = root / "bundle.zip"
            container.write_bytes(b"PK")
            plain = root / "plain.gba"
            plain.write_bytes(ELF)
            member = str(container) + "#game.gba"
            lost = str(root / "missing.zip") + "#game.gba"
            proc = root / "proc"
            proc.mkdir()
            _process(proc, 1, "/usr/bin/retroarch", [member])
            _process(proc, 2, "/usr/bin/retroarch", [str(plain)])
            _process(proc, 3, "/usr/bin/retroarch", [lost])
            hits, eligible = running_files(frozenset({member, str(plain), lost}), proc)
        self.assertEqual(hits, {member, str(plain)})
        self.assertEqual(eligible, frozenset())
        self.assertFalse(detectable_file(lost))

    def test_ambiguous_interpreter_and_wrapper_launches_are_not_matched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game = root / "Game.bin"
            game.write_bytes(ELF)
            (root / "sh").write_bytes(ELF)
            (root / "foo.desktop").write_bytes(ELF)
            (root / "python3-wrapper").write_bytes(ELF)
            proc = root / "proc"
            proc.mkdir()
            for pid, (exe, args) in enumerate([
                ("/usr/bin/python3", [str(game)]),
                ("/bin/sh", ["-c", str(game)]),
                ("/usr/bin/env", [str(game)]),
                ("/usr/bin/flatpak", ["run", str(game)]),
                ("/usr/bin/lutris", [str(game)]),
                ("/usr/bin/steam", [str(game)]),
            ], start=1):
                _process(proc, pid, exe, args)
            hits, eligible = running_files(frozenset({str(game)}), proc)
        self.assertEqual(hits, frozenset())
        self.assertEqual(eligible, frozenset())
        self.assertTrue(detectable_file(str(game)))
        for wrapper in ("sh", "foo.desktop", "python3-wrapper"):
            with self.subTest(wrapper=wrapper):
                self.assertFalse(detectable_file(str(root / wrapper)))

    def test_argument_matching_preserves_relative_symlink_and_odd_forms(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            work = root / "work"
            games = work / "games"
            games.mkdir(parents=True)
            flag_target = games / "flag-target.gba"
            flag_target.write_bytes(ELF)
            relative = games / "relative.gba"
            relative.write_bytes(ELF)
            nonascii = games / "игра.gba"
            nonascii.write_bytes(ELF)
            selected_dir = work / "dir.gba"
            selected_dir.mkdir()
            (work / "-v").symlink_to(flag_target)
            (work / "link-to-flag").symlink_to(flag_target)
            alias = work / "-v"
            arguments = [
                (1, ["-v"]), (2, ["games/relative.gba"]),
                (3, ["../work/games/relative.gba"]),
                (4, ["missing/none.gba"]), (5, [str(flag_target)]),
                (6, [""]), (7, ["."]), (8, [".."]),
                (9, [str(selected_dir) + "/"]), (10, ["link-to-flag"]),
                (11, ["games/игра.gba"]),
            ]
            proc = root / "proc"
            proc.mkdir()
            for pid, args in arguments:
                _process(proc, pid, "/usr/bin/retroarch", args)
            wanted = frozenset({
                str(alias), str(relative), str(selected_dir), str(work),
                str(root), str(nonascii),
            })
            previous = os.getcwd()
            os.chdir(work)
            try:
                hits, eligible = running_files(wanted, proc)
            finally:
                os.chdir(previous)
        self.assertEqual(hits, wanted)
        self.assertEqual(eligible, frozenset())

    @unittest.skipIf(os.geteuid() == 0, "root can read mode-000 cmdline files")
    def test_denied_cmdline_read_is_not_a_game_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rom = root / "game.gba"
            rom.write_bytes(ELF)
            proc = root / "proc"
            proc.mkdir()
            _process(proc, 31, "/usr/bin/retroarch", [str(rom)])
            tracked: set[str] = set()
            hits, eligible = running_files(frozenset({str(rom)}), proc, tracked=tracked)
            self.assertEqual(hits, {str(rom)})
            self.assertEqual(tracked, {"31"})
            cmdline = proc / "31" / "cmdline"
            cmdline.chmod(0)
            try:
                with self.assertRaises(PermissionError):
                    running_files(frozenset({str(rom)}), proc, tracked=tracked)
                self.assertEqual(tracked, {"31"})
            finally:
                cmdline.chmod(0o600)
            _process(proc, 32, "/usr/bin/retroarch", [str(rom)])
            (proc / "32" / "cmdline").chmod(0)
            try:
                hits, _ = running_files(frozenset({str(rom)}), proc, tracked=set())
            finally:
                (proc / "32" / "cmdline").chmod(0o600)
        self.assertEqual(hits, {str(rom)})

    def test_pid_reuse_tracked_exit_and_deleted_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first.bin"
            second = root / "second.bin"
            first.write_bytes(ELF)
            second.write_bytes(ELF)
            proc = root / "proc"
            proc.mkdir()
            tracked: set[str] = set()
            _process(proc, 7, str(first))
            hits, eligible = running_files(
                frozenset({str(first)}), proc, tracked=tracked
            )
            self.assertEqual(hits, {str(first)})
            self.assertEqual(tracked, {"7"})
            _process(proc, 7, str(second))
            hits, eligible = running_files(
                frozenset({str(first), str(second)}), proc, tracked=tracked
            )
            self.assertEqual(hits, {str(second)})
            self.assertEqual(eligible, {str(second)})
            self.assertEqual(tracked, {"7"})
            _process(proc, 7, str(second) + " (deleted)")
            with self.assertRaises(OSError):
                running_files(frozenset({str(first), str(second)}), proc, tracked=tracked)
            self.assertEqual(tracked, {"7"})
            (proc / "7" / "exe").unlink()
            hits, eligible = running_files(
                frozenset({str(first), str(second)}), proc, tracked=tracked
            )
            self.assertEqual(hits, frozenset())
            self.assertEqual(eligible, frozenset())
            self.assertEqual(tracked, set())

    def test_launch_form_cache_refreshes_when_replaced_file_keeps_mtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "run-game"
            path.write_bytes(ELF)
            self.assertFalse(unsupported_launch_form(str(path)))
            self.assertTrue(detectable_file(str(path)))
            info = path.stat()
            script = b"#!/bin/sh\nexec /games/Game\n"
            script += b"\n" * (len(ELF) - len(script))
            path.write_bytes(script)
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertEqual(path.stat().st_size, info.st_size)
            self.assertEqual(path.stat().st_mtime_ns, info.st_mtime_ns)
            self.assertTrue(unsupported_launch_form(str(path)))
            self.assertFalse(detectable_file(str(path)))
            proc = root / "proc"
            proc.mkdir()
            _process(proc, 3, str(path))
            path.write_bytes(ELF)
            hits, _ = running_files(frozenset({str(path)}), proc)
            self.assertEqual(hits, {str(path)})
            info = path.stat()
            path.write_bytes(script)
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            hits, _ = running_files(frozenset({str(path)}), proc)
            self.assertEqual(hits, frozenset())
