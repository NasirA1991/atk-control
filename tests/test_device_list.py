"""The public compatibility search must track the app's model tables."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import device_list
from scripts.device_list import OUTPUT, render


class DeviceListTests(unittest.TestCase):
    def test_published_list_matches_models(self):
        self.assertEqual(
            OUTPUT.read_text(encoding="utf-8"), render(),
            "Run python3 scripts/device_list.py after changing model support.",
        )

    def test_check_fails_without_rewriting_a_stale_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "devices.csv"
            path.write_text("stale\n", encoding="utf-8")
            stderr = io.StringIO()
            with patch.object(device_list, "OUTPUT", path), patch("sys.stderr", stderr):
                self.assertEqual(device_list.main(["--check"]), 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "stale\n")
            self.assertIn("out of date", stderr.getvalue())

    def test_check_accepts_the_current_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "devices.csv"
            path.write_text(render(), encoding="utf-8")
            with patch.object(device_list, "OUTPUT", path):
                self.assertEqual(device_list.main(["--check"]), 0)
