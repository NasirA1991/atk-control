"""Tests for the pure window redraw signature."""

from __future__ import annotations

import unittest

from atk_control.state import Button, MouseState
from atk_control.view_state import (
    FORCE_STATE_REFRESH,
    state_needs_redraw,
    state_signature,
)


class ViewStateTests(unittest.TestCase):
    def test_stage_color_change_changes_signature(self) -> None:
        first = MouseState(stage_colors=["#ff0000", "#00ff00"])
        second = MouseState(stage_colors=["#0000ff", "#00ff00"])
        self.assertNotEqual(state_signature(first), state_signature(second))

    def test_support_change_changes_signature(self) -> None:
        self.assertNotEqual(
            state_signature(MouseState(support="experimental")),
            state_signature(MouseState(support="verified")),
        )

    def test_experimental_readback_changes_trigger_redraw(self) -> None:
        first = MouseState(wheel_guard_ms=None, dpi_toggle_enabled=None)
        second = MouseState(wheel_guard_ms=0, dpi_toggle_enabled=False)
        self.assertNotEqual(state_signature(first), state_signature(second))

    def test_range_switch_changes_trigger_redraw(self) -> None:
        self.assertNotEqual(
            state_signature(MouseState(ultra_long_range=False)),
            state_signature(MouseState(ultra_long_range=True)),
        )

    def test_access_reason_change_updates_tooltips(self) -> None:
        first = MouseState(feature_access={"angle": "read-only"},
                           feature_reasons={"angle": "firmware below minimum"})
        second = MouseState(feature_access={"angle": "read-only"},
                            feature_reasons={"angle": "unknown firmware"})
        self.assertNotEqual(state_signature(first), state_signature(second))

    def test_volatile_telemetry_does_not_trigger_redraw(self) -> None:
        first = MouseState(battery=80, receiver_online=True, rf_id="AA BB CC")
        second = MouseState(battery=80, receiver_online=False, rf_id="DD EE FF", voltage_mv=3999)
        self.assertEqual(state_signature(first), state_signature(second))

    def test_connection_identity_text_changes_trigger_redraw(self) -> None:
        baseline = MouseState()
        for change in (
            {"usb_name": "MAD 8K Dongle"},
            {"via_receiver": True},
            {"identity_issue": "status 0, target 2"},
        ):
            with self.subTest(change=change):
                self.assertNotEqual(
                    state_signature(baseline),
                    state_signature(MouseState(**change)),
                )

    def test_unreadable_button_change_triggers_redraw(self) -> None:
        readable = MouseState(buttons=[Button("Left", "left", readable=True)])
        unreadable = MouseState(buttons=[Button("Left", "left", readable=False)])
        self.assertNotEqual(state_signature(readable), state_signature(unreadable))

    def test_forced_recovery_redraws_an_unchanged_signature(self) -> None:
        signature = state_signature(MouseState(motion_sync=True))
        self.assertTrue(
            state_needs_redraw(signature, signature, {FORCE_STATE_REFRESH})
        )
        self.assertFalse(state_needs_redraw(signature, signature, set()))
        self.assertTrue(state_needs_redraw(signature, None, set()))


if __name__ == "__main__":
    unittest.main()
