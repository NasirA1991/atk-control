"""Diagnostics report tests."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from atk_control import diagnostics
from atk_control.protocol import DeviceInfo
from atk_control.state import Button, MouseState


class DiagnosticsTests(unittest.TestCase):
    def _state(self) -> MouseState:
        return MouseState(
            vendor_id=0x373B,
            product_id=0x1040,
            usb_name="Compx MAD 8K DONGLE",
            cid=2,
            mid=49,
            model_name="MAD R",
            brand="ATK",
            sensor="PAW3395",
            firmware="1.24",
            via_receiver=True,
            receiver_name="MAD 8K Dongle",
            receiver_pid=0x1040,
            rf_id="A4 19 7C",
            battery=76,
            charging=False,
            dpi=1600,
            dpi_y=1600,
            stages=[(400, 400), (800, 800), (1600, 1600)],
            active_stage=2,
            stage_count=3,
            polling_rate=8000,
            buttons=[Button("Left", "Left click")],
        )

    def test_report_redacts_rf_id(self) -> None:
        text = diagnostics.report_text(self._state())
        self.assertIn("MAD R", text)
        self.assertNotIn("A4 19 7C", text)
        self.assertIn("A4 ••••••", text)
        state = self._state()
        for value in ("A4197C", "A4:19:7C", "A4-19-7C"):
            state.rf_id = value
            text = diagnostics.report_text(state)
            self.assertNotIn(value, text)
            self.assertIn("A4 ••••••", text)

    def test_report_includes_experimental_readbacks(self) -> None:
        state = self._state()
        state.wheel_guard_ms = 30
        state.dpi_toggle_enabled = True
        text = diagnostics.report_text(state)
        self.assertIn("Wheel guard (experimental, ms): 30", text)
        self.assertIn("DPI toggle (experimental): yes", text)

    def test_write_report(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            path = diagnostics.write_report(target, self._state())
            self.assertTrue(path.exists())
            self.assertIn("# ATK Control device report", path.read_text())

    def test_new_export_is_private(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            diagnostics.write_report(target, self._state())
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_automatic_exports_do_not_replace_an_existing_report(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / diagnostics.default_filename()
            base.write_text("earlier sanitized report", encoding="utf-8")
            first = diagnostics.write_report(base, self._state(), unique=True)
            second = diagnostics.write_report(
                base, self._state(), raw_registers={0x0000: b"\x01"}, unique=True
            )
            self.assertEqual(base.read_text(encoding="utf-8"), "earlier sanitized report")
            self.assertEqual(first.name, f"{base.stem}-2{base.suffix}")
            self.assertEqual(second.name, f"{base.stem}-3{base.suffix}")
            self.assertIn("Omitted by default", first.read_text(encoding="utf-8"))
            self.assertIn("Raw configuration registers", second.read_text(encoding="utf-8"))
            self.assertNotEqual(first, second)

    def test_explicit_overwrite_is_atomic_and_keeps_existing_mode(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            target.write_text("old", encoding="utf-8")
            os.chmod(target, 0o644)
            diagnostics.write_report(target, self._state())
            self.assertIn("# ATK Control device report", target.read_text(encoding="utf-8"))
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
            self.assertEqual(
                [path for path in Path(folder).iterdir() if path.name.startswith(".")],
                [],
            )

    def test_failed_replacement_leaves_the_original_report(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            target.write_text("old", encoding="utf-8")
            with mock.patch(
                "atk_control.diagnostics.os.replace",
                side_effect=OSError("disk full"),
            ):
                with self.assertRaises(OSError):
                    diagnostics.write_report(target, self._state())
            self.assertEqual(target.read_text(encoding="utf-8"), "old")
            self.assertEqual(
                [path for path in Path(folder).iterdir() if path.name.startswith(".")],
                [],
            )

    def test_report_has_support_link_and_no_hostname(self) -> None:
        import socket
        text = diagnostics.report_text(self._state())
        self.assertIn("Support request:", text)
        self.assertIn("ATK Control", text)
        self.assertNotIn(socket.gethostname(), text)
        self.assertIn("Omitted by default", text)
        self.assertNotIn("0x0000", text)

    def test_default_filename(self) -> None:
        self.assertRegex(diagnostics.default_filename(), r"^atk-control-report-\d{8}-\d{4}\.md$")

    def test_report_names_the_configuration_protocol(self) -> None:
        state = self._state()
        state.protocol = "v2"
        self.assertIn(
            "- Configuration protocol: 0xFF05", diagnostics.report_text(state)
        )
        state.protocol = "v1"
        self.assertIn(
            "- Configuration protocol: 0xFF02", diagnostics.report_text(state)
        )

    def test_missing_os_release_does_not_break_report(self) -> None:
        with mock.patch(
            "atk_control.diagnostics.platform.freedesktop_os_release",
            side_effect=OSError("missing"),
        ):
            text = diagnostics.report_text(self._state())
        self.assertIn("- Distribution: unknown", text)

    def test_raw_register_report(self) -> None:
        text = diagnostics.report_text(
            self._state(),
            raw_registers={0x0000: bytes.fromhex("01 54 02 53 01 54 00 55 00 55")},
        )
        self.assertIn("Raw configuration registers", text)
        self.assertIn("0x0000", text)
        self.assertIn("01 54 02 53", text)
        self.assertIn("Support request:", text)


if __name__ == "__main__":
    unittest.main()


class DiscoveryReportTests(unittest.TestCase):
    def _unsupported(self) -> DeviceInfo:
        return DeviceInfo(
            path="/dev/hidraw-a9",
            vendor_id=0x373B,
            product_id=0x1216,
            product_name="ATK A9 Plus 2.0",
            interface="1-3:1.0",
            bcd_device="0110",
            accessible=False,
            descriptor=bytes.fromhex("0605ff0902850895407508"),
            supported=False,
            unsupported_reason="vendor usage page 0xff05 instead of 0xff02",
            usage_pages=(0xFF05,),
            report_ids=(8,),
        )

    def test_discovery_report_lists_unsupported_interface(self) -> None:
        text = diagnostics.discovery_report_text(
            "No supported ATK/VXE configuration interface found.",
            [self._unsupported()],
        )
        self.assertIn("# ATK Control discovery report", text)
        self.assertNotIn("/dev/hidraw-a9", text)
        self.assertIn("hidraw-a9", text)
        self.assertIn("373b:1216", text)
        self.assertIn("ATK A9 Plus 2.0", text)
        self.assertIn("0xff05", text)
        self.assertIn("0605ff0902850895407508", text)
        self.assertIn("Support request:", text)

    def test_discovery_report_handles_no_interfaces(self) -> None:
        text = diagnostics.discovery_report_text("none", interfaces=[])
        self.assertIn("No ATK/VXE hidraw interfaces were found", text)

    def test_write_discovery_report(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "discovery.md"
            path = diagnostics.write_discovery_report(
                target, "none", [self._unsupported()]
            )
            self.assertTrue(path.exists())
            self.assertIn("# ATK Control discovery report", path.read_text())

    def test_discovery_filename(self) -> None:
        self.assertRegex(
            diagnostics.discovery_filename(),
            r"^atk-control-discovery-\d{8}-\d{4}\.md$",
        )
