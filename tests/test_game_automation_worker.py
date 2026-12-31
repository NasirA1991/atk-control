from __future__ import annotations

import os
import tempfile
import unittest
from dataclasses import replace
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import patch

from atk_control import devices, session_recovery
from atk_control.controller import StaleSession
from atk_control.protocol import DeviceInfo, ProtocolError
from atk_control.state import MouseState
from atk_control.view_state import FORCE_STATE_REFRESH, state_needs_redraw, state_signature
from atk_control.worker import AutomationOutcome, DeviceWorker, RequestGuard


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

    def test_same_model_swap_invalidates_edits_across_missing_rf_id(self):
        self._pair()
        self.worker._store_state(self.controller.state)
        generation = self.worker.generation
        guard = RequestGuard(generation, 1, 1)
        with patch("atk_control.worker.os.path.exists", return_value=True):
            self._pair("")
            self.assertTrue(self.worker._poll(force_full=True))
            self.assertEqual(self.worker.generation, generation)
            self.worker.submit("polling", 500, guard=guard)
            self._pair("DD EE FF")
            self.assertTrue(self.worker._poll())
        self.assertGreater(self.worker.generation, generation)
        self.worker.submit("polling", 4000, guard=guard)
        self.worker._apply_pending()
        self.assertFalse([c for c in self.controller.calls if c[0] == "polling"])

    def test_verified_refresh_rejects_same_model_swap(self):
        self._pair()
        self.worker._store_state(self.controller.state)
        self._pair("DD EE FF")
        with self.assertRaises(StaleSession):
            self.worker._verified_refresh(self.controller)

    def test_swap_during_switch_invalidates_guard_before_poll(self):
        self._pair()
        self.worker._store_state(self.controller.state)
        generation = self.worker.generation
        self.assertTrue(self._request("start", 2))
        self.controller.banks[2].rf_id = "DD EE FF"
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "stale")
        self.assertTrue(self.outcomes[-1].write_attempted)
        self.assertGreater(self.worker.generation, generation)
        self.controller.profile = 1
        self._pair("DD EE FF")
        with patch("atk_control.worker.os.path.exists", return_value=True):
            self.assertTrue(self.worker._poll(force_full=True))
        self.worker.submit("polling", 4000, guard=RequestGuard(generation, 1, 1))
        self.worker._apply_pending()
        self.assertNotIn(("polling", 4000), self.controller.calls)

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

    def _race_edit(self, action, guarded, *, verifying=False):
        self._wire()
        self.worker._store_state(self.controller.state)
        if action == "restore":
            self.assertTrue(self._request("start", 2, source="linked"))
            self.worker._apply_automation()
            self.assertTrue(self._request("restore", 1, 2, source="linked"))
        else:
            self.assertTrue(self._request("start", 2, source="linked"))
        entered, resume = Event(), Event()
        original = self.controller.set_profile
        generation = self.worker.generation
        state = self.worker.state
        guard = RequestGuard(generation, state.profile, state.stage_count) if guarded else None
        notices = []
        self.worker.on_toast = notices.append

        def paused(profile):
            entered.set()
            if not resume.wait(5):
                raise TimeoutError
            return original(profile)

        if verifying:
            def pause_read(controller):
                if controller.profile != state.profile:
                    entered.set()
                    if not resume.wait(5):
                        raise TimeoutError
            self.controller.read_hook = pause_read
        else:
            self.controller.set_profile = paused
        thread = Thread(target=self.worker._apply_automation)
        thread.start()
        try:
            self.assertTrue(entered.wait(3))
            self.worker.submit("polling", 4000, guard=guard)
        finally:
            resume.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.worker._apply_pending()
        self.assertFalse([c for c in self.controller.calls if c[0] in ("polling", "commit")])
        self.assertTrue(notices)
        self.assertEqual(self.worker.generation, generation)
        self.assertEqual(self.outcomes[-1].status, "applied")
        self.assertFalse(self.outcomes[-1].interference)
        self.assertEqual(session_recovery.record_exists(), action == "start")

    def test_unguarded_edit_during_linked_start(self):
        self._race_edit("start", False)

    def test_guarded_edit_during_linked_restore(self):
        self._race_edit("restore", True)

    def test_guarded_edit_during_post_write_read(self):
        self._race_edit("start", True, verifying=True)

    def test_regular_poll_retries_full_read_after_failed_refreshes(self):
        def fail_after_switch(controller):
            if controller.profile == 2:
                raise ProtocolError("timeout")

        self.controller.read_hook = fail_after_switch
        self.assertTrue(self._request("start", 2))
        with self.assertLogs("atk_control.worker", level="ERROR"):
            self.worker._apply_automation()
        with patch("atk_control.worker.os.path.exists", return_value=True):
            with self.assertLogs("atk_control.worker", level="WARNING"):
                for _ in range(3):
                    self.assertFalse(self.worker._poll(force_full=True))
            self.worker._force_full = False  # _run has exhausted its retry budget.
            self.assertFalse(self._request("restore", 1, 2))
            self.controller.read_hook = None
            with patch.object(self.controller, "read_live") as live:
                self.assertTrue(self.worker._poll())
                live.assert_not_called()
        self.assertEqual(self.worker.state.profile, 2)
        self.assertTrue(self._request("restore", 1, 2))

    def test_recovery_repaints_refused_edit_even_when_profile_is_unchanged(self):
        displayed = state_signature(self.worker.state)
        self.worker.submit("profile", 2)
        with (
            patch.object(self.controller, "set_profile", side_effect=ProtocolError("timeout")),
            patch.object(self.controller, "read_full", side_effect=ProtocolError("offline")),
            self.assertLogs("atk_control.worker", level="ERROR"),
        ):
            self.worker._apply_pending()
        self.worker.submit("polling", 500)
        self.assertFalse(self.worker._pending)
        self.worker._force_full = False  # Forced retries exhausted.
        updates = []
        self.worker.on_state = lambda state, changed: updates.append((state_signature(state), changed))
        with patch("atk_control.worker.os.path.exists", return_value=True):
            self.assertTrue(self.worker._poll())
            self.assertTrue(self.worker._poll())
        (recovered, changes), (live, live_changes) = updates
        self.assertEqual(recovered, displayed)
        self.assertTrue(state_needs_redraw(recovered, displayed, changes))
        self.assertFalse(state_needs_redraw(live, recovered, live_changes))

    def test_stale_guard_refusal_repaints_after_forced_refresh_retries_exhausted(self):
        self.assertFalse(self.worker._profile_unverified)
        displayed = state_signature(self.worker.state)
        notices = []
        self.worker.on_toast = notices.append
        stale_guard = RequestGuard(
            self.worker.generation - 1,
            self.worker.state.profile,
            self.worker.state.stage_count,
        )
        self.worker.submit("polling", 500, guard=stale_guard)
        self.assertFalse(self.worker._pending)
        self.assertTrue(self.worker._force_full)
        self.assertIn("stale edit", notices[-1])
        with patch("atk_control.worker.os.path.exists", return_value=True):
            with (
                patch.object(self.controller, "read_full", side_effect=ProtocolError("timeout")),
                self.assertLogs("atk_control.worker", level="WARNING"),
            ):
                for _ in range(3):
                    self.assertFalse(self.worker._poll(force_full=True))
            self.worker._force_full = False  # _run() clears this after 3 failures.
            self.worker._query_misses = 0
            updates = []
            self.worker.on_state = lambda state, changed: updates.append(
                (state_signature(state), changed)
            )
            self.assertTrue(self.worker._poll())
            self.assertTrue(self.worker._poll())
        (recovered, changes), (live, live_changes) = updates
        self.assertEqual(recovered, displayed)
        self.assertTrue(state_needs_redraw(recovered, displayed, changes))
        self.assertFalse(state_needs_redraw(live, recovered, live_changes))

    def test_failed_forced_refresh_repaints_once_on_recovery(self):
        changes = []
        self.worker.on_state = lambda _state, changed: changes.append(changed)
        with patch("atk_control.worker.os.path.exists", return_value=True):
            with patch.object(self.controller, "read_full", side_effect=ProtocolError("offline")):
                for _ in range(3):
                    self.assertFalse(self.worker._poll(force_full=True))
            self.assertTrue(self.worker._poll())
            self.assertTrue(self.worker._poll())
        self.assertIn(FORCE_STATE_REFRESH, changes[0])
        self.assertNotIn(FORCE_STATE_REFRESH, changes[1])

    def test_pending_repaint_survives_failed_state_callback_until_success(self):
        displayed = state_signature(self.worker.state)
        stale_guard = RequestGuard(
            self.worker.generation - 1,
            self.worker.state.profile,
            self.worker.state.stage_count,
        )
        self.worker.submit("polling", 500, guard=stale_guard)
        self.worker._force_full = False
        calls = {"count": 0}
        updates = []

        def flaky_on_state(state, changed):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("transient ui error")
            updates.append((state_signature(state), changed))

        self.worker.on_state = flaky_on_state
        with patch("atk_control.worker.os.path.exists", return_value=True):
            with self.assertLogs("atk_control.worker", level="ERROR"):
                self.assertTrue(self.worker._poll())
            self.assertTrue(self.worker._poll())
            self.assertTrue(self.worker._poll())
        (recovered, changes), (live, live_changes) = updates
        self.assertEqual(recovered, displayed)
        self.assertTrue(state_needs_redraw(recovered, displayed, changes))
        self.assertFalse(state_needs_redraw(live, recovered, live_changes))

    def test_partial_verification_and_live_state_do_not_reopen_edits(self):
        self.controller.banks[2].profile = None
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "failed")
        self.assertTrue(self.worker._force_full)
        self.assertTrue(self.worker._profile_unverified)
        self.worker._store_state(replace(self.controller.state, profile=2))
        self.assertFalse(self._request("restore", 1, 2))
        self.worker.submit("polling", 500)
        self.assertFalse(self.manual)

    def test_manual_timeout_refuses_old_edits_until_confirmed(self):
        guard = RequestGuard(self.worker.generation, 1, 1)
        notices = []
        self.worker.on_toast = notices.append
        self.worker.submit("profile", 2, guard=guard)
        with patch.object(self.controller, "read_full", side_effect=ProtocolError("timeout")):
            self.worker._apply_pending()
        self.worker.submit("polling", 500, guard=guard)
        self.assertIn("Profile not confirmed yet", notices[-1])
        self.assertEqual(self.manual, ["profile"])
        self.assertFalse(self._request("start", 3))
        self.worker._apply_pending()
        self.assertNotIn(("polling", 500), self.controller.calls)
        self.assertNotIn(("close",), self.controller.calls)
        with patch("atk_control.worker.os.path.exists", return_value=True):
            self.assertTrue(self.worker._poll(force_full=True))
        self.assertTrue(self._request("start", 3))

    def test_edit_queued_just_before_manual_write_cannot_run_after_timeout(self):
        guard = RequestGuard(self.worker.generation, 1, 1)
        switch = self.worker._switch_profile

        def enqueue_then_switch(*args):
            self.worker.submit("polling", 500, guard=guard)
            return switch(*args)

        self.worker.submit("profile", 2, guard=guard)
        with patch.object(self.worker, "_switch_profile", enqueue_then_switch), patch.object(
            self.controller, "read_full", side_effect=ProtocolError("timeout")
        ):
            self.worker._apply_pending()
        self.assertEqual(self.manual, ["profile", "polling"])
        self.worker._apply_pending()
        self.assertNotIn(("polling", 500), self.controller.calls)
        self.assertNotIn(("close",), self.controller.calls)
        self.assertFalse(self.worker._pending)

    def test_manual_os_error_recovers_baseline(self):
        self.worker.submit("profile", 2)
        with patch.object(self.controller, "set_profile", side_effect=OSError("failed")):
            self.worker._apply_pending()
        self.assertIn(("read", 1), self.controller.calls)
        self.assertTrue(self.worker._force_full)
        self.assertTrue(self._request("start", 3))

    def test_failed_recovery_reports_unknown_profile(self):
        self.assertTrue(self._request("start", 2))
        with patch.object(self.controller, "set_profile", side_effect=OSError("failed")), patch.object(
            self.controller, "read_full", side_effect=[self.controller.state, ProtocolError("timeout")]
        ), self.assertLogs("atk_control.worker", level="ERROR"):
            self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "failed")
        self.assertIsNone(self.outcomes[-1].current_profile)

    def test_failed_verification_blocks_edits_until_full_refresh(self):
        def fail_after_switch(controller):
            if controller.profile == 2:
                raise OSError("verification interrupted")

        self.controller.read_hook = fail_after_switch
        self.assertTrue(self._request("start", 2))
        with self.assertLogs("atk_control.worker", level="ERROR"):
            self.worker._apply_automation()
        self.assertEqual(self.outcomes[-1].status, "failed")
        self.assertFalse(self._request("restore", 1, 2))
        self.worker.submit("polling", 500)
        self.worker._apply_pending()
        self.assertNotIn(("polling", 500), self.controller.calls)
        self.controller.read_hook = None
        with patch("atk_control.worker.os.path.exists", return_value=True):
            self.assertTrue(self.worker._poll(force_full=True))
        self.worker.submit("polling", 500)
        self.worker._apply_pending()
        self.assertIn(("polling", 500), self.controller.calls)

    def test_late_edit_from_previous_profile_does_not_abandon_session(self):
        guard = RequestGuard(self.worker.generation, 1, 1)
        self.assertTrue(self._request("start", 2))
        self.worker._apply_automation()
        self.worker.submit("polling", 500, guard=guard)
        self.worker._apply_pending()
        self.assertFalse(self.manual)
        self.assertNotIn(("polling", 500), self.controller.calls)
        self.assertTrue(session_recovery.record_exists())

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
