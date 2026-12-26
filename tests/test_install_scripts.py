from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from atk_control import config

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
            self.assertIn(
                f'ATK_CONTROL_LAUNCHER="{launcher}"',
                launcher.read_text(encoding="utf-8"),
            )
            self.assertTrue(launcher.is_file())

    def test_launchers_preserve_literal_home_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "user $cash & 100%"
            home.mkdir()
            env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
            for name in ("DESTDIR", "PYTHONPATH"):
                env.pop(name, None)
            subprocess.run(
                ["bash", str(ROOT / "install.sh"), "--user", "--skip-deps"],
                env=env, capture_output=True, check=True,
            )
            for name, arg in (("atkctl", "version"), ("atk-control", "--version")):
                with self.subTest(name=name):
                    subprocess.run(
                        [str(home / ".local/bin" / name), arg], cwd=temp,
                        env=env, capture_output=True, check=True,
                    )

    def test_packaged_launchers_use_only_their_own_application_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env = dict(os.environ, APPDIR=tmp, PYTHONPATH=tmp)
            (base / "atk_control").mkdir()
            (base / "atk_control/__init__.py").write_text("raise ImportError('wrong package')")
            (base / "pathlib.py").write_text("raise ImportError('wrong module')")
            for package, prefix, launchers in (
                ("appimage", "usr", ("AppRun", "atkctl")),
                ("flatpak", "app", ("atk-control.sh", "atkctl")),
            ):
                folder = ROOT / "packaging" / package
                target = base / prefix / "share/atk-control"
                target.mkdir(parents=True)
                (target / "atk_control").symlink_to(ROOT / "atk_control")
                for script in folder.glob("*.py"):
                    (target / script.name).write_bytes(script.read_bytes())
                for name in launchers:
                    wrapper = (folder / name).read_text().replace("/app/", f"{base}/app/")
                    args = [[], ["atkctl"]] if name == "AppRun" else [[]]
                    for extra in args:
                        with self.subTest(package=package, launcher=name, args=extra):
                            result = subprocess.run(
                                ["sh", "-c", wrapper, name, *extra, "--version"],
                                env=env, cwd=base, capture_output=True, text=True,
                            )
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertIn(config.VERSION, result.stdout)

    def test_installer_python_calls_use_isolated_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            home = base / "home"
            home.mkdir()
            bin_dir = base / "bin"
            bin_dir.mkdir()
            log = base / "python.log"
            wrapper = bin_dir / "python3"
            wrapper.write_text(
                "#!/bin/sh\n"
                'printf "%s\\n" "$*" >> "$ATK_TEST_PYTHON_LOG"\n'
                'if [ "${1:-}" != "-I" ]; then\n'
                "    echo 'python3 was not isolated' >&2\n"
                "    exit 1\n"
                "fi\n"
                'if [ "${2:-}" = "-c" ]; then exit 0; fi\n'
                'exec "$ATK_TEST_REAL_PYTHON" "$@"\n',
                encoding="utf-8",
            )
            wrapper.chmod(0o755)
            env = os.environ.copy()
            env["HOME"] = str(home)
            env["XDG_CONFIG_HOME"] = str(home / ".config")
            env["PATH"] = f"{bin_dir}:{env['PATH']}"
            env["ATK_TEST_PYTHON_LOG"] = str(log)
            env["ATK_TEST_REAL_PYTHON"] = sys.executable
            env.pop("DESTDIR", None)
            env.pop("PYTHONPATH", None)
            result = subprocess.run(
                ["bash", str(ROOT / "install.sh"), "--user"],
                cwd=ROOT, env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(sum(call.startswith("-I -c ") for call in calls), 2, calls)
            self.assertEqual(sum(call.startswith("-I - ") for call in calls), 1, calls)
            self.assertTrue(all(call.startswith("-I ") for call in calls), calls)

    def test_installer_desktop_helper_ignores_working_directory_modules(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            home = base / "home"
            home.mkdir()
            workdir = base / "untrusted"
            workdir.mkdir()
            marker = base / "imported"
            (workdir / "pathlib.py").write_text(
                f"open({str(marker)!r}, 'w').write('executed')\n"
                "raise RuntimeError('untrusted pathlib imported')\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["HOME"] = str(home)
            env["XDG_CONFIG_HOME"] = str(home / ".config")
            env.pop("DESTDIR", None)
            env.pop("PYTHONPATH", None)
            result = subprocess.run(
                ["bash", str(ROOT / "install.sh"), "--user", "--skip-deps"],
                cwd=workdir, env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(marker.exists())
            desktop = (
                home / ".local/share/applications/"
                "io.github.atkcontrol.AtkControl.desktop"
            )
            self.assertIn('Exec="', desktop.read_text(encoding="utf-8"))

    def test_installed_launchers_ignore_untrusted_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            home = base / "home"
            home.mkdir()
            env = os.environ.copy()
            env["HOME"] = str(home)
            env["XDG_CONFIG_HOME"] = str(home / ".config")
            for name in ("DESTDIR", "PYTHONPATH"):
                env.pop(name, None)
            subprocess.run(
                ["bash", str(ROOT / "install.sh"), "--user", "--skip-deps"],
                cwd=ROOT, env=env, capture_output=True, text=True, check=True,
            )
            untrusted = base / "untrusted"
            (untrusted / "atk_control").mkdir(parents=True)
            marker = base / "imported"
            body = (
                f"open({str(marker)!r}, 'w').write('executed')\n"
                "raise RuntimeError('untrusted module imported')\n"
            )
            (untrusted / "atk_control" / "__init__.py").write_text(
                body, encoding="utf-8"
            )
            (untrusted / "pathlib.py").write_text(body, encoding="utf-8")
            env["PYTHONPATH"] = str(untrusted)
            bin_dir = home / ".local/bin"
            for name, args, expected in (
                ("atkctl", ["version"], f"atkctl {config.VERSION}"),
                ("atk-control", ["--version"], f"atk-control {config.VERSION}"),
            ):
                with self.subTest(name=name):
                    result = subprocess.run(
                        [str(bin_dir / name), *args],
                        cwd=untrusted,
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(expected, result.stdout)
                    self.assertFalse(marker.exists())
            result = subprocess.run(
                [str(bin_dir / "atkctl"), "dpi", "--stage", "0", "800"],
                cwd=untrusted,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("--stage is 1-based", result.stderr)
            self.assertFalse(marker.exists())

    def test_staged_system_install_contains_runtime_modules_and_integration_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "home"
            home.mkdir()
            destdir = Path(temp) / "staging"
            env = os.environ.copy()
            env["HOME"] = str(home)
            env["DESTDIR"] = str(destdir)
            env["XDG_CONFIG_HOME"] = str(home / ".config")

            subprocess.run(
                ["bash", str(ROOT / "install.sh")],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )

            installed = destdir / "usr" / "share" / "atk-control"
            for name in (
                "capabilities.py",
                "game_detection.py",
                "game_steam_log.py",
                "hub_data.py",
                "tray_icons.py",
            ):
                self.assertTrue((installed / "atk_control" / name).is_file(), name)
            self.assertTrue((installed / "data" / "udev" / "71-atk-control.rules").is_file())
            self.assertTrue(
                (destdir / "usr" / "lib" / "udev" / "rules.d" / "71-atk-control.rules").is_file()
            )
            self.assertTrue((destdir / "usr" / "share" / "licenses" / "atk-control" / "LICENSE").is_file())
            self.assertTrue(
                (destdir / "usr" / "share" / "icons" / "hicolor" / "16x16" / "apps" / "atk-control.png").is_file()
            )
            self.assertTrue(
                (destdir / "usr" / "share" / "applications" / "io.github.atkcontrol.AtkControl.desktop").is_file()
            )
            self.assertTrue(
                (destdir / "usr" / "share" / "metainfo" / "io.github.atkcontrol.AtkControl.metainfo.xml").is_file()
            )
            launcher = destdir / "usr" / "bin" / "atk-control"
            self.assertIn(
                'ATK_CONTROL_LAUNCHER="/usr/bin/atk-control"',
                launcher.read_text(encoding="utf-8"),
            )
            self.assertFalse(
                any(path.name == "__pycache__" for path in installed.rglob("__pycache__"))
            )

    def test_flatpak_runtime_version_matches_the_installer_and_workflows(self) -> None:
        manifest = (
            ROOT / "packaging/flatpak/io.github.atkcontrol.AtkControl.yml"
        ).read_text(encoding="utf-8")
        match = re.search(r"^runtime-version:\s*'([^']+)'", manifest, re.MULTILINE)
        self.assertIsNotNone(match)
        runtime = match.group(1)
        for path in (
            "get.sh",
            ".github/workflows/release.yml",
            ".github/workflows/flatpak.yml",
        ):
            text = (ROOT / path).read_text(encoding="utf-8")
            self.assertIn(f"org.gnome.Platform//{runtime}", text, path)
        for path in (
            ".github/workflows/release.yml",
            ".github/workflows/flatpak.yml",
        ):
            text = (ROOT / path).read_text(encoding="utf-8")
            self.assertIn(f"org.gnome.Sdk//{runtime}", text, path)

    def test_flatpak_manifest_installs_the_full_package_and_required_permissions(self) -> None:
        manifest = (
            ROOT / "packaging/flatpak/io.github.atkcontrol.AtkControl.yml"
        ).read_text(encoding="utf-8")
        for needed in (
            "  - --device=all",
            "  - --talk-name=org.kde.StatusNotifierWatcher",
            "  - --own-name=io.github.atkcontrol.AtkControl.StatusNotifierItem",
            "cp -r atk_control data /app/share/atk-control/",
            "packaging/flatpak/atk-control.sh /app/bin/atk-control",
            "packaging/flatpak/atkctl /app/bin/atkctl",
            "packaging/flatpak/launcher.py /app/share/atk-control/launcher.py",
            "data/applications/io.github.atkcontrol.AtkControl.desktop",
            "data/metainfo/io.github.atkcontrol.AtkControl.metainfo.xml",
            "LICENSE /app/share/licenses/atk-control/LICENSE",
            "type: dir",
            "path: ../..",
        ):
            self.assertIn(needed, manifest)
        for workflow in (
            ".github/workflows/flatpak.yml",
            ".github/workflows/release.yml",
        ):
            text = (ROOT / workflow).read_text(encoding="utf-8")
            self.assertIn(
                "sudo apt-get install -y flatpak flatpak-builder appstream desktop-file-utils",
                text,
                workflow,
            )

    def test_staged_custom_prefix_desktop_uses_the_runtime_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            destdir = Path(temp) / "staging"
            env = os.environ.copy()
            env["HOME"] = str(Path(temp) / "home")
            env["DESTDIR"] = str(destdir)
            subprocess.run(
                ["bash", str(ROOT / "install.sh"), "--prefix", "/opt/atk"],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            desktop = destdir / "opt" / "atk" / "share" / "applications" / \
                "io.github.atkcontrol.AtkControl.desktop"
            launcher = destdir / "opt" / "atk" / "bin" / "atk-control"
            self.assertIn('Exec="/opt/atk/bin/atk-control"', desktop.read_text(encoding="utf-8"))
            self.assertIn(
                'ATK_CONTROL_LAUNCHER="/opt/atk/bin/atk-control"',
                launcher.read_text(encoding="utf-8"),
            )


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
    def _run_aur(self, installed_version: str, requested: str,
                 aur_version: str | None = None):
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
            curl = stub_bin / "curl"
            available = requested if aur_version is None else aur_version
            curl.write_text(
                "#!/bin/sh\n"
                f"printf '%s\\n' '{{\"resultcount\":1,\"results\":[{{\"Name\":\"atk-control\",\"Version\":\"{available}-1\"}}]}}'\n",
                encoding="utf-8",
            )
            curl.chmod(0o755)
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

    def test_aur_preflight_rejects_a_different_available_version(self) -> None:
        result, state_text = self._run_aur("0.9.21", "0.9.22", aur_version="0.9.21")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AUR package is 0.9.21", result.stderr)
        self.assertIsNone(state_text)

    def test_matching_aur_version_is_recorded(self) -> None:
        result, state_text = self._run_aur("0.9.22", "0.9.22")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(state_text)
        self.assertIn("VERSION=0.9.22", state_text)


class GetShReleaseTests(unittest.TestCase):
    """get.sh must install the latest published release, not a future one."""

    def test_system_tarball_runs_the_source_installer_with_sudo(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            release = self._make_legacy_release(base, "0.9.22")
            bin_dir = base / "bin"
            bin_dir.mkdir()
            sudo_log = base / "sudo.log"
            sudo = bin_dir / "sudo"
            sudo.write_text(
                "#!/bin/sh\n"
                'printf "sudo %s\\n" "$*" >> "$SUDO_LOG"\n'
                "ATK_TEST_ROOT=1 exec \"$@\"\n",
                encoding="utf-8",
            )
            sudo.chmod(0o755)

            env = os.environ.copy()
            env["HOME"] = str(base / "home")
            env["XDG_STATE_HOME"] = str(base / "state")
            env["GET_SH_BASE_URL"] = release.as_uri()
            env["SUDO_LOG"] = str(sudo_log)
            env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"

            result = subprocess.run(
                [
                    "/bin/bash", str(ROOT / "get.sh"),
                    "--version", "0.9.22", "--method", "tarball", "--yes",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Installed system-wide", result.stdout)
            self.assertIn("sudo ", sudo_log.read_text(encoding="utf-8"))
            self.assertIn("install.sh", sudo_log.read_text(encoding="utf-8"))
            state = base / "state/atk-control/get-sh.state"
            self.assertIn("METHOD=tarball", state.read_text(encoding="utf-8"))
            self.assertIn("SCOPE=system", state.read_text(encoding="utf-8"))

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

    def test_flatpak_uninstall_preserves_shared_rule_without_sudo(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            state = base / "state/atk-control/get-sh.state"
            state.parent.mkdir(parents=True)
            state.write_text("METHOD=flatpak\nVERSION=0.9.22\nSCOPE=user\n", encoding="utf-8")
            for name, body in (("flatpak", 'echo "$*"'), ("sudo", "exit 1")):
                tool = base / name
                tool.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
                tool.chmod(0o755)
            env = dict(os.environ, HOME=temp, XDG_STATE_HOME=str(base / "state"),
                       PATH=temp + os.pathsep + os.environ["PATH"])
            result = subprocess.run(
                ["bash", str(ROOT / "get.sh"), "--uninstall", "--yes"],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertIn("uninstall --user -y io.github.atkcontrol.AtkControl", result.stdout)
            self.assertIn("--udev-only", result.stderr)
            self.assertFalse(state.exists())

    def test_flatpak_plan_reports_the_user_scope(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            bin_dir = Path(temp) / "bin"
            bin_dir.mkdir()
            for tool in ("sudo", "curl", "tar", "sha256sum"):
                stub = bin_dir / tool
                stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                stub.chmod(0o755)
            env = os.environ.copy()
            env["HOME"] = temp
            env["XDG_STATE_HOME"] = str(Path(temp) / "state")
            env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
            result = subprocess.run(
                [
                    "/bin/bash", str(ROOT / "get.sh"),
                    "--version", "0.9.22", "--method", "flatpak",
                    "--dry-run", "--yes",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("scope   : user (Flatpak)", result.stdout)
            self.assertFalse((Path(temp) / "state" / "atk-control" / "get-sh.state").exists())

    def test_failed_host_udev_step_keeps_install_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            release = self._make_legacy_release(base, "0.9.5")
            bin_dir = base / "bin"
            bin_dir.mkdir()
            sudo = bin_dir / "sudo"
            sudo.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            sudo.chmod(0o755)
            env = os.environ.copy()
            env["HOME"] = str(base / "home")
            env["XDG_STATE_HOME"] = str(base / "state")
            env["GET_SH_BASE_URL"] = release.as_uri()
            env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
            result = subprocess.run(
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
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((base / "home" / ".local" / "bin" / "atkctl").is_file())
            self.assertTrue((base / "state" / "atk-control" / "get-sh.state").is_file())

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
            'if [ "${ATK_TEST_ROOT:-}" != "1" ]; then\n'
            '    echo "install.sh: a system install needs root" >&2\n'
            "    exit 1\n"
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
            self.assertEqual(sudo_log.read_text(encoding="utf-8"), sudo_calls)
            self.assertIn("--udev-only", uninstall.stderr)


if __name__ == "__main__":
    unittest.main()
