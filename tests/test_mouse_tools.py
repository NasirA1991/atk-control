"""Offline tests. No access to the desktop input stream."""
import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

from atk_control import config, mouse_tools
from atk_control.worker import DemoWorker


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.state = DemoWorker._demo_state()
        self.path = mouse_tools.snapshot_path(self.state, "one")

    def test_explicit_snapshot_is_independent_and_export_redacts_identifiers(self):
        self.assertIsNone(mouse_tools.load_snapshot(self.path, self.state))
        saved = mouse_tools.save_snapshot(self.path, self.state)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        changed = replace(self.state, dpi=800, dpi_y=800)
        self.assertEqual(saved, mouse_tools.load_snapshot(self.path, changed))
        exported = mouse_tools.export_text(self.state.model_name, saved)
        self.assertIn("1,600", exported)
        self.assertIn("8,000 Hz", exported)
        self.assertIn("Motion Sync", exported)
        self.assertNotIn(self.state.rf_id, self.path.read_text() + exported)
        self.assertNotEqual(self.path, mouse_tools.snapshot_path(changed, "two"))
        self.assertNotEqual(self.path, mouse_tools.snapshot_path(replace(changed, profile=1), "one"))

    def test_failed_replacement_leaves_the_previous_copy_readable(self):
        saved = mouse_tools.save_snapshot(self.path, self.state)
        with patch("atk_control.diagnostics.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                mouse_tools.save_snapshot(self.path, replace(self.state, motion_sync=False))
        self.assertEqual(saved, mouse_tools.load_snapshot(self.path, self.state))

    def test_missing_readings_cannot_replace_snapshot(self):
        mouse_tools.save_snapshot(self.path, self.state)
        before = self.path.read_bytes()
        for field in ({"telemetry_only": True}, {"profile": None}, {"receiver_online": False},
                      {"polling_observed": False}, {"stages_observed": False}):
            with self.assertRaises(ValueError):
                mouse_tools.save_snapshot(self.path, replace(self.state, **field))
        self.assertEqual(self.path.read_bytes(), before)
        self.path.write_bytes(b"{" * 70000)
        with self.assertRaises(ValueError):
            mouse_tools.load_snapshot(self.path, self.state)

    def test_verification_distinguishes_unknown_from_empty_battery(self):
        state = replace(self.state, stages_observed=False, polling_observed=False, battery=0)
        checks = dict(mouse_tools.verification(state))
        self.assertEqual(checks["Battery"], "0%")
        self.assertIsNone(checks["Polling setting"])
        self.assertIsNone(checks["DPI"])
        self.assertIsNone(checks["USB cable"])
        self.assertTrue(checks["Receiver"])

    def test_notification_preferences_default_off(self):
        prefs = config.sanitize({"profile_notifications": "yes", "dpi_notifications": 1})
        self.assertFalse(prefs["profile_notifications"])
        self.assertFalse(prefs["dpi_notifications"])
