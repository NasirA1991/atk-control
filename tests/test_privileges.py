"""Security tests for installing the udev rule through pkexec."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from atk_control.privileges import RULE_PATH, udev_install_script

ROOT = Path(__file__).resolve().parents[1]
RULE_TEXT = (ROOT / "data" / "udev" / "71-atk-control.rules").read_text(
    encoding="utf-8"
)

try:
    from atk_control.ui import MainWindow
except (ImportError, ValueError):  # GTK/Adwaita not installed
    MainWindow = None


class UdevInstallScriptTests(unittest.TestCase):
    def test_default_script_does_not_use_a_user_temp_file(self) -> None:
        script = udev_install_script(RULE_TEXT)
        self.assertNotIn("/tmp", script)
        self.assertIn(RULE_PATH, script)
        self.assertIn("mktemp /etc/udev/rules.d/", script)
        self.assertIn("udevadm control --reload-rules", script)

    def test_script_installs_the_rule_byte_for_byte(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            target = base / "71-atk-control.rules"
            fake_bin = base / "bin"
            fake_bin.mkdir()
            udevadm = fake_bin / "udevadm"
            udevadm.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            udevadm.chmod(0o755)

            script = udev_install_script(RULE_TEXT, str(target))
            env = dict(os.environ)
            env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
            subprocess.run(["sh", "-c", script], env=env, check=True)

            self.assertEqual(target.read_text(encoding="utf-8"), RULE_TEXT)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
            self.assertEqual(
                list(base.glob(".71-atk-control.rules.*")),
                [],
                "the root temporary file should be renamed, not left behind",
            )


@unittest.skipIf(MainWindow is None, "GTK/Adwaita unavailable")
class PermissionFixUiTests(unittest.TestCase):
    def test_ui_passes_embedded_rule_not_a_temp_path(self) -> None:
        class Owner:
            _permission_fix_done = Mock()

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "71-atk-control.rules"
            source.write_text(RULE_TEXT, encoding="utf-8")
            with patch("atk_control.ui.subprocess.run") as run, \
                    patch("atk_control.ui.GLib.idle_add"):
                run.return_value = Mock(returncode=0, stderr="")
                MainWindow._run_permission_fix(Owner(), source)

            argv = run.call_args.args[0]
            self.assertEqual(argv[:3], ["pkexec", "sh", "-c"])
            self.assertEqual(argv[-1], "sh")
            self.assertNotIn("/tmp", " ".join(argv))
            self.assertEqual(argv[3], udev_install_script(RULE_TEXT))


if __name__ == "__main__":
    unittest.main()
