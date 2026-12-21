"""End-to-end discovery using only synthetic launcher files."""

import shutil
import sqlite3
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from atk_control.game_inventory import combine_shortcuts
from atk_control.game_library import scan_installed_games
from atk_control.game_profiles import GameProfileStore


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
            "Prism Launcher": 1,
        })
        shortcuts = [g for g in result.games if g.id.startswith("desktop:")]
        self.assertEqual(len(shortcuts), 4)
        for g in shortcuts:
            self.assertTrue(g.icon)
            if g.source == "Prism Launcher":
                self.assertFalse(g.context_path)
            else:
                self.assertTrue(Path(g.context_path).is_file())
        store = GameProfileStore.load(self.home / "profile.json")
        self.assertTrue(store.merge_scan(result.games), store.error)
        self.assertTrue(store.merge_scan(self.scan().games))
        self.assertEqual(store.library_revision, 1)
        self.assertEqual(store.game_count(), 12)
        self.assertEqual(before, self.db.read_bytes())

    def test_ambiguous_shortcut_keeps_separate_instances(self):
        exported = next(g for g in self.scan().games if g.source == "Lutris")
        shortcut = replace(exported, context_path="")
        a = replace(exported, id="a", provider_id=shortcut.context)
        b = replace(a, id="b", context_path="/different/game")
        self.assertEqual(list(combine_shortcuts([shortcut], [a, b])), [shortcut, a, b])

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
