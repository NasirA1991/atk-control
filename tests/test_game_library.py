from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from atk_control.game_library import (
    LibraryScan,
    parse_vdf,
    scan_desktop_directories,
    scan_installed_games,
    scan_retroarch_directories,
    scan_steam_roots,
)


def write_desktop(
    directory: Path,
    name: str,
    *,
    title: str,
    exec_value: str = "heroic --launch game",
    icon: str = "game-icon",
    categories: str = "Game;",
    hidden: bool = False,
    no_display: bool = False,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={title}",
        f"Categories={categories}",
        f"Exec={exec_value}",
        f"Icon={icon}",
    ]
    if hidden:
        lines.append("Hidden=true")
    if no_display:
        lines.append("NoDisplay=true")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class VdfTests(unittest.TestCase):
    def test_nested_values_escapes_and_comments(self) -> None:
        document = parse_vdf(
            '"root"\n{\n'
            '  // comment\n'
            '  "path" "C:\\\\Games\\\\Steam"\n'
            '  "nested" { "name" "A \\"quoted\\" game" "flag" "4" }\n'
            '}\n'
        )
        self.assertEqual(document["root"]["path"], "C:\\Games\\Steam")
        self.assertEqual(
            document["root"]["nested"]["name"],
            'A "quoted" game',
        )
        self.assertEqual(document["root"]["nested"]["flag"], "4")

    def test_malformed_vdf_is_rejected(self) -> None:
        for text in ('"root" { "value"', '"root" }', '"root" "value" }'):
            with self.assertRaises(ValueError):
                parse_vdf(text)


class SteamLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.primary = self.root / "steam"
        self.secondary = self.root / "games"
        self.primary_steamapps = self.primary / "steamapps"
        self.secondary_steamapps = self.secondary / "steamapps"
        self.primary_steamapps.mkdir(parents=True)
        self.secondary_steamapps.mkdir(parents=True)
        (self.primary_steamapps / "libraryfolders.vdf").write_text(
            '"libraryfolders"\n{\n'
            f'  "0" {{ "path" "{self.primary}" }}\n'
            f'  "1" {{ "path" "{self.secondary}" }}\n'
            '}\n',
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def manifest(self, root: Path, app_id: str, name: str, flags: str = "4") -> None:
        (root / "steamapps" / f"appmanifest_{app_id}.acf").write_text(
            '"AppState"\n{\n'
            f'  "appid" "{app_id}"\n'
            f'  "name" "{name}"\n'
            f'  "StateFlags" "{flags}"\n'
            '}\n',
            encoding="utf-8",
        )

    def test_proton_game_titles_survive_tool_filter(self) -> None:
        for app_id, title in enumerate(
            ("Proton Drive", "Proton 2 Racing", "Proton Experimental", "Proton 9.0-4",
             "Proton 10.0", "Proton Hotfix"), start=100
        ):
            self.manifest(self.primary, str(app_id), title)
        games, warnings = scan_steam_roots([self.primary])
        self.assertEqual(warnings, [])
        self.assertCountEqual([game.title for game in games], ["Proton Drive", "Proton 2 Racing"])

    def test_libraryfolders_include_secondary_library_and_skip_tools_and_incomplete(self) -> None:
        self.manifest(self.primary, "100", "Game One")
        self.manifest(self.primary, "228980", "Steamworks Common Redistributables")
        self.manifest(self.primary, "2180100", "Proton Hotfix")
        self.manifest(self.primary, "101", "Incomplete Game", flags="2")
        self.manifest(self.secondary, "200", "Game Two")
        self.manifest(self.secondary, "100", "Game One")
        cache = self.primary / "appcache" / "librarycache" / "100"
        cache.mkdir(parents=True)
        icon = cache / ("a" * 40 + ".jpg")
        icon.write_bytes(b"jpeg")
        # Ambiguous cache directory: no icon should be selected.
        other_cache = self.primary / "appcache" / "librarycache" / "200"
        other_cache.mkdir(parents=True)
        (other_cache / ("c" * 40 + ".jpg")).write_bytes(b"jpeg")
        (other_cache / ("d" * 40 + ".jpg")).write_bytes(b"second")

        games, warnings = scan_steam_roots([self.primary])
        self.assertEqual(warnings, [])
        titles = sorted(GameCandidate.title for GameCandidate in games)
        self.assertEqual(titles, ["Game One", "Game One", "Game Two"])
        self.assertTrue(all(GameCandidate.provider == "steam" for GameCandidate in games))
        self.assertTrue(all(GameCandidate.source == "Steam" for GameCandidate in games))
        self.assertEqual(
            {GameCandidate.provider_id for GameCandidate in games},
            {"100", "200"},
        )
        self.assertEqual(len({GameCandidate.id for GameCandidate in games}), 3)
        self.assertTrue(all(game.icon is None for game in games if game.provider_id == "200"))
        # Both Game One library copies inherit the unambiguous primary icon.
        primary_copies = [game for game in games if game.provider_id == "100"]
        self.assertTrue(all(game.icon and game.icon["kind"] == "file" for game in primary_copies))

    def test_libraryfolders_ordering_does_not_depend_on_title(self) -> None:
        self.manifest(self.primary, "100", "Zeta")
        self.manifest(self.secondary, "200", "Alpha")
        games, _warnings = scan_steam_roots([self.primary])
        self.assertEqual({game.provider_id for game in games}, {"100", "200"})

    def test_legacy_libraryfolders_key_and_string_entries(self) -> None:
        self.manifest(self.primary, "100", "Game One")
        self.manifest(self.secondary, "200", "Game Two")
        (self.primary_steamapps / "libraryfolders.vdf").write_text(
            '"LibraryFolders"\n{\n'
            f'  "1" "{self.primary}"\n'
            f'  "2" "{self.secondary}"\n'
            '}\n',
            encoding="utf-8",
        )
        games, warnings = scan_steam_roots([self.primary])
        self.assertEqual(warnings, [])
        self.assertEqual({game.provider_id for game in games}, {"100", "200"})

    def test_malformed_libraryfolders_warns_without_crashing(self) -> None:
        (self.primary_steamapps / "libraryfolders.vdf").write_text(
            '"libraryfolders" {', encoding="utf-8"
        )
        games, warnings = scan_steam_roots([self.primary])
        self.assertEqual(games, [])
        self.assertIn("Some Steam library metadata could not be read.", warnings)


class SteamShortcutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        desktop = patch("atk_control.game_library._desktop_application_dirs", return_value=[])
        desktop.start()
        self.addCleanup(desktop.stop)
        self.file = self.home / ".local/share/Steam/userdata/123/config/shortcuts.vdf"
        self.file.parent.mkdir(parents=True)
        self.exe = self.home / "Game with spaces.exe"
        self.exe.touch()

    def entry(self, path, name="Example", hidden=False):
        return (b'\x000\0\x02appid\0\x01\x00\x00\xff\x01AppName\0' + name.encode()
                + b'\0\x01Exe\0"' + os.fsencode(path) + b'"\0\x01icon\0example-icon\0'
                + b'\x01LaunchOptions\0--secret\0\x02IsHidden\0' + int(hidden).to_bytes(4, 'little')
                + b'\0tags\0\x010\0Test\0\x08\x08')

    def scan(self, *entries):
        self.file.write_bytes(b'\0shortcuts\0' + b''.join(entries) + b'\x08\x08')
        return scan_installed_games(home=self.home, env={})

    def test_imports_direct_files_once_and_ignores_launch_options(self):
        from atk_control.game_files import suggestion_only

        native = self.home / "native"
        native.touch()
        result = self.scan(self.entry(self.exe), self.entry(self.exe), self.entry(native, "Linux"))
        self.assertFalse(result.warnings)
        self.assertEqual(len(result.games), 2)
        win, linux = result.games
        self.assertEqual(win.source, "Steam shortcut")
        self.assertEqual(win.icon, {"kind": "theme", "value": "example-icon"})
        self.assertEqual(win.context_path, str(self.exe))
        self.assertEqual(win.provider, "desktop")
        self.assertTrue(suggestion_only(win.context_path))
        self.assertFalse(suggestion_only(linux.context_path))
        self.assertNotIn("--secret", repr(result))
        self.assertEqual(self.scan(self.entry(self.exe, "Renamed")).games[0].id, win.id)

    def test_skips_shared_runners_missing_hidden_and_relative_paths(self):
        runner = self.home / "flatpak"
        runner.touch()
        result = self.scan(self.entry(runner), self.entry(self.exe, hidden=True),
                           self.entry("game.exe"), self.entry(self.home / "missing"))
        self.assertEqual(result.games, ())
        self.assertFalse(result.warnings)

    def test_invalid_binary_marks_scan_incomplete_and_symlink_is_not_read(self):
        for damaged in (b'\0shortcuts\0\x000\0\x01Exe\0oops', b'\0shortcuts\0\x07',
                        b'\0shortcuts\0' + self.entry(self.exe) + b'\x08junk'):
            self.file.write_bytes(damaged)
            result = scan_installed_games(home=self.home, env={})
            self.assertTrue(result.warnings)
            self.assertFalse(result.games)
        self.file.unlink()
        self.file.symlink_to(self.exe)
        self.assertTrue(scan_installed_games(home=self.home, env={}).warnings)

    def test_same_file_keeps_faugus_entry_and_manual_override(self):
        from atk_control.game_profiles import GameProfileStore

        store = GameProfileStore.load(self.home / "profiles.json")
        shortcuts = self.scan(self.entry(self.exe)).games
        self.assertTrue(store.merge_scan(shortcuts))
        self.assertTrue(store.edit_game(shortcuts[0].id, title="My game"))
        config = self.home / ".local/share/faugus-launcher/games.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps([dict(title="Other", gameid="example", path=str(self.exe))]))
        games = self.scan(self.entry(self.exe)).games
        self.assertEqual([game.source for game in games], ["Faugus"])
        self.assertTrue(store.merge_scan(games))
        self.assertEqual(store.game_count(), 1)
        self.assertEqual(store.game(games[0].id).title, "My game")
        self.assertTrue(store.merge_scan(shortcuts))
        self.assertEqual(store.game_count(), 1)
        self.assertEqual(store.game(shortcuts[0].id).title, "My game")

    def test_manual_game_with_matching_path_is_left_alone(self):
        from atk_control.game_profiles import GameProfileStore

        store = GameProfileStore.load(self.home / "profiles.json")
        key = store.add_manual_game("Custom", context_path=str(self.exe))
        self.assertTrue(store.merge_scan(self.scan(self.entry(self.exe)).games))
        self.assertEqual(store.game_count(), 1)
        self.assertTrue(store.game(key).manual)


class DesktopLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.first = self.root / "user" / "applications"
        self.second = self.root / "system" / "applications"
        self.first.mkdir(parents=True)
        self.second.mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_game_shortcuts_are_filtered_and_sources_identified(self) -> None:
        write_desktop(
            self.first, "amber.desktop", title="Amber Summit",
            exec_value="heroic --launch amber", icon="amber-icon",
        )
        write_desktop(
            self.first, "desert.desktop", title="Desert Rally",
            exec_value="retroarch --fullscreen", icon="desert-icon",
        )
        write_desktop(
            self.first, "faugus.desktop", title="Façade",
            exec_value="faugus-launcher -G face", icon="face",
        )
        write_desktop(
            self.first, "unknown.desktop", title="Unknown Game",
            exec_value="/opt/games/run", icon="unknown",
        )
        write_desktop(
            self.first, "steamworld-dig.desktop", title="SteamWorld Dig",
            exec_value="/opt/games/SteamWorldDig", icon="steamworld-dig",
        )
        # Steam shortcuts are covered by appmanifest inventory; skip them.
        write_desktop(
            self.first, "steam-game.desktop", title="Steam Game",
            exec_value="steam steam://rungameid/123", icon="steam_icon_123",
        )
        write_desktop(
            self.first, "steam.desktop", title="Steam", exec_value="steam",
            icon="steam",
        )
        write_desktop(
            self.first, "com.valvesoftware.Steam.desktop", title="Steam",
            exec_value="/usr/bin/flatpak run --command=steam com.valvesoftware.Steam",
            icon="com.valvesoftware.Steam",
        )
        write_desktop(
            self.first, "com.heroicgameslauncher.hgl.desktop", title="Heroic Games Launcher",
            exec_value="heroic", categories="Game;",
            icon="com.heroicgameslauncher.hgl",
        )
        write_desktop(
            self.first, "net.lutris.Lutris.desktop", title="Lutris",
            exec_value="lutris", icon="net.lutris.Lutris",
        )
        write_desktop(
            self.first, "retroarch.desktop", title="RetroArch",
            exec_value="retroarch", categories="Game;Emulator;",
        )
        write_desktop(
            self.first, "utility.desktop", title="Utility",
            exec_value="utility", categories="Utility;",
        )
        write_desktop(self.first, "hidden.desktop", title="Hidden", hidden=True)
        write_desktop(self.first, "no-display.desktop", title="Hidden Too", no_display=True)
        write_desktop(self.first, "nocategory.desktop", title="No Category", categories="")
        # Lower-priority directory contains the same ID and a different title.
        write_desktop(self.second, "amber.desktop", title="Amber From System")

        games, warnings = scan_desktop_directories([self.first, self.second])
        self.assertEqual(warnings, [])
        by_id = {game.provider_id: game for game in games}
        self.assertEqual(
            set(by_id),
            {"amber.desktop", "desert.desktop", "faugus.desktop", "unknown.desktop",
             "steamworld-dig.desktop"},
        )
        self.assertEqual(by_id["amber.desktop"].title, "Amber Summit")
        self.assertEqual(by_id["amber.desktop"].source, "Heroic")
        self.assertEqual(by_id["desert.desktop"].source, "RetroArch")
        self.assertEqual(by_id["faugus.desktop"].source, "Faugus")
        self.assertEqual(by_id["unknown.desktop"].source, "Desktop shortcut")
        self.assertEqual(by_id["steamworld-dig.desktop"].source, "Desktop shortcut")
        self.assertTrue(all(game.provider == "desktop" for game in games))
        self.assertTrue(
            all(game.id == f"desktop:{game.provider_id}" for game in games)
        )

    def test_absolute_icon_must_be_a_bounded_regular_file(self) -> None:
        icon = self.root / "icon.png"
        icon.write_bytes(b"icon")
        write_desktop(
            self.first, "absolute.desktop", title="Absolute",
            exec_value="/opt/game/run", icon=str(icon),
        )
        games, _warnings = scan_desktop_directories([self.first])
        self.assertEqual(len(games), 1)
        self.assertEqual(games[0].icon, {"kind": "file", "value": str(icon)})

        link = self.root / "icon-link.png"
        link.symlink_to(icon)
        write_desktop(
            self.first, "linked.desktop", title="Linked",
            exec_value="/opt/game/run", icon=str(link),
        )
        games, _warnings = scan_desktop_directories([self.first])
        linked = next(game for game in games if game.provider_id == "linked.desktop")
        self.assertIsNone(linked.icon)

    def test_theme_icon_and_control_title_handling(self) -> None:
        write_desktop(self.first, "theme.desktop", title="Theme", icon="theme_game")
        write_desktop(self.first, "bad.desktop", title="Bad\nTitle")
        games, _warnings = scan_desktop_directories([self.first])
        self.assertEqual([game.title for game in games], ["Theme"])
        self.assertEqual(games[0].icon, {"kind": "theme", "value": "theme_game"})

    def test_argument_runner_shortcut_has_no_runner_identity(self) -> None:
        write_desktop(
            self.first, "emu.desktop", title="Emulated Game",
            exec_value="/opt/custom-runner /roms/GameA.cdi", icon="emu",
        )
        games, warnings = scan_desktop_directories([self.first])
        self.assertEqual(warnings, [])
        self.assertEqual(len(games), 1)
        self.assertEqual(games[0].context_path, "")


class RetroArchTests(unittest.TestCase):
    def test_playlists_yield_stable_local_games(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            root.joinpath("amber.gba").touch()
            root.joinpath("Amber.lpl").write_text(
                json.dumps([
                    {"path": "amber.gba", "label": "Amber Quest"},
                    {"path": "https://example.invalid/stream", "label": "Streamed"},
                ]),
                encoding="utf-8",
            )
            root.joinpath("Broken.lpl").write_text("{not json", encoding="utf-8")
            games, warnings = scan_retroarch_directories([root])
        self.assertEqual([game.title for game in games], ["Amber Quest"])
        self.assertEqual(games[0].provider, "retroarch")
        self.assertEqual(games[0].source, "RetroArch")
        self.assertTrue(games[0].id.startswith("retroarch:"))
        self.assertTrue(warnings)


    def test_archive_and_invalid_local_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bundle.zip").touch()
            paths = ["bundle.zip#game.gba", "lost.zip#game.gba", ".", None, "", "bad\x00path",
                     "ftp://invalid/game", "absent.gba"]
            (root / "archive.lpl").write_text(json.dumps([
                {"label": "Game", "path": path} for path in paths
            ]))
            games, warnings = scan_retroarch_directories([root])
            self.assertFalse(warnings)
            self.assertEqual([g.context_path for g in games], [str(root / paths[0])])

    def test_playlist_count_is_bounded(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            root.joinpath("amber.gba").touch()
            for name in ("One.lpl", "Two.lpl"):
                root.joinpath(name).write_text(json.dumps([
                    {"path": "amber.gba", "label": name},
                ]))
            with patch("atk_control.game_library.MAX_PLAYLISTS", 1):
                games, warnings = scan_retroarch_directories([root])
        self.assertEqual(len(games), 1)
        self.assertTrue(any("left unscanned" in warning for warning in warnings))


class LauncherFixtureTests(unittest.TestCase):
    def test_exported_games_and_playlists_against_manifest(self):
        fixtures = Path(__file__).parent / "fixtures" / "launchers"
        manifest = json.loads((fixtures / "cases.json").read_text())
        cases = {case["id"]: case for case in manifest["cases"]}
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder) / "home"
            shutil.copytree(fixtures / "home", home)
            # Rebase descriptive paths only. Never execute the game shortcuts.
            for pattern in ("*.desktop", "*.lpl"):
                for path in home.rglob(pattern):
                    path.write_text(path.read_text().replace(manifest["virtual_home"], str(home)))
            roots = [home / ".local/share/applications",
                     home / ".local/share/flatpak/exports/share/applications"]
            games, warnings = scan_desktop_directories(roots)
            self.assertFalse(warnings)
            expected = cases["desktop-exported-game-shortcuts"]["expected_matches"]
            self.assertCountEqual([g.title for g in games], [g["title"] for g in expected])
            self.assertTrue(all(not g.context_path for g in games))
            self.assertTrue(all(g.icon for g in games))
            roms, warnings = scan_retroarch_directories([home / ".config/retroarch/playlists"])
            self.assertFalse(warnings)
            expected = cases["retroarch-playlists"]["expected_matches"]
            self.assertCountEqual([g.title for g in roms], [g["title"] for g in expected])
            self.assertTrue(all(Path(g.context_path).is_file() for g in roms))

    def test_invalid_scan_inputs_do_not_leak_descriptors(self):
        from atk_control.game_library import _read_bytes
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty"
            path.touch()
            with patch("atk_control.game_library.os.fdopen", wraps=os.fdopen) as opened:
                self.assertIsNone(_read_bytes(path, 512))
                with self.assertRaises(OSError):
                    os.fstat(opened.call_args.args[0])


class CombinedScanTests(unittest.TestCase):
    def test_flatpak_returns_a_clear_unavailable_result(self) -> None:
        scan = scan_installed_games(now=123.0, flatpak=True)
        self.assertEqual(scan.games, ())
        self.assertFalse(scan.available)
        self.assertEqual(scan.scanned_at, 123.0)
        self.assertIn("Flatpak", scan.warnings[0])

    def test_empty_environment_returns_no_games(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch(
            "atk_control.game_library._steam_roots_for", return_value=[]
        ), patch(
            "atk_control.game_library._desktop_application_dirs", return_value=[]
        ), patch(
            "atk_control.game_library._retroarch_directories", return_value=[]
        ):
            scan = scan_installed_games(now=456.0, home=folder, flatpak=False)
        self.assertTrue(scan.available)
        self.assertEqual(scan.games, ())
        self.assertEqual(scan.scanned_at, 456.0)
        self.assertEqual(scan.warnings, ())

    def test_flatpak_environment_is_detected(self) -> None:
        with patch.dict(os.environ, {"FLATPAK_ID": "io.github.atkcontrol.AtkControl"}):
            scan = scan_installed_games(now=1.0)
        self.assertFalse(scan.available)
        self.assertEqual(scan.games, ())


class LibraryScanTypeTests(unittest.TestCase):
    def test_type_shape(self) -> None:
        scan = LibraryScan((), 1.0)
        self.assertTrue(scan.available)
        self.assertEqual(scan.warnings, ())


if __name__ == "__main__":
    unittest.main()
