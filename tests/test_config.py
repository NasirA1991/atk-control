"""Preference loading, validation and atomic persistence."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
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
        self.assertGreaterEqual(data["full_refresh_seconds"], data["live_refresh_seconds"])
        self.assertTrue(data["start_hidden"])
        self.assertNotIn("x", data)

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


if __name__ == "__main__":
    unittest.main()
