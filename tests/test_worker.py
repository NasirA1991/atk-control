"""Worker-side operation tests using the simulated device."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from atk_control import devices
from atk_control.controller import PersistenceUncertain
from atk_control.protocol import DeviceInfo, PermissionDenied, ProtocolError
from atk_control.state import MouseState
from atk_control.view_state import FORCE_STATE_REFRESH
from atk_control.worker import (
    OPERATIONS,
    DemoWorker,
    DeviceWorker,
    RequestGuard,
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
        worker.submit("debounce", 2)
        worker._apply_pending()
        self.assertFalse(worker._pending)
        self.assertTrue(any("read-only" in message for message in toasts))
        self.assertTrue(states)

    def test_range_probe_is_opt_in_and_never_commits(self) -> None:
        states = []
        worker = DeviceWorker(
            lambda state, _changed: states.append(state),
            lambda *_: None,
        )
        controller = Mock()
        controller.read_only = False
        controller.caps = devices.default_capabilities()
        controller.probe_features.return_value = True
        controller.state = MouseState(
            ultra_long_range=False,
            ultra_long_range_checked=True,
            ultra_long_range_reply_length=10,
        )
        worker._controller = controller
        worker.submit("probe_ultra_long_range")
        worker._apply_pending()
        controller.probe_features.assert_called_once_with(strict=False)
        controller.commit_settings.assert_not_called()
        self.assertTrue(states)

    def test_range_write_does_not_trigger_a_profile_commit(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.read_only = False
        controller.caps = devices.default_capabilities()
        controller.set_ultra_long_range.return_value = True
        controller.state = MouseState(
            ultra_long_range=True,
            ultra_long_range_checked=True,
            ultra_long_range_reply_length=10,
        )
        worker._controller = controller
        worker.submit("ultra_long_range", True)
        worker._apply_pending()
        controller.set_ultra_long_range.assert_called_once_with(True)
        controller.commit_settings.assert_not_called()

    def test_permission_denied_during_write_sets_permission_state(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.path = "/dev/hidraw-test"
        controller.info.is_receiver = False
        controller.read_only = False
        controller.set_polling.side_effect = PermissionDenied("denied")
        worker._controller = controller
        worker._disconnect = Mock()
        worker.submit("polling", 8000)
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

    def test_refresh_intervals_clamp_full_to_at_least_live(self) -> None:
        worker = DeviceWorker(
            lambda *_: None, lambda *_: None, live_seconds=60, full_seconds=30
        )
        worker.set_foreground(True)
        self.assertEqual(worker._intervals(), (60.0, 60.0))
        worker.set_refresh_intervals(90, 30)
        self.assertEqual(worker._intervals(), (90.0, 90.0))
        worker.set_refresh_intervals(0.5, 5)
        self.assertEqual(worker._intervals(), (1.0, 10.0))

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

    def test_receiver_waits_for_full_settings_before_resuming(self) -> None:
        for online in (False, None):
            with self.subTest(online=online):
                publish, link = Mock(), Mock()
                worker = DeviceWorker(publish, link)
                controller = Mock(path="/dev/test")
                controller.info.is_receiver = True
                worker._controller = controller
                worker._state = MouseState(profile=2, feature_access={"dpi": "writable"})
                worker._last_full = time.monotonic()
                controller.read_live.return_value = MouseState(receiver_online=online)
                awake = MouseState(profile=3, receiver_online=True)
                controller.read_full.return_value = awake
                with patch("atk_control.worker.os.path.exists", return_value=True):
                    worker.submit("set_profile", 4)
                    self.assertFalse(worker._poll())
                    publish.assert_not_called()
                    self.assertTrue(worker.waiting_for_mouse)
                    self.assertFalse(worker.state.can_write("dpi"))
                    worker.submit("set_profile", 1)
                    self.assertFalse(worker._pending)
                    self.assertTrue(worker._poll())
                controller.read_full.assert_called_once()
                self.assertFalse(worker.waiting_for_mouse)
                link.assert_called_with(True, None)
                publish.assert_called_once_with(awake, set())

    def test_sleep_reconnect_rejects_partial_snapshot_until_receiver_removed(self) -> None:
        publish = Mock()
        worker = DeviceWorker(publish, Mock())
        controller = Mock(path="/dev/test")
        info = controller.info
        info.path = controller.path
        info.is_receiver = True
        info.product_id = 0
        info.product_name = "Test receiver"
        worker._controller = controller
        worker._state = MouseState(profile=1, via_receiver=True)
        with patch("atk_control.worker.os.path.exists", return_value=True):
            worker._disconnect("Mouse asleep")
        self.assertTrue(worker.waiting_for_mouse)
        controller.open.side_effect = [
            MouseState(receiver_online=False), MouseState(receiver_online=None)
        ]
        with patch("atk_control.worker.discover", side_effect=[[info], [info], []]), (
            patch("atk_control.worker.controller_for", return_value=controller)
        ):
            self.assertFalse(worker._connect())
            self.assertFalse(worker._connect())
            self.assertTrue(worker.waiting_for_mouse)
            self.assertFalse(worker._connect())
            self.assertFalse(worker.waiting_for_mouse)
        publish.assert_not_called()

    def test_offline_paired_mouse_disconnects_after_two_polls(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = Mock()
        controller.path = "/dev/hidraw-test"
        controller.info.is_receiver = True
        controller.read_live.return_value = MouseState(
            model_name="VXE R1 Pro", receiver_online=False, battery=90
        )
        controller.read_full.return_value = controller.read_live.return_value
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


class _BankedController:
    """Small fake with separate per-profile state, like the V1 working copy."""

    def __init__(
        self,
        fail_profile: bool = False,
        fail_commit: bool = False,
        fail_verify: bool = False,
        uncertain_commit: bool = False,
    ) -> None:
        self.path = "/dev/hidraw-bank"
        self.info = SimpleNamespace(is_receiver=False)
        self.read_only = False
        self.caps = devices.default_capabilities()
        self.profile = 1
        self.banks = {
            1: {
                "polling": 1000,
                "buttons": ["left", "right", "middle", "back", "forward"],
                "stages": [(800, 800)],
            },
            2: {
                "polling": 2000,
                "buttons": ["left", "right", "middle", "back", "forward"],
                "stages": [(800, 800), (1600, 1600)],
            },
        }
        self.calls: list[tuple] = []
        self.fail_profile = fail_profile
        self.fail_commit = fail_commit
        self.fail_verify = fail_verify
        self.uncertain_commit = uncertain_commit
        self.verify_pending = False

    @property
    def state(self) -> MouseState:
        bank = self.banks[self.profile]
        return MouseState(
            profile=self.profile,
            polling_rate=bank["polling"],
            stages=list(bank["stages"]),
            stage_count=len(bank["stages"]),
        )

    def read_full(self) -> MouseState:
        self.calls.append(("read", self.profile))
        if self.verify_pending:
            self.verify_pending = False
            raise ProtocolError("mock verification failure")
        return self.state

    def set_polling(self, hertz: int) -> int:
        self.calls.append(("polling", self.profile, hertz))
        self.banks[self.profile]["polling"] = hertz
        return hertz

    def collect_raw_registers(self):
        return {0x0000: b"\x01\x54"}

    def commit_settings(self) -> None:
        self.calls.append(("commit", self.profile))
        if self.fail_commit:
            raise ProtocolError("mock commit failure")
        if self.uncertain_commit:
            raise PersistenceUncertain("mock unconfirmed persistence")
        if self.fail_verify:
            self.verify_pending = True

    def set_profile(self, profile: int) -> int:
        self.calls.append(("profile", profile))
        if self.fail_profile:
            raise ProtocolError("profile switch mocked failure")
        self.profile = profile
        return profile

    def set_button_action(self, index: int, action: str, force: bool = False) -> str:
        self.calls.append(("button", self.profile, index, action, force))
        self.banks[self.profile]["buttons"][index] = action
        return action

    def reset_buttons(self) -> None:
        self.calls.append(("reset", self.profile))
        self.banks[self.profile]["buttons"] = [
            "left", "right", "middle", "back", "forward"
        ]

    def add_stage(self) -> int:
        self.calls.append(("add", self.profile))
        stages = self.banks[self.profile]["stages"]
        stages.append(stages[-1] if stages else (800, 800))
        return len(stages)

    def remove_last_stage(self) -> int:
        self.calls.append(("remove", self.profile))
        stages = self.banks[self.profile]["stages"]
        if len(stages) > 1:
            stages.pop()
        return len(stages)


class QueueOrderingTests(unittest.TestCase):
    def _worker(self, controller: _BankedController):
        states = []
        toasts = []
        worker = DeviceWorker(
            lambda state, _changed: states.append(state),
            lambda *_: None,
            toasts.append,
        )
        worker._controller = controller
        worker._store_state(controller.state)
        return worker, states, toasts

    def test_profile_switch_barrier_keeps_edits_in_their_banks(self) -> None:
        controller = _BankedController()
        worker, _states, _toasts = self._worker(controller)
        worker.submit("polling", 500)
        worker.submit("profile", 2)
        worker.submit("polling", 1000)
        worker._apply_pending()

        self.assertEqual(controller.banks[1]["polling"], 500)
        self.assertEqual(controller.banks[2]["polling"], 1000)
        self.assertEqual(controller.profile, 2)
        self.assertEqual(worker.state.profile, 2)
        self.assertEqual(worker.state.polling_rate, 1000)
        switch_index = controller.calls.index(("profile", 2))
        commit_indices = [
            index for index, call in enumerate(controller.calls)
            if call == ("commit", 1)
        ]
        self.assertTrue(commit_indices)
        self.assertLess(commit_indices[0], switch_index)
        self.assertLess(
            controller.calls.index(("polling", 1, 500)), switch_index
        )
        self.assertGreater(
            controller.calls.index(("polling", 2, 1000)), switch_index
        )

    def test_failed_profile_switch_cancels_dependent_edits(self) -> None:
        controller = _BankedController(fail_profile=True)
        worker, _states, toasts = self._worker(controller)
        worker.submit("polling", 500)
        worker.submit("profile", 2)
        worker.submit("polling", 1000)
        worker._apply_pending()

        self.assertEqual(controller.banks[1]["polling"], 500)
        self.assertEqual(controller.banks[2]["polling"], 2000)
        self.assertEqual(controller.profile, 1)
        self.assertNotIn(("polling", 1, 1000), controller.calls)
        self.assertTrue(any("Skipped 1 queued change" in toast for toast in toasts))
        self.assertTrue(any("polling rate" in toast for toast in toasts))

    def test_button_reset_is_an_ordering_barrier(self) -> None:
        controller = _BankedController()
        worker, _states, _toasts = self._worker(controller)
        worker.submit("button", 0, "back")
        worker.submit("buttons_reset")
        worker.submit("button", 0, "forward")
        worker._apply_pending()

        button_calls = [
            call for call in controller.calls if call[:2] in (("button", 1), ("reset", 1))
        ]
        self.assertEqual(
            button_calls,
            [
                ("button", 1, 0, "back", False),
                ("reset", 1),
                ("button", 1, 0, "forward", False),
            ],
        )
        self.assertEqual(controller.banks[1]["buttons"][0], "forward")

    def test_independent_edits_in_one_bank_commit_once(self) -> None:
        controller = _BankedController()
        worker, _states, _toasts = self._worker(controller)
        worker.submit("polling", 500)
        worker.submit("button", 0, "back")
        worker._apply_pending()
        self.assertEqual(
            sum(1 for call in controller.calls if call[0] == "commit"), 1
        )
        self.assertEqual(controller.banks[1]["polling"], 500)
        self.assertEqual(controller.banks[1]["buttons"][0], "back")

    def test_repeated_stage_actions_are_not_collapsed(self) -> None:
        controller = _BankedController()
        worker, _states, _toasts = self._worker(controller)
        worker.submit("add_stage")
        worker.submit("add_stage")
        worker.submit("remove_stage")
        worker._apply_pending()

        self.assertEqual(controller.banks[1]["stages"], [(800, 800), (800, 800)])
        self.assertEqual(
            [call for call in controller.calls if call[0] in ("add", "remove")],
            [("add", 1), ("add", 1), ("remove", 1)],
        )


class SaveAndReportTests(unittest.TestCase):
    def _worker(self, controller: _BankedController):
        toasts = []
        worker = DeviceWorker(
            lambda _state, _changed: None,
            lambda *_: None,
            toasts.append,
        )
        worker._controller = controller
        worker._store_state(controller.state)
        return worker, toasts

    def test_commit_failure_is_reported_as_not_saved(self) -> None:
        controller = _BankedController(fail_commit=True)
        worker, toasts = self._worker(controller)
        worker.submit("polling", 500)
        worker._apply_pending()
        self.assertTrue(any("not saved" in toast for toast in toasts))
        self.assertTrue(any("mock commit failure" in toast for toast in toasts))

    def test_verification_failure_is_not_reported_as_save_failure(self) -> None:
        controller = _BankedController(fail_verify=True)
        worker, toasts = self._worker(controller)
        worker.submit("polling", 500)
        worker._apply_pending()
        self.assertTrue(any("Could not verify settings" in toast for toast in toasts))
        self.assertFalse(any("not saved" in toast for toast in toasts))
        self.assertTrue(worker._force_full)
        self.assertEqual(worker._pending, [])

    def test_unconfirmed_persistence_uses_the_uncertain_message(self) -> None:
        controller = _BankedController(uncertain_commit=True)
        worker, toasts = self._worker(controller)
        worker.submit("polling", 500)
        worker._apply_pending()
        self.assertTrue(any("may have been saved" in toast for toast in toasts))
        self.assertTrue(any("persistence could not be confirmed" in toast for toast in toasts))
        self.assertFalse(any("not saved to onboard memory" in toast for toast in toasts))
        self.assertTrue(worker._force_full)

    def test_report_probes_and_records_the_range_state(self) -> None:
        controller = Mock()
        controller.read_only = False
        controller.path = "/dev/hidraw-test"
        controller.caps = devices.default_capabilities()
        initial = MouseState(
            feature_access={"ultra_long_range": "unavailable"},
            feature_reasons={"ultra_long_range": "not probed yet"},
        )
        probed = MouseState(
            feature_access={"ultra_long_range": "writable"},
            ultra_long_range=True,
            ultra_long_range_checked=True,
            ultra_long_range_reply_length=10,
        )
        controller.state = initial
        controller.read_full.return_value = initial
        controller.collect_raw_registers.return_value = {}

        def probe(*, strict=True):
            self.assertFalse(strict)
            controller.state = probed
            return True

        controller.probe_features.side_effect = probe
        toasts = []
        worker = DeviceWorker(
            lambda _state, _changed: None,
            lambda *_: None,
            toasts.append,
        )
        worker._controller = controller
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            worker._write_support_report(str(target))
            text = target.read_text(encoding="utf-8")
        controller.probe_features.assert_called_once_with(strict=False)
        self.assertIn("Ultra Long Range Mode: on", text)
        self.assertIn("Ultra Long Range reply length: 10", text)
        self.assertTrue(any("Support report saved" in toast for toast in toasts))

    def test_report_queue_writes_each_privacy_mode(self) -> None:
        controller = _BankedController()
        toasts = []
        worker = DeviceWorker(
            lambda _state, _changed: None,
            lambda *_: None,
            toasts.append,
        )
        worker._controller = controller
        worker._store_state(controller.state)
        with tempfile.TemporaryDirectory() as folder:
            first = Path(folder) / "first.md"
            second = Path(folder) / "second.md"
            worker.save_support_report(str(first), False)
            worker.save_support_report(str(second), True)
            worker._drain_report_requests()
            self.assertIn("Omitted by default", first.read_text(encoding="utf-8"))
            self.assertNotIn("0x0000", first.read_text(encoding="utf-8"))
            self.assertIn("0x0000", second.read_text(encoding="utf-8"))
            self.assertIn("01 54", second.read_text(encoding="utf-8"))
        self.assertTrue(any("(sanitized)" in toast for toast in toasts))
        self.assertTrue(any("(raw registers included)" in toast for toast in toasts))

    def test_report_requests_are_immutable_ordered_and_wake_the_worker(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker._write_support_report = Mock()
        worker.save_support_report("first.md", False)
        worker.save_support_report("second.md", True)
        self.assertTrue(worker._wake.is_set())
        worker._drain_report_requests()
        self.assertEqual(
            worker._write_support_report.call_args_list,
            [
                unittest.mock.call("first.md", False),
                unittest.mock.call("second.md", True),
            ],
        )
        self.assertEqual(worker._report_requests, [])

    def test_stop_cancels_queued_reports(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker.save_support_report("first.md", False)
        worker.save_support_report("second.md", True)
        worker.stop()
        self.assertEqual(worker._report_requests, [])

    def test_stale_guard_is_rejected_without_any_write(self) -> None:
        controller = _BankedController()
        worker, toasts = self._worker(controller)
        worker._generation = 7
        worker.submit(
            "polling", 500, guard=RequestGuard(generation=7, profile=1, stage_count=1)
        )
        worker._generation = 8
        worker._apply_pending()
        self.assertNotIn(("polling", 1, 500), controller.calls)
        self.assertTrue(any("stale edit" in toast for toast in toasts))

    def test_guard_rejects_changed_profile_or_stage_layout(self) -> None:
        for profile, stage_count in ((2, 1), (1, 2)):
            controller = _BankedController()
            worker, toasts = self._worker(controller)
            worker._generation = 7
            if profile == 2:
                controller.profile = 2
                worker._store_state(controller.state)
            if stage_count == 2:
                controller.banks[1]["stages"].append((1600, 1600))
                worker._store_state(controller.state)
            worker.submit(
                "polling",
                500,
                guard=RequestGuard(
                    generation=7, profile=1, stage_count=1
                ),
            )
            worker._apply_pending()
            self.assertNotIn(("polling", controller.profile, 500), controller.calls)
            self.assertTrue(any("stale edit" in toast for toast in toasts))


class _OneShotStop:
    def __init__(self) -> None:
        self.set_flag = False

    def is_set(self) -> bool:
        return self.set_flag

    def set(self) -> None:
        self.set_flag = True


class _OneShotWake:
    def __init__(self, stop: _OneShotStop) -> None:
        self.stop = stop

    def set(self) -> None:
        return None

    def clear(self) -> None:
        return None

    def wait(self, _timeout: float) -> bool:
        self.stop.set()
        return True


class _ReadController:
    path = "/dev/null"
    info = SimpleNamespace(is_receiver=False)
    read_only = False
    caps = devices.default_capabilities()

    def __init__(self) -> None:
        self.calls: list[str] = []

    @property
    def state(self) -> MouseState:
        return MouseState()

    def read_full(self) -> MouseState:
        self.calls.append("full")
        return MouseState()

    def read_live(self) -> MouseState:
        self.calls.append("live")
        return MouseState()

    def close(self) -> None:
        self.calls.append("close")


class RefreshSemanticsTests(unittest.TestCase):
    def test_connect_does_not_schedule_an_immediate_live_poll(self) -> None:
        class ConnectedController:
            path = "/dev/hidraw-test"
            info = SimpleNamespace(is_receiver=False)
            caps = devices.default_capabilities()

            def open(self):
                return MouseState(model_name="MAD R +", battery=76)

            def close(self):
                pass

        controller = ConnectedController()
        info = DeviceInfo(
            "/dev/hidraw-test", 0x373B, 0x1040, "Compx MAD 8K DONGLE", "0112"
        )
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        before = time.monotonic()
        with patch("atk_control.worker.discover", return_value=[info]), \
             patch("atk_control.worker.controller_for", return_value=controller):
            self.assertTrue(worker._connect())
        self.assertEqual(worker._last_emit, worker._last_full)
        self.assertGreaterEqual(worker._last_emit, before)

    def test_full_refresh_survives_a_failed_write(self) -> None:
        class FailingWrite(_ReadController):
            def set_polling(self, _hz):
                self.calls.append("write")
                raise ProtocolError("mock write failure")

            def read_full(self):
                self.calls.append("full-failed")
                raise ProtocolError("mock read failure")

        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = FailingWrite()
        worker._controller = controller
        worker._store_state(MouseState())
        worker._stop = _OneShotStop()
        worker._wake = _OneShotWake(worker._stop)
        worker.refresh()
        worker.submit("polling", 500)
        with patch("atk_control.worker.discover", return_value=[]):
            worker._run()
        self.assertIn("write", controller.calls)
        self.assertTrue(worker._force_full)

    def test_recovery_marks_the_unchanged_state_for_redraw(self) -> None:
        changes: list[set[str]] = []
        worker = DeviceWorker(
            lambda _state, changed: changes.append(changed),
            lambda *_: None,
        )
        controller = _ReadController()
        worker._controller = controller
        worker._store_state(MouseState())
        self.assertTrue(worker._recover_state(controller))
        self.assertIn(FORCE_STATE_REFRESH, changes[-1])

    def test_lightweight_refresh_does_a_live_read_only(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = _ReadController()
        worker._controller = controller
        worker._store_state(MouseState())
        worker._last_full = time.monotonic()
        worker._stop = _OneShotStop()
        worker._wake = _OneShotWake(worker._stop)
        worker.refresh(full=False)
        with patch("atk_control.worker.discover", return_value=[]):
            worker._run()
        self.assertIn("live", controller.calls)
        self.assertNotIn("full", controller.calls)
        self.assertFalse(worker._force_live)

    def test_idle_wait_uses_the_next_deadline(self) -> None:
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        controller = _ReadController()
        worker._controller = controller
        worker._store_state(MouseState())
        worker._last_path_check = time.monotonic() - 0.75
        worker._last_emit = time.monotonic()
        wait = worker._idle_wait()
        self.assertGreater(wait, 0.1)
        self.assertLess(wait, 0.4)
        worker.submit("polling", 500)
        self.assertEqual(worker._idle_wait(), 0.0)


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
        self.assertEqual(self.states[0].model_name, "MAD R +")
        self.assertEqual(self.states[0].polling_rate, 8000)

    def test_demo_state_uses_the_capability_resolver(self) -> None:
        state = self.states[0]
        self.assertEqual(state.support, "verified")
        self.assertFalse(state.read_only)
        self.assertTrue(state.feature_access)
        self.assertTrue(state.can_write("angle"))
        self.assertEqual(state.feature_access["lighting"], "writable")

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

    def test_ultra_long_range(self) -> None:
        self.assertFalse(self.worker.state.ultra_long_range)
        self.assertTrue(self.worker.state.ultra_long_range_checked)
        self.worker.submit("ultra_long_range", True)
        self.assertTrue(self.worker.state.ultra_long_range)
        self.assertEqual(self.worker.state.ultra_long_range_reply_length, 10)

    def test_profile(self) -> None:
        self.worker.submit("profile", 3)
        self.assertEqual(self.worker.state.profile, 3)

    def test_demo_device_picker(self) -> None:
        devices = self.worker.available_devices()
        self.assertEqual(len(devices), 1)
        self.assertEqual(self.worker.device_path, "/dev/hidraw-demo")
        self.worker.select_device("/dev/hidraw-demo")

    def test_demo_guarded_transition_matches_the_worker_contract(self) -> None:
        outcomes = []
        self.assertTrue(self.worker.can_switch_profiles)
        self.assertTrue(self.worker.request_profile_transition(
            session_id="demo-start",
            action="start",
            target=4,
            generation=self.worker.generation,
            source="manual",
            callback=outcomes.append,
        ))
        self.assertEqual(self.worker.state.profile, 4)
        self.assertEqual(outcomes[-1].status, "applied")
        self.assertEqual(outcomes[-1].baseline_profile, 2)
        self.assertTrue(outcomes[-1].write_attempted)
        self.assertTrue(self.worker.request_profile_transition(
            session_id="demo-start",
            action="restore",
            target=2,
            expected_current=4,
            generation=self.worker.generation,
            source="manual",
            callback=outcomes.append,
        ))
        self.assertEqual(self.worker.state.profile, 2)
        self.assertEqual(outcomes[-1].status, "applied")
        self.assertFalse(self.worker.request_profile_transition(
            session_id="demo-bad",
            action="restore",
            target=1,
            expected_current=None,
            generation=self.worker.generation,
            source="manual",
            callback=outcomes.append,
        ))

    def test_demo_submit_reports_manual_intent(self) -> None:
        methods = []
        self.worker.on_manual_intent = methods.append
        self.worker.submit("polling", 4000)
        self.assertEqual(methods, ["polling"])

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
