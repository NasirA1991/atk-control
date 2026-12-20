from __future__ import annotations

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class GameModePrivateBusTests(unittest.TestCase):
    def test_observer_tracks_a_private_fake_portal(self) -> None:
        dbus_run_session = shutil.which("dbus-run-session")
        if dbus_run_session is None:
            self.skipTest("dbus-run-session is not installed")
        helper = Path(__file__).with_name("game_mode_private_helper.py")
        result = subprocess.run(
            [dbus_run_session, "--", sys.executable, str(helper)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(
            result.returncode,
            0,
            "private GameMode observer check failed\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        # The sequence covers an absent portal, a version-4 portal,
        # Active transitions, a too-old version, owner loss and owner return.
        self.assertIn("observed unavailable v=None", result.stdout)
        self.assertIn("observed inactive v=4", result.stdout)
        self.assertIn("observed active v=4", result.stdout)
        self.assertIn("observed unavailable v=3", result.stdout)
        self.assertIn("The GameMode portal lost its owner", result.stdout)


if __name__ == "__main__":
    unittest.main()
