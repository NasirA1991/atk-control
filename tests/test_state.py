"""Shared support wording used by the window and CLI."""

from __future__ import annotations

import unittest

from atk_control.state import MouseState, read_only_reason


class ReadOnlyReasonTests(unittest.TestCase):
    def test_writable_states_have_no_read_only_reason(self) -> None:
        self.assertIsNone(read_only_reason(MouseState(support="verified")))
        self.assertIsNone(read_only_reason(MouseState(support="experimental")))

    def test_telemetry_only_states_explain_their_limited_support(self) -> None:
        reason = read_only_reason(
            MouseState(protocol="v2", read_only=True, telemetry_only=True)
        )
        self.assertIn("Battery-only support", reason or "")
        self.assertIn("not available", reason or "")

    def test_recognised_and_legacy_read_only_states_are_identified(self) -> None:
        for state in (
            MouseState(read_only=True, support="recognised"),
            MouseState(read_only=True, experimental=True),
        ):
            with self.subTest(state=state):
                reason = read_only_reason(state)
                self.assertIn("recognized", reason or "")
                self.assertIn("not verified yet", reason or "")

    def test_supported_but_locked_states_do_not_blame_the_database(self) -> None:
        experimental = read_only_reason(MouseState(read_only=True, support="experimental"))
        self.assertIn("recognized, but its settings are not verified", experimental or "")
        verified = read_only_reason(MouseState(read_only=True, support="verified"))
        self.assertIn("verified model is read-only", verified or "")
        self.assertNotIn("supported model database", verified or "")

    def test_unknown_read_only_states_name_the_missing_database_entry(self) -> None:
        reason = read_only_reason(MouseState(read_only=True, support="unknown"))
        self.assertIn("not in the supported model database", reason or "")


if __name__ == "__main__":
    unittest.main()
