from __future__ import annotations

import os
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from atk_control import devices, session_recovery
from atk_control.protocol import DeviceInfo
from atk_control.state import MouseState
from atk_control.worker import AutomationOutcome, DeviceWorker


class _AutomationController:
    def __init__(self) -> None:
        self.path = "/dev/hidraw-auto"
        self.info = SimpleNamespace(is_receiver=False)
        self.read_only = False
        self.caps = devices.default_capabilities()
        self.profile = 1
        self._state_profile = 1
        self.banks = {
            1: MouseState(profile=1, polling_rate=1000, stages=[(800, 800)], stage_count=1),
            2: MouseState(profile=2, polling_rate=2000, stages=[(800, 800), (1600, 1600)], stage_count=2),
            3: MouseState(profile=3, polling_rate=4000, stages=[(400, 400)], stage_count=1),
        }
        for state in self.banks.values():
            state.cid, state.mid = 2, 54
            state.feature_access = {"profile": "writable"}
        self.calls: list[tuple] = []
        self.next_profile: int | None = None
        self.read_hook = None

    @property
    def state(self) -> MouseState:
        return self.banks[self._state_profile]

    @state.setter
    def state(self, value: MouseState) -> None:
        self.banks[self._state_profile] = value

    def read_full(self) -> MouseState:
        self.calls.append(("read", self.profile))
        self._state_profile = self.profile
        state = self.state
        if self.read_hook is not None:
            self.read_hook(self)
        return state

    def read_live(self) -> MouseState:
        return self.state

    def _confirm_profile(self) -> int:
        self.calls.append(("confirm", self.profile))
        return self.profile

    def set_profile(self, profile: int) -> int:
        self.calls.append(("set_profile", profile))
        self.profile = profile
        self._state_profile = profile
        return profile

    def set_polling(self, hertz: int) -> int:
        self.calls.append(("polling", hertz))
        return hertz

    def commit_settings(self) -> None:
        self.calls.append(("commit", self.profile))

    def close(self) -> None:
        self.calls.append(("close",))


class AutomationWorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.temp.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.controller = _AutomationController()
        self.worker = DeviceWorker(
            lambda *_: None,
            lambda *_: None,
        )
        self.worker._controller = self.controller
        self.worker._store_state(self.controller.state)
        self.outcomes: list[AutomationOutcome] = []
        self.manual: list[str] = []
        self.worker.on_manual_intent = lambda method: self.manual.append(method)

    def _request(
        self,
        action: str,
        target: int,
        expected_current: int | None = None,
        *,
        source: str = "manual",
    ) -> bool:
        return self.worker.request_profile_transition(
            session_id="session",
            action=action,
            target=target,
            expected_current=expected_current,
            generation=self.worker.generation,
            source=source,
            callback=self.outcomes.append,
        )

    def _pair(self, rf_id="AA BB CC"):
        controller = self.controller
        controller.info.is_receiver = True
        controller.transport = SimpleNamespace(
            read_identity=lambda: (2, 54),
            receiver_online=lambda: {"online": True, "rf_id": rf_id},
        )
        for key, state in controller.banks.items():
            controller.banks[key] = replace(
                state, vendor_id=0x373b, product_id=0x1040, receiver_pid=0x1040,
                via_receiver=True, rf_id=rf_id,
            )

    def _wire(self, unique_id="WIRED-1"):
        controller = self.controller
        controller.info = DeviceInfo(
            path=controller.path,
            vendor_id=0x373B,
            product_id=0x0002,
            product_name="MAD R +",
            unique_id=unique_id,
        )
        for key, state in controller.banks.items():
            controller.banks[key] = replace(
                state,
                vendor_id=0x373B,
                product_id=0x0002,
                via_receiver=False,
                wired=True,
                receiver_pid=None,
                rf_id="",
            )

    def test_linked_games_require_reliable_identity(self):
        self._pair("")
        self.worker._store_state(self.controller.state)
        self.assertFalse(self.worker.request_profile_transition(
            session_id="a", action="start", target=2, source="linked",
            callback=self.outcomes.append,
        ))

    def test_auto_requires_reliable_identity(self):
        self._pair("")
        self.worker._store_state(self.controller.state)
        self.assertFalse(self.worker.request_profile_transition(
            session_id="a", action="start", target=2, source="gamemode",
            callback=self.outcomes.append,
        ))

    def test_auto_rejects_placeholder_wired_identifiers(self):
        for serial in ("000000000000", "FFFF-FFFF-FFFF", "unknown"):
            with self.subTest(serial=serial):
                self._wire(serial)
                self.worker._store_state(self.controller.state)
                self.assertFalse(self._request("start", 2, source="gamemode"))

    def test_same_model_wired_replacement_blocks_start(self):
        self._wire("WIRED-1")
        self.worker._store_state(self.controller.state)
        self.assertTrue(self._request("start", 2, source="gamemode"))
        self.controller.info.unique_id = "WIRED-2"
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "stale")
        self.assertFalse(self.outcomes[-1].write_attempted)
        self.assertNotIn(("set_profile", 2), self.controller.calls)

    def test_receiver_info_blocks_dongle_serial_identity(self):
        controller = self.controller
        controller.info = DeviceInfo(
            path=controller.path,
            vendor_id=0x373B,
            product_id=0x1040,
            product_name="MAD 8K dongle",
            unique_id="DONGLE-SERIAL",
        )
        for key, state in controller.banks.items():
            controller.banks[key] = replace(
                state,
                vendor_id=0x373B,
                product_id=0x1040,
                via_receiver=False,
                wired=False,
                receiver_pid=None,
                rf_id="",
            )
        self.worker._store_state(controller.state)
        self.assertFalse(self._request("start", 2, source="gamemode"))

    def test_stale_rule_cannot_target_a_new_pairing(self):
        self._pair()
        expected = self.worker._identity(self.controller, self.controller.state)
        self._pair("DD EE FF")
        self.worker._store_state(self.controller.state)
        self.assertFalse(self.worker.request_profile_transition(
            session_id="a", action="start", target=2, source="gamemode",
            expected_identity=expected, callback=self.outcomes.append,
        ))

    def test_same_model_swap_blocks_start(self):
        self._pair()
        self.worker._store_state(self.controller.state)
        self.assertTrue(self._request("start", 2))
        self._pair("DD EE FF")
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "stale")
        self.assertFalse(self.outcomes[-1].write_attempted)
        self.assertNotIn(("set_profile", 2), self.controller.calls)

    def test_same_model_swap_blocks_restore_and_preserves_record(self):
        self._pair()
        self.worker._store_state(self.controller.state)
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "applied")
        self.assertTrue(self._request("restore", 1, 2))
        self._pair("DD EE FF")
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "stale")
        self.assertTrue(session_recovery.record_exists())
        self.assertNotIn(("set_profile", 1), self.controller.calls)

    def test_pairing_lost_after_baseline_blocks_write(self):
        self._pair()
        self.worker._store_state(self.controller.state)
        self.assertTrue(self._request("start", 2))
        self.controller.transport.receiver_online = lambda: None
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "stale")
        self.assertFalse(session_recovery.record_exists())
        self.assertNotIn(("set_profile", 2), self.controller.calls)

    def test_unresolved_access_blocks_write(self):
        self.controller.state.feature_access = {}
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "unavailable")
        self.assertFalse(self.outcomes[-1].write_attempted)

    def test_probe_does_not_cancel_queued_or_inflight_switch(self):
        self.controller.probe_features = lambda **kwargs: True
        self.worker.submit("probe_ultra_long_range")
        self.assertTrue(self._request("start", 2))
        self.worker.submit("probe_ultra_long_range")
        self.worker._apply_pending()
        self.controller.read_hook = lambda _: self.worker.submit("probe_ultra_long_range")
        self.worker._apply_automation()
        self.assertEqual(self.manual, [])
        self.assertEqual(self.outcomes[-1].status, "applied")
        self.assertFalse(self.outcomes[-1].interference)

    def test_start_switches_and_reports_the_actual_baseline(self) -> None:
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        outcome = self.outcomes[-1]
        self.assertEqual(outcome.status, "applied")
        self.assertEqual((outcome.baseline_profile, outcome.target_profile, outcome.current_profile), (1, 2, 2))
        self.assertTrue(outcome.write_attempted)
        self.assertEqual(self.controller.profile, 2)
        self.assertEqual(self.worker.state.profile, 2)
        self.assertEqual([call for call in self.controller.calls if call[0] == "commit"], [])
        self.assertEqual(self.manual, [])

    def test_start_at_target_is_a_zero_write_noop(self) -> None:
        self.controller.profile = 2
        self.controller._state_profile = 2
        self.worker._store_state(self.controller.state)
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        outcome = self.outcomes[-1]
        self.assertEqual(outcome.status, "already_active")
        self.assertFalse(outcome.write_attempted)
        self.assertNotIn(("set_profile", 2), self.controller.calls)
        self.assertEqual(self.controller.profile, 2)

    def test_restore_returns_to_the_starting_bank(self) -> None:
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        self.assertTrue(self._request("restore", 1, expected_current=2))
        self.worker._apply_automation()
        outcome = self.outcomes[-1]
        self.assertEqual(outcome.status, "applied")
        self.assertEqual((outcome.baseline_profile, outcome.current_profile), (1, 1))
        self.assertEqual(self.controller.profile, 1)
        self.assertEqual([call for call in self.controller.calls if call[0] == "commit"], [])

    def test_restore_after_manual_profile_change_does_not_write(self) -> None:
        self.controller.profile = 3
        self.controller._state_profile = 3
        self.worker._store_state(self.controller.state)
        self.assertTrue(self._request("restore", 1, expected_current=2))
        self.worker._apply_automation()
        outcome = self.outcomes[-1]
        self.assertEqual(outcome.status, "manual_override")
        self.assertFalse(outcome.write_attempted)
        self.assertNotIn(("set_profile", 1), self.controller.calls)
        self.assertEqual(self.controller.profile, 3)

    def test_restore_when_already_restored_is_a_zero_write_noop(self) -> None:
        self.controller.profile = 1
        self.controller._state_profile = 1
        self.worker._store_state(self.controller.state)
        self.assertTrue(self._request("restore", 1, expected_current=2))
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "already_restored")
        self.assertFalse(self.outcomes[-1].write_attempted)
        self.assertNotIn(("set_profile", 1), self.controller.calls)

    def test_manual_submit_cancels_a_queued_request_without_a_write(self) -> None:
        self.assertTrue(self._request("start", 2))
        self.worker.submit("polling", 500)
        self.assertEqual(self.outcomes[-1].status, "cancelled")
        self.assertEqual(self.manual, ["polling"])
        self.worker._apply_automation()
        self.assertEqual(self.controller.profile, 1)
        self.assertNotIn(("set_profile", 2), self.controller.calls)
        self.assertEqual(len(self.outcomes), 1)

    def test_active_request_aborts_on_cancellation_before_switch(self) -> None:
        def cancel(controller) -> None:
            controller.read_hook = None
            self.worker.cancel_automation()

        self.controller.read_hook = cancel
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "cancelled")
        self.assertFalse(self.outcomes[-1].write_attempted)
        self.assertEqual(self.controller.profile, 1)
        self.assertNotIn(("set_profile", 2), self.controller.calls)

    def test_request_is_refused_while_manual_edits_are_queued(self) -> None:
        self.worker.submit("polling", 500)
        self.assertFalse(self._request("start", 2))
        self.assertEqual(self.worker._pending[0].method, "polling")

    def test_request_is_refused_when_read_only_profile_switch_is_unavailable(self) -> None:
        self.controller.read_only = True
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "unavailable")
        self.assertNotIn(("set_profile", 2), self.controller.calls)

    def test_generation_change_is_reported_as_stale(self) -> None:
        self.assertTrue(self._request("start", 2))
        self.worker._generation += 1
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "stale")
        self.assertNotIn(("set_profile", 2), self.controller.calls)

    def test_start_records_the_baseline_before_the_write(self) -> None:
        snapshots: list[tuple[dict, int, bool]] = []

        def capture(**kwargs) -> bool:
            snapshots.append((
                kwargs,
                self.controller.profile,
                any(call[0] == "set_profile" for call in self.controller.calls),
            ))
            return True

        with patch.object(session_recovery, "write_record", side_effect=capture):
            self.assertTrue(self._request("start", 2))
            self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "applied")
        self.assertEqual(snapshots[0][0]["baseline"], 1)
        self.assertEqual(snapshots[0][0]["target"], 2)
        self.assertEqual(snapshots[0][1], 1)
        self.assertFalse(snapshots[0][2])

    def test_start_is_not_performed_if_the_recovery_record_cannot_be_written(self) -> None:
        with patch.object(session_recovery, "write_record", return_value=False):
            self.assertTrue(self._request("start", 2))
            self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "failed")
        self.assertFalse(self.outcomes[-1].write_attempted)
        self.assertEqual(self.controller.profile, 1)
        self.assertNotIn(("set_profile", 2), self.controller.calls)

    def test_successful_restore_clears_the_recovery_record(self) -> None:
        self.assertTrue(session_recovery.write_record(
            session_id="session",
            enrollment_id=None,
            source="manual",
            baseline=1,
            target=2,
            generation=0,
        ))
        self.controller.profile = 2
        self.controller._state_profile = 2
        self.worker._store_state(self.controller.state)
        self.assertTrue(self._request("restore", 1, expected_current=2))
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "applied")
        self.assertIsNone(session_recovery.load_record())

    def test_guard_failure_after_a_manual_physical_switch_does_not_write(self) -> None:
        def change(controller) -> None:
            controller.read_hook = None
            controller.profile = 3

        # Baseline read advances an external physical switch.  The guard must
        # notice because _confirm_profile reports the new bank.
        self.controller.read_hook = change
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "manual_override")
        self.assertFalse(self.outcomes[-1].write_attempted)
        self.assertNotIn(("set_profile", 2), self.controller.calls)


if __name__ == "__main__":
    unittest.main()
