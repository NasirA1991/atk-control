from __future__ import annotations

import copy
import unittest

from atk_control.game_preview import (
    PROFILE_SCOPE_NOTE,
    format_age,
    preview_rows,
    snapshot_from_state,
    snapshot_is_stale,
    summary_line,
    validate_snapshot,
)
from atk_control.state import Button, MouseState


def demo_state() -> MouseState:
    return MouseState(
        vendor_id=0x373B,
        product_id=0x1040,
        cid=2,
        mid=54,
        model_name="MAD R +",
        firmware="3.00",
        protocol="v1",
        via_receiver=True,
        receiver_pid=0x1040,
        profile=2,
        dpi=1600,
        dpi_y=1600,
        stages=[(400, 400), (800, 800), (1600, 1600), (3200, 3200)],
        active_stage=2,
        stage_count=4,
        stage_colors=["#4cd7d0", "#8ee36b", "#ff8a4c", "#ffd166"],
        polling_rate=8000,
        lod_code=1,
        lod_mm=1.0,
        debounce_ms=2,
        motion_sync=True,
        ripple_control=True,
        straight_line=False,
        angle_enabled=True,
        angle_degrees=-5.0,
        performance_mode=True,
        sensor_mode=1,
        led_mode=1,
        led_brightness=1,
        led_speed=1,
        sleep_seconds=300,
        buttons=[
            Button("Left", "Left click", action_id="left"),
            Button("Right", "Right click", action_id="right"),
            Button("Middle", "Middle click", action_id="middle"),
            Button("Back", "Back", action_id="back"),
            Button("Forward", "Forward", action_id="forward"),
            Button("DPI", "DPI cycle", action_id="dpi_cycle"),
        ],
    )


class SnapshotTests(unittest.TestCase):
    def test_snapshot_round_trip_is_strict(self) -> None:
        snapshot = snapshot_from_state(demo_state(), now=100.0)
        self.assertEqual(snapshot["profile"], 2)
        self.assertEqual(snapshot["captured_at"], 100.0)
        validated = validate_snapshot(snapshot, slot=2)
        self.assertEqual(validated, snapshot)

    def test_snapshot_has_no_device_identity_or_battery(self) -> None:
        snapshot = snapshot_from_state(demo_state(), now=100.0)
        self.assertNotIn("battery", snapshot)
        self.assertNotIn("rf_id", snapshot)
        self.assertNotIn("receiver_name", snapshot)
        self.assertNotIn("usb_bcd", snapshot)
        self.assertEqual(snapshot["receiver_pid"], 0x1040)

    def test_signature_mismatch_and_bad_values_are_rejected(self) -> None:
        snapshot = snapshot_from_state(demo_state(), now=100.0)
        broken = copy.deepcopy(snapshot)
        broken["values"]["dpi"] = 3200
        with self.assertRaises(ValueError):
            validate_snapshot(broken)
        broken = copy.deepcopy(snapshot)
        broken["values"]["buttons"] = "not a list"
        broken["signature"] = "0" * 64
        with self.assertRaises(ValueError):
            validate_snapshot(broken)
        broken = copy.deepcopy(snapshot)
        broken["values"]["sleep_seconds"] = -1
        broken["signature"] = "0" * 64
        with self.assertRaises(ValueError):
            validate_snapshot(broken)

    def test_capture_requires_valid_profile(self) -> None:
        state = demo_state()
        state.profile = None
        with self.assertRaises(ValueError):
            snapshot_from_state(state)

    def test_stale_reason_uses_firmware_and_receiver(self) -> None:
        snapshot = snapshot_from_state(demo_state(), now=100.0)
        state = demo_state()
        self.assertIsNone(snapshot_is_stale(snapshot, state))
        state.firmware = "3.01"
        self.assertIn("firmware", snapshot_is_stale(snapshot, state) or "")
        state = demo_state()
        state.receiver_pid = 0x1216
        self.assertIn("receiver", snapshot_is_stale(snapshot, state) or "")


class PreviewFormattingTests(unittest.TestCase):
    def test_rows_include_real_observed_values(self) -> None:
        snapshot = snapshot_from_state(demo_state(), now=100.0)
        rows = dict(preview_rows(snapshot["values"]))
        self.assertEqual(rows["DPI and report rate"], "1,600 DPI · 8,000 Hz")
        self.assertEqual(rows["Buttons"], "Standard assignments")
        self.assertEqual(rows["Sensor"], "Competitive · 1 mm lift-off · Performance mode")
        self.assertEqual(rows["Click response"], "2 ms debounce")
        self.assertIn("Motion Sync on", rows["Motion"])
        self.assertIn("Rotation -5°", rows["Motion"])
        self.assertIn("Steady · medium brightness · medium speed", rows["Power and lighting"])
        self.assertIn("Sleep 5 min", rows["Power and lighting"])

    def test_custom_button_action_is_visible(self) -> None:
        state = demo_state()
        state.buttons[3] = Button("Back", "Middle click", action_id="middle")
        snapshot = snapshot_from_state(state, now=100.0)
        rows = dict(preview_rows(snapshot["values"]))
        self.assertEqual(rows["Buttons"], "Back → Middle click")

    def test_missing_values_drop_rows_and_summary(self) -> None:
        self.assertEqual(preview_rows({}), [])
        self.assertEqual(summary_line({}), "—")
        self.assertEqual(summary_line({"dpi": 800, "polling_rate": 1000}), "800 DPI · 1,000 Hz")

    def test_age_formatting_is_bounded(self) -> None:
        self.assertEqual(format_age(100.0, now=130.0), "just now")
        self.assertEqual(format_age(100.0, now=160.0), "1 min ago")
        self.assertEqual(format_age(100.0, now=3700.0), "1 h ago")
        self.assertEqual(format_age(100.0, now=100 + 86400 * 2), "2 d ago")
        self.assertIn("shared across profiles", PROFILE_SCOPE_NOTE.lower())


if __name__ == "__main__":
    unittest.main()
