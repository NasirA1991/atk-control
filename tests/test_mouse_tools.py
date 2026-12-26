"""Offline tests. No access to the desktop input stream."""
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from atk_control import config, mouse_tools
from atk_control.input_tests import _ANGLE, _DPI, _EVENT, _RATE, Motion, _mouse_node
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


class MotionTests(unittest.TestCase):
    def test_rate_counts_moving_packets_only(self):
        motion = Motion()
        for i in range(1001):
            for kind, code, value in ((2, 0, 1), (2, 1, 1), (0, 0, 0), (0, 0, 0)):
                motion.feed(_EVENT.pack(i // 1000, i % 1000 * 1000, kind, code, value))
        self.assertIn("1,000 Hz", motion.result(_RATE, None))
        with self.assertRaises(ValueError):
            motion.feed(_EVENT.pack(1, 0, 0, 3, 0))

    def test_motion_stroke(self):
        motion = Motion()
        motion.feed(_EVENT.pack(1, 0, 2, 0, 3150) + _EVENT.pack(1, 0, 2, 1, -110) +
                    _EVENT.pack(1, 0, 0, 0, 0))
        self.assertIn("800", motion.result(_DPI, (800, 800)))
        self.assertIn("2.0° up", motion.result(_ANGLE, (800, 800)))
        self.assertIn("equal", motion.result(_ANGLE, (800, 1600)))

    def test_mouse_selection_rejects_ambiguous_devices(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            usb = root / "usb"
            (usb / "hid").mkdir(parents=True)
            for name in ("idVendor", "idProduct"):
                (usb / name).touch()
            hid = root / "hidraw/hidraw2"
            hid.mkdir(parents=True)
            (hid / "device").symlink_to(usb / "hid")
            for i in range(2):
                node = root / "input" / f"event{i}"
                node.mkdir(parents=True)
                device = usb / f"input{i}"
                (device / f"mouse{i}").mkdir(parents=True)
                (node / "device").symlink_to(device)
                if not i:
                    self.assertEqual(_mouse_node("/dev/hidraw2", root), node)
            with self.assertRaises(ValueError):
                _mouse_node("/dev/hidraw2", root)
