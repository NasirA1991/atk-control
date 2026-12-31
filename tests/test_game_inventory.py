"""End-to-end discovery using only synthetic launcher files."""

import json
import shutil
import sqlite3
import struct
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from atk_control.game_inventory import combine_shortcuts, shortcut_info
from atk_control.game_library import scan_installed_games
from atk_control.game_profiles import DeviceIdentity, GameProfileStore


class InventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = home = Path(tmp.name) / "home"
        shutil.copytree(Path(__file__).parent / "fixtures/launchers/home", home)
        for path in home.rglob("*"):
            if path.is_file() and path.suffix != ".db":
                data = path.read_bytes()
                if b"/home/synthetic" in data:
                    path.write_bytes(data.replace(b"/home/synthetic", bytes(home)))
        self.db = home / ".local/share/lutris/pga.db"
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE games SET directory=replace(directory,?,?)", ("/home/synthetic", str(home)))
            db.commit()

    def scan(self, flatpak=False):
        env = {"WINEPREFIX": str(self.home / "Games/EpicPrefixes/SyntheticEGL")}
        data = self.home / ".local/share"
        with patch("atk_control.game_library._desktop_application_dirs",
                   return_value=[data / "applications", data / "flatpak/exports/share/applications"]):
            return scan_installed_games(home=self.home, env=env, flatpak=flatpak)

    def test_inventory(self):
        before = self.db.read_bytes()
        result = self.scan()
        self.assertFalse(result.warnings)
        self.assertEqual(Counter(g.source for g in result.games), {
            "Heroic": 2, "Epic Games": 1, "Legendary": 1, "Faugus": 1,
            "Lutris": 1, "Bottles": 1, "Minigalaxy": 2, "RetroArch": 2,
            "Prism Launcher": 1, "RPCS3": 2,
        })
        shortcut_games = {
            "Synthetic Epic Game",
            "Synthetic Faugus Game",
            "Synthetic Lutris Game",
            "Synthetic Prism Instance",
        }
        self.assertFalse([g for g in result.games if g.id.startswith("desktop:")])
        for title in shortcut_games:
            g = next(game for game in result.games if game.title == title)
            self.assertTrue(g.icon)
            if g.source == "Prism Launcher":
                self.assertFalse(g.context_path)
            else:
                self.assertTrue(Path(g.context_path).is_file())
        store = GameProfileStore.load(self.home / "profile.json")
        self.assertTrue(store.merge_scan(result.games), store.error)
        self.assertTrue(store.merge_scan(self.scan().games))
        self.assertEqual(store.library_revision, 1)
        self.assertEqual(store.game_count(), 14)
        self.assertEqual(before, self.db.read_bytes())

    def test_rescan_preserves_conflicting_shortcut_and_launcher_assignments(self):
        installed = next(game for game in self.scan().games if game.source == "Faugus")
        legacy = replace(installed, id="desktop:synthetic-faugus-game.desktop",
                         provider="desktop", context=installed.provider_id)
        path = self.home / "profile.json"
        store = GameProfileStore.load(path)
        key = store.create_enrollment(DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        ))
        assert key is not None
        self.assertTrue(store.merge_scan([legacy, installed]))
        self.assertTrue(store.set_game_links(key, 2, [legacy.id]))
        self.assertTrue(store.set_game_links(key, 3, [installed.id]))
        for complete in (False, True):
            self.assertTrue(store.merge_scan([installed], complete=complete))
            store = GameProfileStore.load(path)
            self.assertEqual(store.links(key), {legacy.id: 2, installed.id: 3})
            self.assertEqual(store.game(legacy.id).missing, complete)
            self.assertFalse(store.game(installed.id).missing)

    def test_shortcut_appearance_keeps_the_installed_id_and_profile_link(self) -> None:
        shortcut = (
            self.home / ".local/share/applications/synthetic-faugus-game.desktop"
        )
        saved = shortcut.read_text(encoding="utf-8")
        shortcut.unlink()
        before = self.scan()
        installed = next(game for game in before.games if game.source == "Faugus")
        self.assertTrue(installed.id.startswith("launcher:faugus:"))

        store = GameProfileStore.load(self.home / "profile.json")
        enrollment = store.create_enrollment(DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        ))
        self.assertIsNotNone(enrollment)
        assert enrollment is not None
        self.assertTrue(store.merge_scan(before.games))
        self.assertTrue(store.set_game_links(enrollment, 2, [installed.id]))

        shortcut.write_text(saved, encoding="utf-8")
        with_shortcut = self.scan()
        self.assertEqual(
            [game.id for game in with_shortcut.games if game.source == "Faugus"],
            [installed.id],
        )
        self.assertTrue(store.merge_scan(with_shortcut.games))
        self.assertEqual(store.links(enrollment), {installed.id: 2})
        self.assertIsNone(store.game("desktop:synthetic-faugus-game.desktop"))

        shortcut.unlink()
        self.assertTrue(store.merge_scan(self.scan().games))
        self.assertEqual(store.links(enrollment), {installed.id: 2})
        self.assertFalse(store.game(installed.id).missing)

    def test_one_record_per_installation_across_launcher_and_store_filters(self):
        path = self.home / "profile.json"
        store = GameProfileStore.load(path)
        self.assertTrue(store.merge_scan(self.scan().games))
        games = GameProfileStore.load(path).game_records()
        heroic = [game for game in games if "Heroic" in game.categories]
        self.assertEqual({game.categories for game in heroic},
                         {("Heroic", "Epic Games Store"), ("Heroic", "GOG")})
        epic = [game for game in games if "Epic Games Store" in game.categories]
        self.assertEqual({game.source for game in epic}, {"Heroic", "Epic Games", "Legendary"})
        self.assertEqual(len(epic), 3)
        self.assertEqual(next(g for g in games if g.source == "Faugus").categories, ("Faugus",))
        self.assertEqual(next(g for g in games if g.source == "Lutris").categories, ("Lutris",))

    def test_lutris_optional_service_tags_preserve_existing_game_id(self):
        store = GameProfileStore.load(self.home / "profile.json")
        self.assertTrue(store.merge_scan(self.scan().games))
        game_id = next(g.id for g in store.game_records() if g.source == "Lutris")
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("ALTER TABLE games RENAME COLUMN service TO legacy_service")
            db.commit()
            self.assertTrue(store.merge_scan(self.scan().games))
            self.assertEqual(store.game(game_id).categories, ("Lutris",))
            db.execute("ALTER TABLE games RENAME COLUMN legacy_service TO service")
            for service, label in (("ubisoft", "Ubisoft Connect"), ("ea_app", "EA app"),
                                   ("battlenet", "Battle.net"), ("egs", "Epic Games Store"),
                                   ("gog", "GOG"), ("unknown", "")):
                db.execute("UPDATE games SET service=?", (service,))
                db.commit()
                self.assertTrue(store.merge_scan(self.scan().games))
                self.assertEqual(store.game(game_id).storefront, label)

    def test_heroic_shortcuts_keep_stores_distinct(self):
        self.assertEqual(shortcut_info("Heroic", "xdg-open heroic://launch/nile/ABC"),
                         ("ABC", "Amazon Games"))
        self.assertEqual(shortcut_info("Heroic", "heroic heroic://launch/gog/123"), ("123", "GOG"))
        self.assertEqual(shortcut_info("Heroic", "heroic heroic://launch/sideload/123"), ("", ""))
        game = next(g for g in self.scan().games if g.source == "Heroic" and g.storefront == "GOG")
        shortcut = replace(game, id="other", context=game.provider_id, storefront="Epic Games Store")
        self.assertEqual(list(combine_shortcuts([shortcut], [game])), [shortcut, game])

    def test_ambiguous_shortcut_keeps_separate_instances(self):
        exported = next(g for g in self.scan().games if g.source == "Lutris")
        shortcut = replace(exported, context_path="")
        a = replace(exported, id="a", provider_id=shortcut.context)
        b = replace(a, id="b", context_path="/different/game")
        self.assertEqual(list(combine_shortcuts([shortcut], [a, b])), [shortcut, a, b])

    def test_lutris_finds_game_configs_in_the_data_directory(self):
        config = self.home / ".config/lutris"
        data = self.home / ".local/share/lutris"
        shutil.copytree(config / "games", data / "games")
        shutil.rmtree(config)
        result = self.scan()
        self.assertFalse(result.warnings)
        self.assertTrue(any(
            game.source == "Lutris" and game.title == "Synthetic Lutris Game"
            for game in result.games
        ))

    def test_lutris_honors_pga_path(self):
        custom = self.home / "custom-lutris" / "pga.db"
        custom.parent.mkdir(parents=True)
        shutil.copy2(self.db, custom)
        self.db.unlink()
        (self.home / ".config/lutris/lutris.conf").write_text(
            "[lutris]\npga_path = " + str(custom) + "\n", encoding="utf-8"
        )
        result = self.scan()
        self.assertFalse(result.warnings)
        self.assertTrue(any(
            game.source == "Lutris" and game.title == "Synthetic Lutris Game"
            for game in result.games
        ))

    def test_faugus_category_lists_do_not_hide_games(self):
        path = self.home / ".local/share/faugus-launcher/games.json"
        games = json.loads(path.read_text())
        games[0]["category"] = ["Action", "Favourites"]
        path.write_text(json.dumps(games))
        result = self.scan()
        self.assertTrue(any(
            game.source == "Faugus" and game.title == "Synthetic Faugus Game"
            for game in result.games
        ))

    def test_heroic_uses_local_gog_metadata_when_the_library_cache_is_missing(self):
        (self.home / ".config/heroic/store_cache/gog_library.json").unlink()
        (self.home / "Games/Heroic/SyntheticGogGame/goggame-1234567890.info").write_text(
            json.dumps({"name": "Local GOG Metadata Title"}),
            encoding="utf-8",
        )
        result = self.scan()
        game = next(
            g for g in result.games
            if g.source == "Heroic" and g.title == "Local GOG Metadata Title"
        )
        self.assertIsNotNone(game.context_path)

    def test_minigalaxy_uses_cached_artwork_when_local_icons_are_absent(self):
        game_dir = self.home / "GOG Games" / "Synthetic GOG Linux Game"
        (game_dir / "support" / "icon.png").unlink()
        (game_dir / "thumbnail.jpg").unlink()
        result = self.scan()
        game = next(g for g in result.games if g.title == "Synthetic GOG Linux Game")
        self.assertEqual(
            game.icon,
            {
                "kind": "file",
                "value": str(
                    self.home / ".cache/minigalaxy/icons/1234567890.png"
                ),
            },
        )

    def test_bottles_falls_back_to_a_bottle_program_icon(self):
        library = self.home / ".local/share/bottles/library.yml"
        lines = [
            line for line in library.read_text().splitlines()
            if not line.strip().startswith("icon:")
        ]
        library.write_text("\n".join(lines) + "\n")
        result = self.scan()
        game = next(
            g for g in result.games
            if g.source == "Bottles" and g.title == "Synthetic Game"
        )
        self.assertEqual(
            game.icon,
            {
                "kind": "file",
                "value": str(
                    self.home
                    / ".local/share/bottles/bottles/SyntheticBottle/icons/Synthetic Game.png"
                ),
            },
        )

    def test_bottles_custom_path(self):
        source = self.home / ".local/share/bottles/bottles/SyntheticBottle"
        custom = self.home / "Custom Bottles" / "Moved Bottle"
        custom.parent.mkdir()
        shutil.copytree(source, custom)
        library = self.home / ".local/share/bottles/library.yml"
        library.write_text(
            library.read_text().replace(
                "    name: SyntheticBottle\n    path: SyntheticBottle",
                f"    name: SyntheticBottle\n    path: {custom}",
            ),
            encoding="utf-8",
        )
        result = self.scan()
        game = next(
            g for g in result.games
            if g.source == "Bottles" and g.title == "Synthetic Game"
        )
        self.assertTrue(Path(game.context_path).is_relative_to(custom))

    def test_bottles_steam_environment(self):
        source = self.home / ".local/share/bottles/bottles/SyntheticBottle"
        virtual = self.home / ".local/share/bottles/steam/9999"
        shutil.copytree(source, virtual)
        prefix = self.home / "Steam/steamapps/compatdata/9999/pfx"
        (prefix / "drive_c").parent.mkdir(parents=True)
        shutil.copytree(source / "drive_c", prefix / "drive_c")
        library = self.home / ".local/share/bottles/library.yml"
        text = (
            library.read_text()
            .replace(
                "    name: SyntheticBottle\n    path: SyntheticBottle",
                f"    name: 9999\n    path: {prefix}",
            )
            .replace("  name: Synthetic Game\n", "  name: Synthetic Game\n  steam: true\n", 1)
        )
        text = "\n".join(
            line for line in text.splitlines() if not line.strip().startswith("icon:")
        ) + "\n"
        library.write_text(text, encoding="utf-8")
        result = self.scan()
        game = next(
            g for g in result.games
            if g.source == "Bottles" and g.title == "Synthetic Game"
        )
        self.assertTrue(Path(game.context_path).is_relative_to(prefix))
        self.assertEqual(
            game.icon,
            {"kind": "file", "value": str(virtual / "icons/Synthetic Game.png")},
        )

    def test_prism_additional_instances_do_not_require_mmc_pack(self):
        additional = self.home / "ExtraPrism"
        instance = additional / "ExtraInstance"
        instance.mkdir(parents=True)
        (instance / "instance.cfg").write_text(
            "[General]\nConfigVersion=1.3\nInstanceType=OneSix\n"
            "name=Extra Prism Instance\nuuid=extra-prism-uuid\n",
            encoding="utf-8",
        )
        (self.home / ".local/share/PrismLauncher/prismlauncher.cfg").write_text(
            "[General]\nInstanceDir=instances\n"
            "AdditionalInstanceDirs=" + json.dumps([str(additional)]) + "\n"
            "IconsDir=icons\n",
            encoding="utf-8",
        )
        result = self.scan()
        self.assertTrue(any(
            game.source == "Prism Launcher" and game.title == "Extra Prism Instance"
            for game in result.games
        ))

    def test_prism_uses_configured_instance_dir(self):
        custom = self.home / "My Custom Instances"
        instance = custom / "CustomInstance"
        instance.mkdir(parents=True)
        (instance / "instance.cfg").write_text(
            "[General]\nConfigVersion=1.3\nInstanceType=OneSix\n"
            "name=Custom Prism Instance\nuuid=custom-prism-uuid\n",
            encoding="utf-8",
        )
        (self.home / ".local/share/PrismLauncher/prismlauncher.cfg").write_text(
            "[General]\nInstanceDir=" + json.dumps(str(custom)) + "\n"
            "AdditionalInstanceDirs=[]\nIconsDir=icons\n",
            encoding="utf-8",
        )
        result = self.scan()
        self.assertTrue(any(
            game.source == "Prism Launcher" and game.title == "Custom Prism Instance"
            for game in result.games
        ))

    def test_rpcs3_reads_param_sfo_title_and_icon(self):
        directory = self.home / "roms/ps3/SFO Game"
        ps3_game = directory / "PS3_GAME"
        ps3_game.mkdir(parents=True)
        value = b"Synthetic SFO Title\x00"
        key_table = b"TITLE\x00"
        header = b"\x00PSF" + struct.pack("<IIII", 0x101, 36, 42, 1)
        entry = struct.pack("<HHIII", 0, 0x0204, len(value), len(value), 0)
        (ps3_game / "PARAM.SFO").write_bytes(header + entry + key_table + value)
        (ps3_game / "ICON0.PNG").write_bytes(b"\x89PNG\r\n\x1a\n")
        with (self.home / ".config/rpcs3/games.yml").open("a") as games:
            games.write(f"BXYZ00001: {directory}\n")
        result = self.scan()
        game = next(g for g in result.games if g.title == "Synthetic SFO Title")
        self.assertEqual(game.source, "RPCS3")
        self.assertEqual(game.icon, {
            "kind": "file",
            "value": str(ps3_game / "ICON0.PNG"),
        })

    def test_flatpak_skips_all_host_readers(self):
        with patch("atk_control.game_inventory.scan_launchers") as read:
            self.assertFalse(self.scan(flatpak=True).available)
            read.assert_not_called()

    def test_bad_database_and_malformed_json_isolated(self):
        self.db.write_bytes(b"broken")
        (self.home / ".config/legendary/installed.json").write_text("{")
        result = self.scan()
        self.assertTrue(result.warnings)
        self.assertFalse(any(g.source == "Legendary" for g in result.games))
        self.assertTrue(any(g.source == "Bottles" for g in result.games))
        self.assertFalse(next(g for g in result.games if g.source == "Lutris").context_path)

    def test_game_inventory_imports_without_game_library_and_helpers_work(self):
        import subprocess
        import sys

        from atk_control.game_scan_utils import (
            clean_title,
            read_bounded_bytes,
            sha256_digest,
        )

        check = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; import atk_control.game_inventory; "
                "assert 'atk_control.game_library' not in sys.modules",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(check.returncode, 0, check.stderr)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            good = root / "good.txt"
            good.write_bytes(b"hello")
            self.assertEqual(read_bounded_bytes(good, 5), b"hello")
            self.assertIsNone(read_bounded_bytes(good, 4))
            empty = root / "empty.txt"
            empty.touch()
            self.assertIsNone(read_bounded_bytes(empty, 10))
            link = root / "link.txt"
            link.symlink_to(good)
            self.assertIsNone(read_bounded_bytes(link, 10))
        self.assertEqual(clean_title("  Test\u0065\u0301  "), "Test\u00e9")
        self.assertIsNone(clean_title("bad\x00title"))
        self.assertIsNone(clean_title("x" * 201))
        self.assertEqual(len(sha256_digest("atk-control")), 64)
        self.assertEqual(sha256_digest("atk-control"), sha256_digest("atk-control"))
