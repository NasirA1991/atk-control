"""The public compatibility search must track the app's model tables."""
import unittest

from scripts.device_list import OUTPUT, render


class DeviceListTests(unittest.TestCase):
    def test_published_list_matches_models(self):
        self.assertEqual(
            OUTPUT.read_text(encoding="utf-8"), render(),
            "Run python3 scripts/device_list.py after changing model support.",
        )
