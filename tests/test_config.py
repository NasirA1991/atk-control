"""Preference loading, validation and atomic persistence."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from atk_control import config


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.temp.name})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.temp.cleanup()

    def write(self, payload: object) -> None:
        path = config.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")

    def test_notification_preferences_default_off(self):
        prefs = config.sanitize({"profile_notifications": "yes", "dpi_notifications": 1})
        self.assertFalse(prefs["profile_notifications"])
        self.assertFalse(prefs["dpi_notifications"])

    def test_bad_types_fall_back_and_do_not_crash(self) -> None:
        self.write({
            "live_refresh_seconds": "fast",
            "full_refresh_seconds": None,
            "start_hidden": "yes",
            "tray_icon_style": "not-a-style",
            "unknown": [1, 2, 3],
        })
        data = config.load()
        self.assertEqual(data["live_refresh_seconds"], config.DEFAULTS["live_refresh_seconds"])
        self.assertEqual(data["full_refresh_seconds"], config.DEFAULTS["full_refresh_seconds"])
        self.assertFalse(data["start_hidden"])
        self.assertEqual(data["low_battery_threshold"], 15)
        self.assertEqual(data["tray_icon_style"], config.DEFAULT_TRAY_STYLE)

    def test_numbers_are_clamped_and_unknown_keys_are_dropped(self) -> None:
        self.write({"live_refresh_seconds": 999, "full_refresh_seconds": 1, "start_hidden": True, "x": 1})
        data = config.load()
        self.assertEqual(data["live_refresh_seconds"], 120.0)
        self.assertEqual(data["full_refresh_seconds"], 120.0)
        self.assertTrue(data["start_hidden"])
        self.assertNotIn("x", data)

    def test_full_refresh_keeps_a_shorter_saved_value_when_above_live(self) -> None:
        self.write({"live_refresh_seconds": 60, "full_refresh_seconds": 120})
        self.assertEqual(config.load()["full_refresh_seconds"], 120.0)
        self.write({"live_refresh_seconds": 60, "full_refresh_seconds": 30})
        self.assertEqual(config.load()["full_refresh_seconds"], 60.0)

    def test_tray_style_and_appearance_round_trip_and_fallbacks(self) -> None:
        self.assertTrue(config.save({
            "tray_icon_style": "ring_number",
            "tray_color_mode": "light",
            "tray_status_colors": False,
        }))
        data = config.load()
        self.assertEqual(data["tray_icon_style"], "ring_number")
        self.assertEqual(data["tray_color_mode"], "light")
        self.assertFalse(data["tray_status_colors"])
        self.write({
            "tray_icon_style": "quad",
            "tray_color_mode": [],
            "tray_status_colors": "false",
        })
        data = config.load()
        self.assertEqual(data["tray_icon_style"], config.DEFAULT_TRAY_STYLE)
        self.assertEqual(data["tray_color_mode"], config.DEFAULT_TRAY_COLOR_MODE)
        self.assertTrue(data["tray_status_colors"])

    def test_low_battery_threshold_is_bounded(self) -> None:
        self.assertEqual(config.DEFAULTS["low_battery_threshold"], 15)
        self.write({"low_battery_threshold": 999})
        self.assertEqual(config.load()["low_battery_threshold"], 50)
        self.write({"low_battery_threshold": 0})
        self.assertEqual(config.load()["low_battery_threshold"], 5)
        self.write({"low_battery_threshold": "20"})
        self.assertEqual(config.load()["low_battery_threshold"], 15)
        self.write({"low_battery_threshold": 25})
        self.assertEqual(config.load()["low_battery_threshold"], 25)

    def test_huge_integers_are_ignored_without_losing_other_preferences(self) -> None:
        huge = int("9" * 400)
        for key in (
            "low_battery_threshold",
            "live_refresh_seconds",
            "full_refresh_seconds",
        ):
            for value in (huge, -huge):
                payload = {
                    key: value,
                    "start_hidden": True,
                    "tray_icon_style": "ring",
                }
                self.write(payload)
                data = config.load()
                self.assertEqual(
                    data[key], config.DEFAULTS[key], f"{key} with {value!r}"
                )
                self.assertTrue(data["start_hidden"])
                self.assertEqual(data["tray_icon_style"], "ring")
                self.assertEqual(data["low_battery_threshold"], 15)

    def test_deeply_nested_json_cannot_crash_startup(self) -> None:
        path = config.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[" * 1100 + "0" + "]" * 1100, encoding="utf-8")
        self.assertEqual(config.load(), config.DEFAULTS)

    def test_atomic_save_uses_safe_permissions(self) -> None:
        self.assertTrue(config.save({"tray_icon_style": "hex", "live_refresh_seconds": 4}))
        mode = config.config_path().stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)
        self.assertEqual(config.config_dir().stat().st_mode & 0o777, 0o700)
        self.assertEqual(config.load()["live_refresh_seconds"], 4.0)
        self.assertFalse(any(p.name.startswith(".config-") for p in config.config_dir().iterdir()))

    def write_autostart(self, content: str) -> None:
        path = config.autostart_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def test_autostart_missing_file_is_disabled(self) -> None:
        self.assertFalse(config.is_autostart_enabled())

    def test_autostart_normal_file_is_enabled(self) -> None:
        self.write_autostart(config.AUTOSTART_CONTENT)
        self.assertTrue(config.is_autostart_enabled())

    def test_autostart_uses_the_running_launcher(self) -> None:
        with patch.dict(os.environ, {"APPIMAGE": "/tmp/My App.AppImage"}):
            self.assertIn(
                'Exec="/tmp/My App.AppImage" --tray',
                config.autostart_content(),
            )
        with patch.dict(os.environ, {"ATK_CONTROL_LAUNCHER": "/opt/atk/bin/atk-control"}):
            self.assertIn(
                "Exec=/opt/atk/bin/atk-control --tray",
                config.autostart_content(),
            )
        with patch.dict(os.environ, {"ATK_CONTROL_LAUNCHER": "/opt/100% ready/atk-control"}):
            self.assertIn(
                'Exec="/opt/100%% ready/atk-control" --tray',
                config.autostart_content(),
            )
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "user home"
            launcher = home / ".local" / "bin" / "atk-control"
            launcher.parent.mkdir(parents=True)
            launcher.write_text("#!/bin/sh\n", encoding="utf-8")
            with patch.dict(
                os.environ,
                {"HOME": str(home), "APPIMAGE": "", "ATK_CONTROL_LAUNCHER": ""},
            ), patch("atk_control.config.shutil.which", return_value=None):
                self.assertIn(
                    f'Exec="{launcher}" --tray',
                    config.autostart_content(),
                )

    def test_flatpak_cannot_write_a_host_autostart_entry(self) -> None:
        with patch.dict(os.environ, {"FLATPAK_ID": "io.github.atkcontrol.AtkControl"}):
            self.assertFalse(config.autostart_supported())
            self.assertFalse(config.set_autostart(True))
            self.assertFalse(config.is_autostart_enabled())
            self.assertFalse(config.autostart_path().exists())

    def test_autostart_uses_the_shared_flatpak_detection(self) -> None:
        with patch("atk_control.config.in_flatpak", return_value=True), patch.dict(
            os.environ, {"FLATPAK_ID": ""}
        ):
            self.assertFalse(config.autostart_supported())
        with patch("atk_control.config.in_flatpak", return_value=False):
            self.assertTrue(config.autostart_supported())

    def test_legacy_autostart_entry_is_migrated_without_touching_custom_files(self) -> None:
        self.write_autostart(config.AUTOSTART_CONTENT)
        with patch.dict(os.environ, {"APPIMAGE": "/tmp/My App.AppImage"}):
            self.assertTrue(config.migrate_autostart())
            self.assertIn(
                'Exec="/tmp/My App.AppImage" --tray',
                config.autostart_path().read_text(encoding="utf-8"),
            )
            self.assertFalse(config.migrate_autostart())
        custom = "[Desktop Entry]\nExec=/custom/launcher --tray\n"
        self.write_autostart(custom)
        with patch.dict(os.environ, {"APPIMAGE": "/tmp/My App.AppImage"}):
            self.assertFalse(config.migrate_autostart())
            self.assertEqual(
                config.autostart_path().read_text(encoding="utf-8"),
                custom,
            )

    def test_migration_skips_unreadable_text_and_custom_links(self) -> None:
        path = config.autostart_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xff")
        self.assertFalse(config.migrate_autostart())
        self.assertEqual(path.read_bytes(), b"\xff")
        custom = path.with_suffix(".custom")
        path.rename(custom)
        custom.write_text(config.AUTOSTART_CONTENT, encoding="utf-8")
        path.symlink_to(custom)
        self.assertFalse(config.migrate_autostart())
        self.assertTrue(path.is_symlink())

    def test_migration_preserves_private_permissions(self) -> None:
        self.write_autostart(config.AUTOSTART_CONTENT)
        path = config.autostart_path()
        path.chmod(0o600)
        with patch.dict(os.environ, {"APPIMAGE": "/opt/ATK.AppImage"}):
            self.assertTrue(config.migrate_autostart())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_autostart_disabled_by_desktop_entry_fields(self) -> None:
        self.write_autostart("[Desktop Entry]\nHidden=true\n")
        self.assertFalse(config.is_autostart_enabled())
        self.write_autostart(
            "[Desktop Entry]\nX-GNOME-Autostart-enabled=false\n"
        )
        self.assertFalse(config.is_autostart_enabled())
        self.write_autostart(
            "[Desktop Entry]\nHidden = true\n"
            "X-GNOME-Autostart-enabled = false\n"
        )
        self.assertFalse(config.is_autostart_enabled())
        self.write_autostart(
            "[Desktop Entry]\nHidden=false\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        self.assertTrue(config.is_autostart_enabled())

    def test_existing_directory_is_tightened(self) -> None:
        directory = config.config_dir()
        directory.mkdir(parents=True, exist_ok=True)
        os.chmod(directory, 0o755)
        self.assertTrue(config.save({}))
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)

    def test_read_only_config_directory_is_not_made_writable(self) -> None:
        directory = config.config_dir()
        directory.mkdir(parents=True, exist_ok=True)
        os.chmod(directory, 0o500)
        try:
            self.assertFalse(config.save({}))
            self.assertEqual(directory.stat().st_mode & 0o777, 0o500)
        finally:
            os.chmod(directory, 0o700)


if __name__ == "__main__":
    unittest.main()
