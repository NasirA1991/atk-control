"""Worker-side operation tests using the simulated device."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from atk_control import devices
from atk_control.protocol import DeviceInfo, PermissionDenied, ProtocolError
from atk_control.state import MouseState
from atk_control.worker import (
    OPERATIONS,
    DemoWorker,
    DeviceWorker,
    _prioritise_candidates,
)


class WorkerSafetyTests(unittest.TestCase):
    def test_active_stage_dpi_operation_routes_to_the_controller(self) -> None:
        controller = Mock()
        controller.set_active_stage_dpi.return_value = (1600, 1600)
        self.assertEqual(
            OPERATIONS["stage_dpi_active"](controller, 1600, 1600),
            (1600, 1600),
        )
        controller.set_active_stage_dpi.assert_called_once_with(1600, 1600)

    def test_candidate_order_keeps_selected_first_but_keeps_others(self) -> None:
        one = DeviceInfo("/dev/hidraw1", 0x373B, 0x1040, "MAD 8K", "0215", True)
        two = DeviceInfo("/dev/hidraw2", 0x3554, 0xF505, "VXE 4K", "0109", True)
        ordered, preferred = _prioritise_candidates([two, one], one.path)
        self.assertEqual([item.path for item in ordered], [one.path, two.path])
        self.assertEqual(preferred, one.path)
        ordered, preferred = _prioritise_candidates([two, one], "/dev/missing")
        self.assertEqual(len(ordered), 2)
        self.assertEqual(preferred, "/dev/missing")

    def test_auto_switches_when_preferred_device_does_not_answer(self) -> None:
        one = DeviceInfo("/dev/hidraw1", 0x373B, 0x1040, "MAD 8K", "0215", True)
        two = DeviceInfo("/dev/hidraw2", 0x3554, 0xF505, "VXE 4K", "0109", True)
        asked = []
        states = []
        toasts = []

        class FakeController:
            def __init__(self, info):
                self.info = info
                self.path = info.path
                self.model = None
                self.receiver = None
                self.caps = devices.default_capabilities()

            def open(self):
                asked.append(self.path)
                if self.path == one.path:
                    raise ProtocolError("the selected mouse is asleep")
                return MouseState(model_name="VXE R1 Pro", battery=80,
                                  receiver_name="VGN/VXE 4K Dongle", receiver_pid=0xF505)

            def close(self):
                pass

        worker = DeviceWorker(
            lambda state, changed: states.append(state),
            lambda connected, error: None,
            lambda message: toasts.append(message),
        )
        worker._preferred_path = one.path
        with patch("atk_control.worker.discover", return_value=[one, two]),              patch("atk_control.worker.controller_for", FakeController):
            self.assertTrue(worker._connect())
        self.assertEqual(asked, [one.path, two.path])
        self.assertEqual(worker._preferred_path, two.path)
        self.assertEqual(states[-1].model_name, "VXE R1 Pro")
        self.assertTrue(any("Switched automatically" in message for message in toasts))

    def test_permission_denied_is_exposed_for_the_ui(self) -> None:
        info = DeviceInfo("/dev/hidraw7", 0x373B, 0x1040, "MAD 8K", "0215", False)
        errors = []
        states = []

        class DeniedController:
            def __init__(self, device):
                self.info = device
                self.path = device.path

            def open(self):
                raise PermissionDenied("No permission for /dev/hidraw7")

            def close(self):
                pass

            def read_full(self):
                return MouseState()

            def read_live(self):
                return MouseState()

        worker = DeviceWorker(
            lambda state, changed: states.append(state),
            lambda connected, error: errors.append((connected, error)),
        )
        with patch("atk_control.worker.discover", return_value=[info]), \
             patch("atk_control.worker.controller_for", DeniedController):
            self.assertFalse(worker._connect())
        self.assertTrue(worker.permission_denied)
        self.assertEqual(worker.permission_path, info.path)
        self.assertFalse(worker.connected)
        self.assertIn("Linux is blocking access", errors[-1][1])

    def test_support_report_without_controller_uses_discovery_report(self) -> None:
        toasts = []
        worker = DeviceWorker(lambda *_: None, lambda *_: None, toasts.append)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "discovery.md"
            with patch(
                "atk_control.worker.diagnostics.discovery_report_text",
                return_value="# ATK Control discovery report\n",
            ):
                worker._write_support_report(str(target))
            self.assertEqual(
                target.read_text(), "# ATK Control discovery report\n"
            )
        self.assertTrue(any("Discovery report saved" in message for message in toasts))

    def test_read_only_pending_actions_are_dropped_without_writes(self) -> None:
        states = []
        toasts = []
        worker = DeviceWorker(
            lambda state, _changed: states.append(state),
            lambda *_: None,
            lambda message: toasts.append(message),
        )
        controller = Mock()
        controller.read_only = True
        controller.state = MouseState(telemetry_only=False, experimental=False)
        worker._controller = controller
        worker._pending["debounce"] = ("debounce", (2,))
        worker._apply_pending()
        self.assertFalse(worker._pending)
        self.assertTrue(any("read-only" in message for message in toasts))
        self.assertTrue(states)

    def test_permission_denied_during_write_sets_permission_state(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.path = "/dev/hidraw-test"
        controller.info.is_receiver = False
        controller.read_only = False
        controller.set_polling.side_effect = PermissionDenied("denied")
        worker._controller = controller
        worker._disconnect = Mock()
        worker._pending["polling"] = ("polling", (8000,))
        worker._apply_pending()
        self.assertTrue(worker.permission_denied)
        self.assertEqual(worker.permission_path, controller.path)
        worker._disconnect.assert_called_once()

    def test_permission_denied_in_heartbeat_sets_permission_state(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.path = "/dev/hidraw-test"
        controller.info.is_receiver = True
        controller.online_status.side_effect = PermissionDenied("denied")
        worker._controller = controller
        worker._disconnect = Mock()
        worker._check_online_heartbeat()
        self.assertTrue(worker.permission_denied)
        worker._disconnect.assert_called_once()

    def test_refresh_intervals_can_be_updated(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker.set_foreground(True)
        worker.set_refresh_intervals(5, 60)
        self.assertEqual(worker._intervals(), (5, 60))

    def test_poll_permission_denied_sets_permission_state(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.path = "/dev/hidraw-test"
        controller.info.is_receiver = False
        controller.read_live.side_effect = PermissionDenied("denied")
        worker._controller = controller
        worker._last_full = time.monotonic()
        worker._disconnect = Mock()
        with patch("atk_control.worker.os.path.exists", return_value=True):
            worker._poll()
        self.assertTrue(worker.permission_denied)
        self.assertEqual(worker.permission_path, controller.path)
        worker._disconnect.assert_called_once()

    def test_hidden_heartbeat_uses_the_hidden_poll_interval(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.info.is_receiver = True
        worker._controller = controller
        worker._last_online_ping = 100.0
        self.assertFalse(worker._heartbeat_due(104.0, 30.0, False))
        self.assertTrue(worker._heartbeat_due(130.0, 30.0, False))
        self.assertFalse(worker._heartbeat_due(130.0, 30.0, True))

    def test_hidden_reconnect_backoff_has_a_slow_cap(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        self.assertEqual(worker._reconnect_cap(), 60.0)
        worker.set_foreground(True)
        self.assertEqual(worker._reconnect_cap(), 4.0)
        self.assertTrue(worker._wake.is_set())

    def test_hidden_heartbeat_disconnects_after_two_offline_replies(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.info.is_receiver = True
        controller.online_status.return_value = False
        worker._controller = controller
        worker._disconnect = Mock()
        worker._check_online_heartbeat()
        worker._disconnect.assert_not_called()
        worker._check_online_heartbeat()
        worker._disconnect.assert_called_once()
        self.assertIn("offline", worker._disconnect.call_args.args[0].lower())

    def test_offline_paired_mouse_disconnects_after_two_polls(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.path = "/dev/hidraw-test"
        controller.info.is_receiver = True
        controller.read_live.return_value = MouseState(
            model_name="VXE R1 Pro", receiver_online=False, battery=90
        )
        worker._controller = controller
        worker._last_full = time.monotonic()
        worker._disconnect = Mock()
        with patch("atk_control.worker.os.path.exists", return_value=True):
            worker._poll()
            worker._disconnect.assert_not_called()
            worker._poll()
        worker._disconnect.assert_called_once()
        self.assertIn("offline", worker._disconnect.call_args.args[0].lower())

    def test_hidden_polling_is_slower(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        hidden = worker._intervals()
        worker.set_foreground(True)
        visible = worker._intervals()
        self.assertGreaterEqual(hidden[0], 30.0)
        self.assertGreaterEqual(hidden[1], 300.0)
        self.assertEqual(visible, (3.0, 30.0))


class ProtocolRetryTests(unittest.TestCase):
    def test_failed_poll_backs_off_instead_of_retrying_every_loop(self) -> None:
        class FailingController:
            path = "/dev/null"
            info = SimpleNamespace(is_receiver=False)
            def read_full(self):
                raise ProtocolError("asleep")
            def read_live(self):
                raise ProtocolError("asleep")
            def close(self):
                pass

        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker._controller = FailingController()
        worker._last_emit = 0.0
        worker._poll()
        self.assertEqual(worker._query_misses, 1)
        self.assertGreater(worker._last_emit, 0.0)


class CapabilitySnapshotTests(unittest.TestCase):
    """The window, tray and CLI must all see the controller's own capabilities."""

    def test_worker_publishes_the_controller_capabilities(self) -> None:
        model = devices.MODEL_BY_CIDMID[(1, 3)]  # A9 Ultimate, PAW3950Ultra
        caps = devices.capabilities_for(
            model=model, receiver=None, active_polling=4000
        )
        state = MouseState(model_name=model.name, sensor=model.sensor,
                           cid=1, mid=3, polling_rate=4000)

        class FakeController:
            path = "/dev/hidraw-test"

            def __init__(self):
                self.model = model
                self.receiver = None
                self.caps = caps

            def read_full(self):
                return state

        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker._controller = FakeController()
        worker._store_state(state)

        published = worker.capabilities
        # A local rebuild would fall back to the 1 kHz cable default and lose
        # the controller's 4 kHz ceiling.
        self.assertEqual(published.link_ceiling, 4000)
        self.assertIn(4000, published.polling_rates)
        self.assertEqual(worker.device_path, "/dev/hidraw-test")

    def test_published_capabilities_are_a_copy(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        caps = devices.default_capabilities()
        caps.polling_rates = [1000]

        class FakeController:
            path = "/dev/hidraw-test"

            def __init__(self):
                self.caps = caps

        worker._controller = FakeController()
        worker._store_state(MouseState())
        first = worker.capabilities
        first.polling_rates.append(8000)
        self.assertNotIn(8000, worker.capabilities.polling_rates)


class DemoWorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.states = []
        self.links = []
        self.worker = DemoWorker(
            lambda state, changed: self.states.append(state),
            lambda connected, error: self.links.append((connected, error)),
        )
        self.worker.start()

    def test_starts_connected(self) -> None:
        self.assertTrue(self.links[0][0])
        self.assertEqual(self.states[0].model_name, "MAD R")
        self.assertEqual(self.states[0].polling_rate, 8000)

    def test_set_polling(self) -> None:
        self.worker.submit("polling", 4000)
        self.assertEqual(self.worker.state.polling_rate, 4000)

    def test_stage_and_color(self) -> None:
        self.worker.submit("active_stage", 1)
        self.assertEqual(self.worker.state.active_stage, 1)
        self.assertEqual(self.worker.state.dpi, 800)
        self.worker.submit("stage_dpi", 1, 1200, 1200)
        self.assertEqual(self.worker.state.stages[1], (1200, 1200))
        self.worker.submit("stage_color", 1, "#112233")
        self.assertEqual(self.worker.state.stage_colors[1], "#112233")

    def test_tray_dpi_uses_the_demo_active_stage(self) -> None:
        self.worker.submit("active_stage", 1)
        self.worker.submit("stage_dpi_active", 1300, 1300)
        state = self.worker.state
        self.assertEqual(state.stages[1], (1300, 1300))
        self.assertEqual(state.dpi, 1300)

    def test_toggles(self) -> None:
        self.worker.submit("motion_sync", False)
        self.worker.submit("ripple", False)
        self.worker.submit("straight_line", True)
        self.assertFalse(self.worker.state.motion_sync)
        self.assertFalse(self.worker.state.ripple_control)
        self.assertTrue(self.worker.state.straight_line)

    def test_profile(self) -> None:
        self.worker.submit("profile", 3)
        self.assertEqual(self.worker.state.profile, 3)

    def test_demo_device_picker(self) -> None:
        devices = self.worker.available_devices()
        self.assertEqual(len(devices), 1)
        self.assertEqual(self.worker.device_path, "/dev/hidraw-demo")
        self.worker.select_device("/dev/hidraw-demo")

    def test_support_report(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            self.worker.save_support_report(str(target))
            self.assertTrue(target.exists())
            text = target.read_text()
            self.assertIn("ATK Control device report", text)
            self.assertIn("MAD R", text)


class SupportReportPathTest(unittest.TestCase):
    def test_device_worker_writes_raw_report(self) -> None:
        mouse_state = MouseState(model_name="MAD R +", brand="ATK", sensor="PAW3395")
        capabilities = devices.default_capabilities()

        class FakeController:
            path = "/dev/hidraw-test"
            state = mouse_state
            caps = capabilities

            def read_full(self):
                return mouse_state

            def collect_raw_registers(self):
                return {0x0000: bytes.fromhex("01 54 02 53 01 54 00 55 00 55")}

        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker._controller = FakeController()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            worker._write_support_report(str(target), include_raw=True)
            self.assertTrue(target.exists())
            text = target.read_text()
            self.assertIn("Raw configuration registers", text)
            self.assertIn("01 54 02 53", text)
            self.assertIn("Support request:", text)

    def test_default_support_report_omits_raw_bytes(self) -> None:
        mouse_state = MouseState(model_name="MAD R +", brand="ATK", sensor="PAW3395")
        capabilities = devices.default_capabilities()

        class FakeController:
            path = "/dev/hidraw-test"
            state = mouse_state
            caps = capabilities

            def read_full(self):
                return mouse_state

            def collect_raw_registers(self):
                return {0x0000: bytes.fromhex("01 54 02 53 01 54 00 55 00 55")}

        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker._controller = FakeController()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            worker._write_support_report(str(target))
            text = target.read_text()
            self.assertIn("Omitted by default", text)
            self.assertNotIn("01 54 02 53", text)


if __name__ == "__main__":
    unittest.main()
