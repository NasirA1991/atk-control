"""Test the design against the unmodified production resolver."""

import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from profile_view import preview_rows, sample  # noqa: E402


class ProjectionTests(unittest.TestCase):
    def test_link_and_model_change(self):
        mad = preview_rows(*sample(), 0)
        a9 = preview_rows(*sample(True), 0)
        self.assertEqual(mad["polling"], "4,000 Hz")
        self.assertEqual(a9["polling"], "1,000 Hz")
        for feature in ("lighting", "sensor_mode", "lift_off"):
            self.assertIn(feature, mad)
            self.assertNotIn(feature, a9)

    def test_permissions_never_expand(self):
        for a9 in (False, True):
            state, caps = sample(a9)
            for index in range(3):
                for key in preview_rows(state, caps, index):
                    self.assertTrue(state.can_write(key))
                    for level in ("read-only", "unavailable"):
                        changed = replace(
                            state, feature_access={**state.feature_access, key: level}
                        )
                        self.assertNotIn(key, preview_rows(changed, caps, index))

    def test_locked_or_stale(self):
        state, caps = sample()
        for changes in ({"read_only": True}, {"telemetry_only": True}, {"feature_access": {}}):
            self.assertEqual(preview_rows(replace(state, **changes), caps, 0), {})


if __name__ == "__main__":
    unittest.main()
