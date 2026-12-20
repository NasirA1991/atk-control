"""Headless CLI tests that do not require a physical mouse."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from atk_control import cli, devices
from atk_control.game_profiles import GameProfileStore, identity_from_device
from atk_control.protocol import (
    DeviceInfo,
    DeviceNotFound,
    PermissionDenied,
    ProtocolError,
)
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


class _LiftOffRecordingController:
    path = "/dev/null"
    state = MouseState(model_name="MAD R", cid=2, mid=54)
    caps = devices.default_capabilities()
    caps.lift_off_choices = [(1, 1.0), (2, 2.0)]

    def __init__(self) -> None:
        self.calls = []
        self.closed = False

    def read_full(self):
        return self.state

    def set_lift_off_code(self, code):
        self.calls.append(code)
        return code

    def close(self):
        self.closed = True


class _OpenController:
    def __init__(self, fail=None, state=None):
        self.fail = fail
        self.state = state or MouseState(model_name="MAD R", cid=2, mid=54)
        self.caps = devices.default_capabilities()
        self.path = "/dev/hidraw-test"
        self.closed = False

    def open(self):
        if self.fail is not None:
            raise self.fail
        return self.state

    def read_full(self):
        return self.state

    def read_live(self):
        return self.state

    def close(self):
        self.closed = True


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


class LiftOffTests(unittest.TestCase):
    def test_nonfinite_values_are_rejected_before_any_write(self) -> None:
        for value in ("nan", "inf", "-inf", "Infinity"):
            with self.subTest(value=value):
                ctl = _LiftOffRecordingController()
                with self.assertRaises(ProtocolError):
                    cli._set_lod(ctl, value)
                self.assertEqual(ctl.calls, [])

    def test_out_of_range_values_are_rejected(self) -> None:
        for value in ("0", "3", "-1"):
            with self.subTest(value=value):
                ctl = _LiftOffRecordingController()
                with self.assertRaises(ProtocolError):
                    cli._set_lod(ctl, value)
                self.assertEqual(ctl.calls, [])

    def test_in_range_value_maps_to_nearest_supported_choice(self) -> None:
        ctl = _LiftOffRecordingController()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli._set_lod(ctl, "1.4"), 0)
        self.assertEqual(ctl.calls, [1])


class PermissionErrorTests(unittest.TestCase):
    def _denied_info(self):
        return DeviceInfo(
            "/dev/hidraw-denied", 0x373B, 0x1040, "MAD 8K", "0215", True
        )

    def _success_info(self):
        return DeviceInfo(
            "/dev/hidraw-ok", 0x373B, 0x1040, "MAD 8K", "0215", True
        )

    def test_all_denied_reports_permission_exit_code_and_hint(self) -> None:
        info = self._denied_info()
        denied = _OpenController(PermissionDenied("mock denied"))
        with patch("atk_control.cli.discover", return_value=[info]), \
                patch("atk_control.cli.controller_for", return_value=denied):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["status"]), 3)
        self.assertIn("udev rule", err.getvalue())

    def test_denied_candidate_then_usable_candidate_succeeds(self) -> None:
        denied_info = self._denied_info()
        ok_info = self._success_info()
        controllers = {
            denied_info.path: _OpenController(PermissionDenied("mock denied")),
            ok_info.path: _OpenController(),
        }
        with patch(
            "atk_control.cli.discover", return_value=[denied_info, ok_info]
        ), patch(
            "atk_control.cli.controller_for",
            side_effect=lambda info, debug=False: controllers[info.path],
        ):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["status"]), 0)
        self.assertTrue(controllers[ok_info.path].closed)

    def test_mixed_failures_use_permission_precedence(self) -> None:
        denied_info = self._denied_info()
        error_info = self._success_info()
        controllers = {
            denied_info.path: _OpenController(PermissionDenied("mock denied")),
            error_info.path: _OpenController(ProtocolError("mock protocol error")),
        }
        with patch(
            "atk_control.cli.discover", return_value=[denied_info, error_info]
        ), patch(
            "atk_control.cli.controller_for",
            side_effect=lambda info, debug=False: controllers[info.path],
        ):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["status"]), 3)
        self.assertIn("udev rule", err.getvalue())


class ReadOnlyHelpTests(unittest.TestCase):
    def _run(self, state):
        ctl = _OpenController(state=state)
        with patch("atk_control.cli._open", return_value=ctl):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = cli.main(["polling", "500"])
        return code, err.getvalue()

    def test_telemetry_only_has_its_own_message(self) -> None:
        code, err = self._run(
            MouseState(model_name="X", protocol="v2", read_only=True,
                       telemetry_only=True, support="unknown")
        )
        self.assertEqual(code, 4)
        self.assertIn("Battery-only support", err)
        self.assertIn("Run `atkctl report`", err)

    def test_recognised_models_get_the_verified_reason(self) -> None:
        code, err = self._run(
            MouseState(model_name="F1 Pro", read_only=True,
                       experimental=True, support="recognised")
        )
        self.assertEqual(code, 4)
        self.assertIn("recognized, but its settings are not verified", err)
        self.assertIn("open a device support issue", err)

    def test_status_reports_battery_only_support(self) -> None:
        ctl = _OpenController(state=MouseState(
            model_name="X", protocol="v2", read_only=True,
            telemetry_only=True, support="unknown",
        ))
        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["status"]), 0)
        self.assertIn("Battery-only support", out.getvalue())
        self.assertIn("Settings   : unavailable", out.getvalue())

    def test_status_shows_experimental_readbacks(self) -> None:
        ctl = _OpenController(state=MouseState(
            model_name="ATK F1 V3 Ultimate+", cid=1, mid=62,
            wheel_guard_ms=30, dpi_toggle_enabled=False,
        ))
        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["status"]), 0)
        self.assertIn("Wheel guard: 30 ms (experimental readback)", out.getvalue())
        self.assertIn("DPI toggle : off (experimental readback)", out.getvalue())

        out = io.StringIO()
        with patch("atk_control.cli._open", return_value=ctl):
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["status", "--json"]), 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["wheel_guard_ms"], 30)
        self.assertIs(payload["dpi_toggle_enabled"], False)

    def test_unknown_models_get_the_missing_model_reason(self) -> None:
        code, err = self._run(
            MouseState(model_name="Unknown", read_only=True,
                       support="unknown")
        )
        self.assertEqual(code, 4)
        self.assertIn("not in the supported model database", err)


class ReportErrorTests(unittest.TestCase):
    def test_report_output_directory_fails_cleanly(self) -> None:
        ctl = _OpenController()
        with tempfile.TemporaryDirectory() as folder:
            with patch("atk_control.cli._open", return_value=ctl):
                err = io.StringIO()
                out = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["report", "-o", folder]), 1)
            self.assertIn("could not write support report", err.getvalue())
            self.assertIn(folder, err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())
            self.assertTrue(ctl.closed)

    def test_discovery_output_directory_fails_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with patch("atk_control.cli._open", side_effect=DeviceNotFound("no device")), \
                    patch("atk_control.cli.discover_all", return_value=[]):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["support", "-o", folder]), 1)
            self.assertIn("could not write discovery report", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())

    def test_simulated_disk_full_closes_the_controller(self) -> None:
        ctl = _OpenController()
        with tempfile.TemporaryDirectory() as folder:
            target = str(Path(folder) / "report.md")
            with patch("atk_control.cli._open", return_value=ctl), \
                    patch(
                        "atk_control.diagnostics.write_report",
                        side_effect=OSError("disk full"),
                    ):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["support", "-o", target]), 1)
            self.assertIn("disk full", err.getvalue())
            self.assertTrue(ctl.closed)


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


    def test_automatic_support_names_do_not_overwrite_same_minute(self) -> None:
        ctl = _FakeController()
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / "atk-control-report-test.md"
            with patch("atk_control.cli._open", return_value=ctl), \
                    patch(
                        "atk_control.diagnostics.default_filename",
                        return_value=str(base),
                    ):
                out1 = io.StringIO()
                out2 = io.StringIO()
                with contextlib.redirect_stdout(out1):
                    self.assertEqual(cli.main(["support"]), 0)
                with contextlib.redirect_stdout(out2):
                    self.assertEqual(cli.main(["support"]), 0)
            self.assertTrue(base.exists())
            self.assertTrue(base.with_name("atk-control-report-test-2.md").exists())
            self.assertIn("(sanitized)", out1.getvalue())
            self.assertIn("atk-control-report-test-2.md", out2.getvalue())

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
        self.assertIn("recognized, but its settings are not verified yet", out.getvalue())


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


class LocalProfileCliTests(unittest.TestCase):
    class Controller:
        path = "/dev/hidraw-named"
        caps = devices.default_capabilities()

        def __init__(self) -> None:
            self.info = DeviceInfo(
                path=self.path,
                vendor_id=0x373B,
                product_id=0x1040,
                product_name="MAD 8K Dongle",
                unique_id="",
            )
            self.state = MouseState(
                vendor_id=0x373B,
                product_id=0x1040,
                cid=2,
                mid=54,
                model_name="MAD R +",
                via_receiver=True,
                receiver_pid=0x1040,
                rf_id="A4 19 7C",
                profile=2,
            )

        def read_full(self):
            return self.state

        def read_live(self):
            return self.state

        def set_profile(self, profile):
            self.state.profile = profile
            return profile

        def close(self):
            pass

    def _write_names(self, folder: str, names: list[str]) -> None:
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}):
            store = GameProfileStore.load()
            identity = identity_from_device(self.Controller().state, self.Controller().info)
            assert identity is not None
            enrollment_id = store.create_enrollment(identity)
            assert enrollment_id is not None
            self.assertTrue(store.set_names(enrollment_id, names))

    def test_status_shows_local_names_for_a_strongly_identified_mouse(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self._write_names(folder, ["Everyday", "Competitive", "Adventure", "Creative"])
            controller = self.Controller()
            out = io.StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}), \
                    patch("atk_control.cli._open", return_value=controller):
                with contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["status"]), 0)
        self.assertIn("Profile    : 2 · Competitive", out.getvalue())

    def test_status_json_keeps_numeric_profile_and_omits_names(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self._write_names(folder, ["Everyday", "Competitive", "Adventure", "Creative"])
            controller = self.Controller()
            out = io.StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}), \
                    patch("atk_control.cli._open", return_value=controller):
                with contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["status", "--json"]), 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["profile"], 2)
        self.assertNotIn("Competitive", out.getvalue())

    def test_profile_command_reports_the_name_after_a_successful_switch(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self._write_names(folder, ["Everyday", "Competitive", "Adventure", "Creative"])
            controller = self.Controller()
            out = io.StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}), \
                    patch("atk_control.cli._open", return_value=controller):
                with contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["profile", "3"]), 0)
        self.assertIn("Profile: 3 · Adventure", out.getvalue())

    def test_status_still_works_without_local_names(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            controller = self.Controller()
            out = io.StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}), \
                    patch("atk_control.cli._open", return_value=controller):
                with contextlib.redirect_stdout(out):
                    self.assertEqual(cli.main(["status"]), 0)
        self.assertIn("Profile    : Profile 2", out.getvalue())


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
