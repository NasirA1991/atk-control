from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class UserInstallTests(unittest.TestCase):
    def test_desktop_entry_uses_the_absolute_user_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "user home"
            home.mkdir()
            env = os.environ.copy()
            env["HOME"] = str(home)
            env.pop("DESTDIR", None)

            subprocess.run(
                ["bash", str(ROOT / "install.sh"), "--user", "--skip-deps"],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )

            desktop = home / ".local/share/applications/io.github.atkcontrol.AtkControl.desktop"
            launcher = home / ".local/bin/atk-control"
            self.assertIn(f'Exec="{launcher}"', desktop.read_text(encoding="utf-8"))
            self.assertTrue(launcher.is_file())


class UninstallScriptTests(unittest.TestCase):
    def test_destdir_uninstall_leaves_autostart_alone(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            home = base / "home"
            destdir = base / "staging"
            autostart = home / ".config" / "autostart" / "atk-control.desktop"
            autostart.parent.mkdir(parents=True)
            autostart.write_text("[Desktop Entry]\n", encoding="utf-8")

            env = os.environ.copy()
            env["HOME"] = str(home)
            env["DESTDIR"] = str(destdir)
            env.pop("XDG_CONFIG_HOME", None)

            result = subprocess.run(
                ["bash", str(ROOT / "uninstall.sh")],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )

            self.assertTrue(autostart.is_file())
            self.assertIn("Autostart was not touched", result.stdout)


def _stub_bin(base: Path, manager: str) -> Path:
    """A PATH containing only what install.sh needs before the ownership guard."""
    bin_dir = base / "bin"
    bin_dir.mkdir()
    for tool in ("dirname", "head", "cut"):
        os.symlink(f"/usr/bin/{tool}", bin_dir / tool)
    (bin_dir / "id").write_text(
        "#!/bin/sh\n"
        'if [ "${1:-}" = "-u" ]; then echo 0; exit 0; fi\n'
        'exec /usr/bin/id "$@"\n',
        encoding="utf-8",
    )
    if manager == "pacman":
        (bin_dir / "pacman").write_text(
            '#!/bin/sh\n[ "$1" = "-Qqo" ] && { echo atk-control; exit 0; }\nexit 1\n',
            encoding="utf-8",
        )
    elif manager == "dpkg":
        (bin_dir / "dpkg").write_text(
            '#!/bin/sh\n[ "$1" = "-S" ] && { echo "atk-control: $2"; exit 0; }\nexit 1\n',
            encoding="utf-8",
        )
    elif manager == "rpm":
        (bin_dir / "rpm").write_text(
            '#!/bin/sh\n[ "$1" = "-qf" ] && { echo "atk-control-0.9.6-1.x86_64"; exit 0; }\nexit 1\n',
            encoding="utf-8",
        )
    else:
        raise AssertionError(manager)
    for path in bin_dir.iterdir():
        if not path.is_symlink():
            path.chmod(0o755)
    return bin_dir


class PackageOwnershipGuardTests(unittest.TestCase):
    def _run(self, script: str, manager: str, owned: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            home = base / "home"
            prefix = base / "prefix"
            home.mkdir()
            if owned == "share":
                (prefix / "share" / "atk-control").mkdir(parents=True)
            else:
                (prefix / "bin").mkdir(parents=True)
                (prefix / "bin" / "atk-control").write_text("", encoding="utf-8")
            stub_bin = _stub_bin(base, manager)
            env = os.environ.copy()
            env["HOME"] = str(home)
            env["PATH"] = str(stub_bin)
            env.pop("DESTDIR", None)
            env.pop("XDG_CONFIG_HOME", None)
            return subprocess.run(
                ["/bin/bash", str(ROOT / script), "--prefix", str(prefix)],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

    def test_install_refuses_each_package_manager_owned_path(self) -> None:
        for manager in ("pacman", "dpkg", "rpm"):
            with self.subTest(manager=manager):
                result = self._run("install.sh", manager, "share")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("owned by package", result.stderr)
                self.assertIn("--force", result.stderr)

    def test_uninstall_refuses_each_package_manager_owned_path(self) -> None:
        for manager in ("pacman", "dpkg", "rpm"):
            with self.subTest(manager=manager):
                result = self._run("uninstall.sh", manager, "bin")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("owned by package", result.stderr)
                self.assertIn("--force", result.stderr)


class VerifyDeviceScriptTests(unittest.TestCase):
    def _run_with_battery_status(self, battery_exit: int):
        with tempfile.TemporaryDirectory() as temp:
            stub = Path(temp) / "atkctl"
            stub.write_text(
                "#!/bin/sh\n"
                'case "${1:-}" in\n'
                '  scan) echo "/dev/null  373b:1040  receiver  Compx MAD 8K DONGLE  [read/write]  supported" ;;\n'
                '  status) echo "Mouse      : ATK MAD R +"; echo "Battery    : 100%" ;;\n'
                '  caps) echo "Model: MAD R +" ;;\n'
                f'  battery) echo "Battery: 100%"; exit {battery_exit} ;;\n'
                "  *) exit 1 ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            env = os.environ.copy()
            env["ATKCTL"] = str(stub)
            return subprocess.run(
                ["/bin/bash", str(ROOT / "scripts" / "verify-device.sh"), "--no-report"],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

    def test_battery_failure_marks_the_summary_as_failed(self) -> None:
        result = self._run_with_battery_status(1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("battery query failed", result.stdout)
        self.assertIn("result: attention needed", result.stdout)
        self.assertNotIn("result: OK", result.stdout)

    def test_successful_battery_query_allows_a_clean_summary(self) -> None:
        result = self._run_with_battery_status(0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("result: OK", result.stdout)


class GetShAurVersionTests(unittest.TestCase):
    def _run_aur(self, installed_version: str, requested: str):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            os_release = base / "os-release"
            os_release.write_text("ID=arch\nID_LIKE=arch\n", encoding="utf-8")
            stub_bin = base / "bin"
            stub_bin.mkdir()
            paru = stub_bin / "paru"
            paru.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            pacman = stub_bin / "pacman"
            pacman.write_text(
                "#!/bin/sh\n"
                'if [ "${1:-}" = "-Q" ] && [ "${2:-}" = "atk-control" ]; then\n'
                f'  echo "atk-control {installed_version}-1"\n'
                "  exit 0\n"
                "fi\n"
                "exit 1\n",
                encoding="utf-8",
            )
            paru.chmod(0o755)
            pacman.chmod(0o755)
            env = os.environ.copy()
            env["HOME"] = str(base / "home")
            env["XDG_STATE_HOME"] = str(base / "state")
            env["GET_SH_OS_RELEASE"] = str(os_release)
            env["PATH"] = f"{stub_bin}{os.pathsep}{env['PATH']}"
            result = subprocess.run(
                [
                    "/bin/bash", str(ROOT / "get.sh"),
                    "--version", requested, "--method", "aur", "--yes",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            state = base / "state" / "atk-control" / "get-sh.state"
            state_text = state.read_text(encoding="utf-8") if state.exists() else None
            return result, state_text

    def test_installed_aur_version_is_checked_before_state_is_recorded(self) -> None:
        result, state_text = self._run_aur("0.9.21", "0.9.22")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AUR package installed 0.9.21", result.stderr)
        self.assertIn("0.9.22 was requested", result.stderr)
        self.assertIsNone(state_text)

    def test_matching_aur_version_is_recorded(self) -> None:
        result, state_text = self._run_aur("0.9.22", "0.9.22")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(state_text)
        self.assertIn("VERSION=0.9.22", state_text)


class GetShReleaseTests(unittest.TestCase):
    """get.sh must install the latest published release, not a future one."""

    def test_older_published_release_is_planned(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            env = os.environ.copy()
            env["HOME"] = temp
            env["XDG_STATE_HOME"] = str(Path(temp) / "state")
            result = subprocess.run(
                [
                    "/bin/bash", str(ROOT / "get.sh"),
                    "--version", "0.9.5", "--method", "tarball",
                    "--user", "--dry-run", "--yes",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("version : 0.9.5", result.stdout)
            self.assertIn("method  : tarball", result.stdout)
            self.assertNotIn("older than the installer requires", result.stderr)

    def _make_legacy_release(self, base: Path, version: str) -> Path:
        release = base / "release"
        source = release / f"atk-control-{version}"
        (source / "data" / "udev").mkdir(parents=True)
        (source / "data" / "udev" / "71-atk-control.rules").write_text(
            'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="373b", MODE="0666"\n',
            encoding="utf-8",
        )
        # This mirrors a release before --udev-only existed: --help must not
        # advertise the helper the installer looks for.
        install = source / "install.sh"
        install.write_text(
            "#!/bin/sh\n"
            'if [ "${1:-}" = "--help" ]; then\n'
            '    echo "Usage: ./install.sh [--user] [--prefix PATH]"\n'
            "    exit 0\n"
            "fi\n"
            'if [ "${1:-}" = "--user" ]; then\n'
            '    mkdir -p "$HOME/.local/bin"\n'
            '    printf "#!/bin/sh\\n" > "$HOME/.local/bin/atkctl"\n'
            '    chmod 755 "$HOME/.local/bin/atkctl"\n'
            '    echo "Installed per-user"\n'
            "    exit 0\n"
            "fi\n"
            'echo "Installed system-wide"\n',
            encoding="utf-8",
        )
        uninstall = source / "uninstall.sh"
        uninstall.write_text(
            "#!/bin/sh\n"
            'if [ "${1:-}" = "--help" ]; then\n'
            '    echo "Usage: ./uninstall.sh [--user]"\n'
            "    exit 0\n"
            "fi\n"
            'if [ "${1:-}" = "--user" ]; then\n'
            '    rm -f "$HOME/.local/bin/atkctl"\n'
            '    echo "Removed per-user install"\n'
            "    exit 0\n"
            "fi\n"
            'echo "Removed system install"\n',
            encoding="utf-8",
        )
        install.chmod(0o755)
        uninstall.chmod(0o755)
        archive = release / f"atk-control-{version}.tar.gz"
        subprocess.run(
            [
                "tar", "-czf", str(archive),
                "-C", str(release), f"atk-control-{version}",
            ],
            check=True,
        )
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        (release / "SHA256SUMS").write_text(
            f"{digest}  atk-control-{version}.tar.gz\n",
            encoding="utf-8",
        )
        return release

    def test_legacy_tarball_installs_and_uninstalls_without_the_udev_helper(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            release = self._make_legacy_release(base, "0.9.5")
            bin_dir = base / "bin"
            bin_dir.mkdir()
            sudo_log = base / "sudo.log"
            sudo = bin_dir / "sudo"
            sudo.write_text(
                "#!/bin/sh\n"
                'printf "sudo %s\\n" "$*" >> "$SUDO_LOG"\n'
                "exit 0\n",
                encoding="utf-8",
            )
            sudo.chmod(0o755)

            env = os.environ.copy()
            env["HOME"] = str(base / "home")
            env["XDG_STATE_HOME"] = str(base / "state")
            env["GET_SH_BASE_URL"] = release.as_uri()
            env["SUDO_LOG"] = str(sudo_log)
            env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"

            install = subprocess.run(
                [
                    "/bin/bash", str(ROOT / "get.sh"),
                    "--version", "0.9.5", "--method", "tarball",
                    "--user", "--yes",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(install.returncode, 0, install.stderr)
            self.assertTrue((base / "home" / ".local" / "bin" / "atkctl").is_file())
            state = base / "state" / "atk-control" / "get-sh.state"
            self.assertTrue(state.is_file())
            self.assertIn("predates the udev helper", install.stderr)
            sudo_calls = sudo_log.read_text(encoding="utf-8")
            self.assertIn("install -Dm644", sudo_calls)
            self.assertIn("/etc/udev/rules.d/71-atk-control.rules", sudo_calls)

            uninstall = subprocess.run(
                ["/bin/bash", str(ROOT / "get.sh"), "--uninstall", "--yes"],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
            self.assertFalse((base / "home" / ".local" / "bin" / "atkctl").exists())
            self.assertFalse(state.exists())
            self.assertIn(
                "rm -f /etc/udev/rules.d/71-atk-control.rules",
                sudo_log.read_text(encoding="utf-8"),
            )


if __name__ == "__main__":
    unittest.main()
