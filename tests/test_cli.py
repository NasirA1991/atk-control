"""Headless CLI tests that do not require a physical mouse."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from atk_control import cli, devices
from atk_control.protocol import DeviceInfo, DeviceNotFound, ProtocolError
from atk_control.state import MouseState


class _FakeController:
    path = "/dev/null"
    state = MouseState(model_name="MAD R", cid=2, mid=54)
    caps = devices.default_capabilities()

    def read_full(self):
        return self.state

    def read_live(self):
        return self.state

    def close(self):
        pass


class _StageRecordingController:
    path = "/dev/null"
    state = MouseState(model_name="MAD R", cid=2, mid=54, active_stage=1)
    caps = devices.default_capabilities()

    def __init__(self) -> None:
        self.stage = None

    def read_full(self):
        return self.state

    def close(self):
        pass

    def set_stage_dpi(self, index, x, y=None):
        self.stage = index
        return (x, x)


class DpiStageTests(unittest.TestCase):
    def test_first_stage_is_one_based(self) -> None:
        ctl = _StageRecordingController()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["dpi", "800", "--stage", "1"]), 0)
        self.assertEqual(ctl.stage, 0)

    def test_stage_zero_is_rejected_instead_of_editing_the_active_stage(self) -> None:
        ctl = _StageRecordingController()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stderr(io.StringIO()):
                with contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        cli.main(["dpi", "800", "--stage", "0"])
        self.assertNotEqual(caught.exception.code, 0)
        self.assertIsNone(ctl.stage)

    def test_omitted_stage_edits_the_active_one(self) -> None:
        ctl = _StageRecordingController()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["dpi", "800"]), 0)
        self.assertEqual(ctl.stage, ctl.state.active_stage)


class _ButtonRecordingController(_FakeController):
    def __init__(self) -> None:
        self.calls: list[tuple[int, str, bool]] = []

    def set_button_action(self, index, action, force=False):
        self.calls.append((index, action, force))
        return action


class ButtonCommandTests(unittest.TestCase):
    def _run(self, argv):
        ctl = _ButtonRecordingController()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(argv), 0)
        return ctl

    def test_button_does_not_force_by_default(self) -> None:
        ctl = self._run(["button", "1", "disabled"])
        self.assertEqual(ctl.calls, [(0, "disabled", False)])

    def test_button_force_flag_is_passed_through(self) -> None:
        ctl = self._run(["button", "1", "disabled", "--force"])
        self.assertEqual(ctl.calls, [(0, "disabled", True)])


class CliTests(unittest.TestCase):
    def test_version_command(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["version"]), 0)
        self.assertTrue(out.getvalue().startswith("atkctl "))

    def test_help_exits_cleanly(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
            cli.main(["--help"])
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("status", out.getvalue())

    def test_battery_reports_level_and_voltage(self) -> None:
        ctl = _FakeController()
        ctl.state = MouseState(
            model_name="MAD R", battery=76, charging=False,
            voltage_mv=3980, polling_rate=8000,
        )
        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["battery"]), 0)
        self.assertIn("Battery: 76%", out.getvalue())
        self.assertIn("3980 mV", out.getvalue())

    def test_battery_json_and_watch(self) -> None:
        ctl = _FakeController()
        ctl.state = MouseState(
            model_name="MAD R", battery=76, charging=True,
            voltage_mv=3980, polling_rate=8000,
        )
        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["battery", "--json"]), 0)
        self.assertEqual(
            json.loads(out.getvalue()),
            {
                "model": "MAD R",
                "battery": 76,
                "charging": True,
                "voltage_mv": 3980,
                "polling_rate": 8000,
            },
        )

        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=ctl), \
                patch("atk_control.cli.time.sleep") as sleep:
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    cli.main(["watch", "--count", "2", "--interval", "0.2"]), 0
                )
        lines = [line for line in out.getvalue().splitlines() if line]
        self.assertEqual(len(lines), 2)
        self.assertIn("76%+", lines[0])
        sleep.assert_called_once_with(0.2)

    def test_watch_rejects_invalid_interval(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                cli.main(["watch", "--interval", "0"])
        self.assertEqual(caught.exception.code, 2)

    def test_caps_uses_discovered_controller(self) -> None:
        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=_FakeController()):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["caps"]), 0)
        self.assertIn("Model:", out.getvalue())

    def test_scan_without_devices_is_a_clean_failure(self) -> None:
        out = io.StringIO()
        with patch("atk_control.cli.discover", return_value=[]):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["scan"]), 1)
        self.assertIn("No supported ATK/VXE", out.getvalue())

    def test_removed_long_range_command_is_rejected(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                cli.main(["long-range", "on"])
        self.assertEqual(caught.exception.code, 2)


    def test_scan_all_reports_unsupported_interface(self) -> None:
        info = DeviceInfo(
            "/dev/hidraw-a9", 0x373B, 0x1216, "ATK A9 Plus 2.0",
            supported=False,
            unsupported_reason="vendor usage page 0xff05 instead of 0xff02",
        )
        out = io.StringIO()
        with patch("atk_control.cli.discover_all", return_value=[info]):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["scan", "--all"]), 0)
        self.assertIn("unsupported", out.getvalue())
        self.assertIn("0xff05", out.getvalue())

    def test_report_falls_back_without_supported_device(self) -> None:
        out = io.StringIO()
        with patch("atk_control.cli._open", side_effect=DeviceNotFound("no device")), \
                patch("atk_control.cli.discover_all", return_value=[]):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["report"]), 0)
        self.assertIn("# ATK Control discovery report", out.getvalue())

    def test_support_falls_back_and_writes_discovery_report(self) -> None:
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "discovery.md"
            with patch("atk_control.cli._open", side_effect=DeviceNotFound("no device")), \
                    patch("atk_control.cli.discover_all", return_value=[]):
                with contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["support", "-o", str(target)]), 0)
            self.assertTrue(target.exists())
            self.assertIn("# ATK Control discovery report", target.read_text())
        self.assertIn("Discovery report saved", out.getvalue())


    def test_read_only_wrapper_rejects_writes(self) -> None:
        inner = _FakeController()
        inner.read_only = True
        inner.set_polling = lambda hertz: hertz
        wrapped = cli._PersistingController(inner)
        with self.assertRaises(ProtocolError):
            wrapped.set_polling(1000)

    def test_status_labels_experimental_model(self) -> None:
        ctl = _FakeController()
        ctl.state = MouseState(
            model_name="ATK F1 Pro", experimental=True, read_only=True,
            cid=2, mid=36, polling_rate=1000,
        )
        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["status"]), 0)
        self.assertIn("recognised / read-only", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class _V2Stub:
    path = "/dev/hidraw-a9"
    state = MouseState(
        model_name="ATK Dragonfly A9 Pro Max 2.0", brand="ATK",
        cid=2, mid=1, sensor="PAW3395Ultra", firmware="1.03",
        dpi=1600, dpi_y=1600, stage_count=4, active_stage=0,
        polling_rate=1000, profile=1, battery=71,
        protocol="v2", read_only=False, telemetry_only=False,
    )
    caps = devices.default_capabilities()

    def read_full(self):
        return self.state

    def read_live(self):
        return self.state

    def set_polling(self, hertz):
        self.state.polling_rate = hertz
        return hertz

    def set_profile(self, profile):
        self.state.profile = profile
        return profile

    def close(self):
        pass


class V2CliTests(unittest.TestCase):
    def test_status_reports_full_settings(self) -> None:
        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=_V2Stub()):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["status"]), 0)
        text = out.getvalue()
        self.assertIn("A9 Pro Max 2.0", text)
        self.assertIn("71%", text)
        self.assertIn("DPI        : 1600 x 1600", text)
        self.assertIn("Polling    : 1000 Hz", text)
        self.assertNotIn("not available", text)

    def test_write_is_allowed_for_known_v2(self) -> None:
        ctl = _V2Stub()
        with patch("atk_control.cli._open", return_value=ctl):
            self.assertEqual(cli.main(["polling", "8000"]), 0)
        self.assertEqual(ctl.state.polling_rate, 8000)

    def test_status_shows_unmapped_lift_off_level_and_receiver_firmware(self) -> None:
        ctl = _V2Stub()
        ctl.state = MouseState(
            model_name="ATK Dragonfly A9 Pro Max 2.0", brand="ATK",
            cid=2, mid=14, sensor="PAW3950Ultra",
            firmware="1.0.14", dongle_firmware="1.0.19",
            dpi=800, dpi_y=800, stage_count=4, active_stage=1,
            polling_rate=1000, battery=79, lod_code=6, lod_mm=None,
            protocol="v2", read_only=False, telemetry_only=False,
            via_receiver=True,
        )
        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["status"]), 0)
        text = out.getvalue()
        self.assertIn("Lift-off   : level 6 (unmapped)", text)
        self.assertIn("Dongle fw  : 1.0.19", text)
        self.assertNotIn("Lift-off   : unknown", text)

    def test_scan_labels_v2_as_ff05(self) -> None:
        info = DeviceInfo(
            "/dev/hidraw-a9", 0x373B, 0x11DC, "NK dongle",
            supported=True, protocol="v2",
        )
        out = io.StringIO()
        with patch("atk_control.cli.discover_all", return_value=[info]):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["scan", "--all"]), 0)
        self.assertIn("supported (0xFF05)", out.getvalue())


class V2SupportReportTests(unittest.TestCase):
    def test_support_writes_normal_device_report(self) -> None:
        info = DeviceInfo(
            "/dev/hidraw-a9", 0x373B, 0x11DC, "NK dongle",
            "0003", "0201", True, b"", "v2", True,
        )
        ctl = _V2Stub()
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "a9.md"
            with patch("atk_control.cli._open", return_value=ctl), \
                    patch("atk_control.cli.discover_all", return_value=[info]):
                with contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["support", "-o", str(target)]), 0)
            self.assertIn("Support report saved", out.getvalue())
            self.assertIn("# ATK Control device report", target.read_text())
