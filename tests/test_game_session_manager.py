from __future__ import annotations

import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from atk_control import session_recovery
from atk_control.game_detection import (
    TITLE_WATCHING,
    TitleDetectionController,
    TitleDetectionRule,
    TitleLink,
    TitleObservation,
    match_title_links,
)
from atk_control.game_mode import (
    GAMEMODE_ACTIVE,
    GAMEMODE_INACTIVE,
    GAMEMODE_UNAVAILABLE,
    GAMEMODE_UNKNOWN,
    GameModeObservation,
)
from atk_control.game_profiles import DeviceIdentity
from atk_control.game_session import (
    END_DEBOUNCE_SECONDS,
    SETTLE_SECONDS,
    START_DEBOUNCE_SECONDS,
    AutoRule,
    GameSessionManager,
)
from atk_control.state import MouseState
from atk_control.worker import AutomationOutcome, DeviceWorker


class _Scheduler:
    def __init__(self) -> None:
        self.now = 0.0
        self.timers: dict[int, tuple[float, object]] = {}
        self.next_token = 1

    def schedule(self, seconds: float, callback) -> int:
        token = self.next_token
        self.next_token += 1
        self.timers[token] = (self.now + seconds, callback)
        return token

    def cancel(self, token) -> None:
        self.timers.pop(int(token), None)

    def advance(self, seconds: float) -> None:
        target = self.now + seconds
        while True:
            due = [
                (when, token)
                for token, (when, _callback) in self.timers.items()
                if when <= target
            ]
            if not due:
                break
            when, token = min(due)
            self.now = when
            callback = self.timers.pop(token)[1]
            callback()
        self.now = target


class _Observer:
    def __init__(self) -> None:
        self.on_change = None
        self.running = False
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1
        self.running = True
        self.emit("connecting")

    def stop(self) -> None:
        self.running = False
        self.stopped += 1

    def emit(self, state: str, *, version: int = 4, reason: str = "") -> None:
        if self.on_change is not None:
            self.on_change(GameModeObservation(state, version, reason))


class _TitleObserver:
    def __init__(self, callback) -> None:
        self.callback = callback
        self.running = False
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1
        self.running = True

    def stop(self) -> None:
        self.stopped += 1
        self.running = False

    def emit(self, state: str, running=()) -> None:
        self.callback(TitleObservation(
            state, frozenset(running), eligible=frozenset(running)
        ))


class _Worker:
    def __init__(self) -> None:
        self.generation = 1
        self.can_switch_profiles = True
        self.profile = 1
        self.on_manual_intent = None
        self.requests: list[SimpleNamespace] = []
        self.cancelled: list[object] = []
        self.refuse = False

    def request_profile_transition(
        self,
        *,
        session_id,
        action,
        target,
        expected_current,
        generation,
        enrollment_id,
        source,
        expected_identity,
        callback,
    ) -> bool:
        if self.refuse:
            return False
        request = SimpleNamespace(
            session_id=session_id,
            action=action,
            target=target,
            expected_current=expected_current,
            generation=generation,
            enrollment_id=enrollment_id,
            source=source,
            callback=callback,
        )
        self.requests.append(request)
        return True

    def cancel_automation(self, request_id=None) -> bool:
        self.cancelled.append(request_id)
        return True

    def _write(self, request: SimpleNamespace, baseline: int) -> None:
        session_recovery.write_record(
            session_id=request.session_id,
            enrollment_id=request.enrollment_id,
            source=request.source,
            baseline=baseline,
            target=request.target,
            generation=request.generation or 0,
        )

    def complete(
        self,
        status: str = "applied",
        *,
        baseline: int | None = None,
        write_attempted: bool | None = None,
        interference: bool = False,
        reason: str = "",
    ) -> None:
        request = self.requests.pop(0)
        if request.action == "start":
            if baseline is None:
                baseline = self.profile
            if status == "applied":
                self._write(request, baseline)
                self.profile = request.target
                write_attempted = True if write_attempted is None else write_attempted
                current = request.target
            elif status == "already_active":
                baseline = request.target
                write_attempted = False if write_attempted is None else write_attempted
                current = self.profile
            elif write_attempted:
                self._write(request, baseline)
                current = request.target
            else:
                write_attempted = False if write_attempted is None else write_attempted
                current = self.profile
        else:
            write_attempted = True if write_attempted is None else write_attempted
            if status in ("applied", "already_restored", "manual_override"):
                session_recovery.clear_if_session(request.session_id)
                if status == "applied":
                    self.profile = request.target
            baseline = request.target
            current = self.profile
        outcome = AutomationOutcome(
            request_id=uuid.uuid4().hex,
            session_id=request.session_id,
            action=request.action,
            status=status,
            target_profile=request.target,
            baseline_profile=baseline,
            current_profile=current,
            expected_current=request.expected_current,
            generation=request.generation,
            write_attempted=bool(write_attempted),
            interference=interference,
            reason=reason,
        )
        request.callback(outcome)


class GameSessionManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.temp.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.worker = _Worker()
        self.observer = _Observer()
        self.scheduler = _Scheduler()
        self.rule = AutoRule("e1", False, 2)
        self.views: list[object] = []
        self.notices: list[str] = []
        self.manager = GameSessionManager(
            worker=self.worker,
            rule_provider=lambda: self.rule,
            on_change=self.views.append,
            on_notice=self.notices.append,
            scheduler=self.scheduler,
            dispatcher=lambda callback: callback(),
            slot_label=lambda slot: f"P{slot}",
            observer=self.observer,
            clock=lambda: self.scheduler.now,
        )
        self.manager.on_link(True)

    def enable_auto(self) -> None:
        self.rule = AutoRule("e1", True, 2)
        self.manager.refresh_rule()

    def arm_auto(self) -> None:
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(SETTLE_SECONDS)
        self.assertEqual(self.manager.view.phase, "waiting")

    def start_auto(self) -> None:
        self.enable_auto()
        self.arm_auto()
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(len(self.worker.requests), 1)

    def finish_auto_start(self) -> None:
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "active")

    def titles(self, *ids, eligible=True, state="watching"):
        links = (TitleLink("steam", "73", "Steam", 3), TitleLink("file", "file:/a", "Local", 4))
        self.manager.on_titles(SimpleNamespace(
            link=True, running=frozenset(ids), match=match_title_links(ids, links),
            eligible=frozenset(ids) if eligible else frozenset(), state=state,
        ))

    def arm_titles(self):
        self.rule = AutoRule("e1", True, 2, source="linked")
        self.manager.refresh_rule()
        self.assertFalse(self.observer.running)
        self.titles()
        self.scheduler.advance(SETTLE_SECONDS)

    def test_linked_switch_uses_game_target_and_restores_after_last_exit(self):
        self.arm_titles()
        self.titles("73")
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(self.worker.requests[0].target, 3)
        self.finish_auto_start()
        self.assertEqual(self.manager.view.source, "linked")
        self.titles("73", "file:/a")
        self.titles("file:/a")
        self.scheduler.advance(10)
        self.assertFalse(self.worker.requests)
        self.titles()
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.worker.complete()
        self.assertEqual(self.worker.profile, 1)

    def test_linked_conflict_weak_signal_and_early_exit_never_start(self):
        self.arm_titles()
        self.titles("73")
        self.titles("73", "file:/a")
        self.titles("file:/a")
        self.scheduler.advance(10)
        self.titles()
        self.titles("73", eligible=False)
        self.scheduler.advance(10)
        self.titles()
        self.titles("73")
        self.titles()
        self.scheduler.advance(10)
        self.assertFalse(self.worker.requests)

    def test_conflict_cancels_queued_linked_request(self):
        self.arm_titles()
        self.titles("73")
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(len(self.worker.requests), 1)
        self.titles("73", "file:/a")
        self.assertTrue(self.worker.cancelled)
        self.worker.complete("cancelled")
        self.scheduler.advance(10)
        self.assertFalse(self.worker.requests)
        self.assertEqual(self.worker.profile, 1)

    def test_title_loss_is_not_an_exit(self):
        self.arm_titles()
        self.titles("file:/a")
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.finish_auto_start()
        self.titles(state="unknown")
        self.titles()
        self.scheduler.advance(10)
        self.assertFalse(self.worker.requests)
        self.assertEqual(self.worker.profile, 4)
        self.assertIsNotNone(self.manager.view.recovery)

    def test_suggestions_cannot_trigger_gamemode(self):
        self.enable_auto()
        self.arm_auto()
        self.titles("73")
        self.scheduler.advance(10)
        self.assertFalse(self.worker.requests)

    def test_range_probe_preserves_automatic_return(self):
        self.start_auto()
        self.finish_auto_start()
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker.on_manual_intent = self.manager.manual_intent
        worker.submit("probe_ultra_long_range", key="ultra_long_range_probe")
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.assertEqual([req.action for req in self.worker.requests], ["restore"])

    def test_keep_current_only_finishes_an_active_session_without_writing(self):
        self.assertFalse(self.manager.keep_current())
        self.assertTrue(self.manager.manual_start(target=3))
        self.assertFalse(self.manager.keep_current())
        self.worker.complete("applied")
        self.assertTrue(self.manager.keep_current())
        self.assertEqual(self.worker.profile, 3)
        self.assertEqual(self.worker.requests, [])
        self.assertIsNone(self.manager.view.recovery)
        self.assertEqual(self.manager.view.phase, "idle")

    def test_keep_current_cancels_scheduled_automatic_return(self):
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.assertTrue(self.manager.keep_current())
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.assertEqual(self.worker.requests, [])
        self.assertIsNone(self.manager.view.recovery)

    def test_manual_start_can_use_a_suggested_target(self):
        self.assertTrue(self.manager.manual_start(target=3))
        self.assertEqual(self.worker.requests[0].target, 3)
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "active")
        self.assertEqual(self.manager.view.source, "manual")
        self.assertEqual(self.manager.view.target, 3)
        self.assertEqual(self.manager.view.baseline, 1)
        self.assertEqual(self.manager.view.auto_target, 2)
        self.assertFalse(self.manager.manual_start(target=0))

    def test_enrollment_change_never_restores_to_new_mouse(self):
        self.start_auto()
        self.finish_auto_start()
        self.rule = AutoRule("e2", False, 3)
        self.manager.refresh_rule()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.assertEqual(self.worker.requests, [])
        self.assertEqual(self.manager.view.phase, "review")
        self.assertFalse(self.manager.restore_recovery())

    def test_auto_is_off_by_default_and_does_not_start_an_observer(self) -> None:
        self.assertFalse(self.observer.running)
        self.assertEqual(self.manager.view.phase, "idle")
        # Auto being off does not disable the explicit manual Start action.
        self.assertTrue(self.manager.view.can_start_manual)

    def test_initial_active_gamemode_never_triggers_switching(self) -> None:
        self.enable_auto()
        self.assertTrue(self.observer.running)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(10.0)
        self.assertEqual(self.worker.requests, [])
        self.assertEqual(self.manager.view.phase, "waiting")
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(SETTLE_SECONDS)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(len(self.worker.requests), 1)

    def test_settle_then_start_and_restore_after_overlap(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.assertEqual(self.worker.profile, 2)
        self.assertEqual(self.manager.view.source, "gamemode")
        self.assertEqual(self.manager.view.target, 2)
        self.assertEqual(self.manager.view.baseline, 1)
        self.assertTrue(self.manager.view.can_end)
        # Overlapping games keep the session; the end debounce is restarted
        # only after GameMode becomes inactive.
        self.observer.emit(GAMEMODE_INACTIVE)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.assertEqual(len(self.worker.requests), 0)
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS - 0.1)
        self.assertEqual(len(self.worker.requests), 0)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(10.0)
        self.assertEqual(len(self.worker.requests), 0)
        self.assertEqual(self.worker.profile, 2)
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.assertEqual(len(self.worker.requests), 1)
        self.worker.complete("applied")
        self.assertEqual(self.worker.profile, 1)
        self.assertEqual(self.manager.view.phase, "waiting")
        self.assertIsNone(self.manager.view.recovery)

    def test_source_loss_during_an_active_session_does_not_restore(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_UNKNOWN)
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertTrue(any("GameMode state is unknown" in note for note in self.notices))
        # The observer remains subscribed so it can observe a future recovery,
        # but automatic switching is paused until it re-establishes a baseline.
        self.assertTrue(self.observer.running)
        self.assertEqual(self.worker.requests, [])
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(SETTLE_SECONDS)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(10.0)
        self.assertEqual(self.worker.requests, [])

    def test_source_loss_during_start_is_never_followed_by_a_return(self) -> None:
        self.start_auto()
        self.observer.emit(GAMEMODE_UNKNOWN)
        self.assertEqual(len(self.worker.requests), 1)
        self.assertTrue(self.worker.requests[0].action == "start")
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertEqual(len(self.worker.requests), 0)

    def test_manual_start_and_end_with_a_manual_setting_edit(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.assertEqual(len(self.worker.requests), 1)
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "active")
        self.worker.on_manual_intent("polling")
        self.assertEqual(self.manager.view.phase, "active")
        self.assertTrue(self.manager.end_session())
        request = self.worker.requests[0]
        self.assertEqual(request.action, "restore")
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertEqual(self.worker.profile, 1)

    def test_manual_profile_change_ends_a_manual_session_without_restore(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.worker.profile = 3
        self.worker.on_manual_intent("profile")
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertEqual(self.worker.requests, [])
        self.assertIsNone(self.manager.view.recovery)

    def test_manual_intent_cancels_a_pending_auto_start_debounce(self) -> None:
        self.enable_auto()
        self.arm_auto()
        self.observer.emit(GAMEMODE_ACTIVE)
        self.worker.on_manual_intent("polling")
        self.scheduler.advance(START_DEBOUNCE_SECONDS + 1)
        self.assertEqual(self.worker.requests, [])

    def test_disable_auto_during_an_active_session_requests_a_restore(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.rule = AutoRule("e1", False, 2)
        self.manager.refresh_rule()
        self.assertFalse(self.observer.running)
        self.assertEqual(len(self.worker.requests), 1)
        self.assertEqual(self.worker.requests[0].action, "restore")
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertEqual(self.worker.profile, 1)

    def test_start_is_refused_when_the_target_is_already_active(self) -> None:
        self.worker.profile = 2
        self.enable_auto()
        self.arm_auto()
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.worker.complete("already_active")
        self.assertEqual(self.manager.view.phase, "waiting")
        self.assertIsNone(self.manager.view.recovery)
        self.assertIsNone(self.manager.view.source)

    def test_existing_recovery_blocks_starts_until_dismissed(self) -> None:
        session_recovery.write_record(
            session_id="old", enrollment_id="e1", source="gamemode",
            baseline=1, target=2, generation=1,
        )
        self.manager.refresh_recovery()
        self.assertEqual(self.manager.view.phase, "review")
        self.assertFalse(self.manager.manual_start())
        self.assertEqual(self.worker.requests, [])
        self.assertTrue(self.manager.dismiss_recovery())
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertFalse(session_recovery.record_exists())

    def test_recovery_restore_requires_an_explicit_action_and_clears_the_record(self) -> None:
        session_recovery.write_record(
            session_id="old", enrollment_id="e1", source="gamemode",
            baseline=1, target=2, generation=1,
        )
        self.worker.profile = 2
        self.manager.refresh_recovery()
        self.assertTrue(self.manager.restore_recovery())
        self.assertEqual(len(self.worker.requests), 1)
        self.assertEqual(self.worker.requests[0].action, "restore")
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertIsNone(self.manager.view.recovery)
        self.assertFalse(session_recovery.record_exists())

    def test_link_loss_preserves_the_record_and_never_auto_restores(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.manager.on_link(False)
        self.assertEqual(self.manager.view.phase, "review")
        self.assertEqual(self.manager.view.source, "gamemode")
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertFalse(self.observer.running)
        self.manager.on_link(True)
        self.assertEqual(self.manager.view.phase, "review")
        self.assertEqual(self.worker.requests, [])

    def test_unreadable_recovery_record_is_shown_and_can_only_be_dismissed(self) -> None:
        path = session_recovery.recovery_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not json", encoding="utf-8")
        self.manager.refresh_recovery()
        self.assertTrue(self.manager.view.recovery_unreadable)
        self.assertFalse(self.manager.restore_recovery())
        self.assertTrue(self.manager.dismiss_recovery())
        self.assertFalse(self.manager.view.recovery_unreadable)

    def test_manual_start_while_source_is_active_suppresses_auto_after_end(self) -> None:
        self.enable_auto()
        self.arm_auto()
        self.observer.emit(GAMEMODE_ACTIVE)
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.assertTrue(self.manager.end_session())
        self.worker.complete("applied")
        self.scheduler.advance(20.0)
        self.assertEqual(self.worker.requests, [])
        self.assertEqual(self.manager.view.phase, "waiting")

    def test_disabled_auto_leaves_a_manual_session_available(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.rule = AutoRule("e1", False, 2)
        self.manager.refresh_rule()
        self.assertEqual(self.manager.view.phase, "active")
        self.assertTrue(self.manager.end_session())
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "idle")

    def test_observer_start_is_not_repeated_and_only_one_timer_is_pending(self) -> None:
        self.enable_auto()
        self.enable_auto()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(0.5)
        self.assertLessEqual(len(self.scheduler.timers), 1)
        self.scheduler.advance(SETTLE_SECONDS)
        self.assertEqual(len(self.scheduler.timers), 0)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.assertEqual(len(self.scheduler.timers), 1)

    def test_worker_manual_intent_hook_is_installed(self) -> None:
        self.assertEqual(self.worker.on_manual_intent, self.manager.manual_intent)

    def test_refused_start_does_not_leave_a_session_or_restore_obligation(self) -> None:
        self.worker.refuse = True
        self.enable_auto()
        self.arm_auto()
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(self.manager.view.phase, "waiting")
        self.assertIsNone(self.manager.view.source)
        self.assertEqual(self.worker.requests, [])

    def test_unknown_or_unavailable_source_keeps_auto_paused(self) -> None:
        self.enable_auto()
        self.observer.emit(GAMEMODE_UNAVAILABLE, reason="missing")
        self.assertEqual(self.manager.view.phase, "waiting")
        self.assertFalse(self.manager.view.auto_start_scheduled)
        self.scheduler.advance(SETTLE_SECONDS)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(self.worker.requests, [])

    def test_repeated_game_cycles_do_not_accumulate_timers_or_observers(self) -> None:
        self.enable_auto()
        self.arm_auto()
        for _cycle in range(15):
            self.observer.emit(GAMEMODE_ACTIVE)
            self.scheduler.advance(START_DEBOUNCE_SECONDS)
            self.assertEqual(len(self.worker.requests), 1)
            self.worker.complete("applied")
            self.assertEqual(self.manager.view.phase, "active")
            self.observer.emit(GAMEMODE_INACTIVE)
            self.scheduler.advance(END_DEBOUNCE_SECONDS)
            self.assertEqual(len(self.worker.requests), 1)
            self.worker.complete("applied")
            self.assertEqual(self.manager.view.phase, "waiting")
            self.assertEqual(self.scheduler.timers, {})
            self.assertEqual(self.worker.requests, [])
            self.assertEqual(self.observer.started, 1)

    def test_close_stops_the_observer_and_releases_the_manual_hook(self) -> None:
        self.enable_auto()
        self.assertTrue(self.observer.running)
        self.manager.close()
        self.assertFalse(self.observer.running)
        self.assertIsNone(self.worker.on_manual_intent)
        self.assertEqual(self.scheduler.timers, {})
        self.assertEqual(self.worker.requests, [])

    def test_observer_toggle_is_bounded(self) -> None:
        for _cycle in range(10):
            self.enable_auto()
            self.assertTrue(self.observer.running)
            self.rule = AutoRule("e1", False, 2)
            self.manager.refresh_rule()
            self.assertFalse(self.observer.running)
            self.assertEqual(self.scheduler.timers, {})
        self.assertEqual(self.observer.stopped, 10)

    def test_missing_profile_switch_capability_blocks_manual_and_auto(self) -> None:
        self.worker.can_switch_profiles = False
        self.manager.on_link(True)
        self.assertFalse(self.manager.view.can_start_manual)
        self.assertFalse(self.manager.manual_start())
        self.enable_auto()
        self.assertFalse(self.manager.view.auto_enabled)
        self.assertEqual(self.observer.started, 0)
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(SETTLE_SECONDS)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertEqual(self.worker.requests, [])

    def test_manual_intent_during_pending_start_without_write_clears_record(self) -> None:
        self.start_auto()
        self.worker.on_manual_intent("polling")
        self.assertTrue(self.worker.cancelled)
        self.worker.complete("cancelled", write_attempted=False)
        self.assertEqual(self.manager.view.phase, "waiting")
        self.assertIsNone(self.manager.view.recovery)
        self.assertIsNone(session_recovery.load_record())

    def test_manual_intent_racing_an_applied_start_preserves_review(self) -> None:
        self.start_auto()
        self.worker.on_manual_intent("polling")
        self.worker.complete("applied")
        self.assertEqual(self.worker.profile, 2)
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNone(self.manager._session)
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertIsNotNone(session_recovery.load_record())

    def test_manual_intent_racing_a_completed_start_preserves_review(self) -> None:
        self.start_auto()
        self.worker.on_manual_intent("polling")
        self.worker.complete("applied", interference=True)
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNone(self.manager._session)
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertIsNotNone(session_recovery.load_record())

    def test_manual_intent_racing_a_failed_start_preserves_review(self) -> None:
        self.start_auto()
        self.worker.on_manual_intent("polling")
        self.worker.complete("failed", write_attempted=True, reason="readback failed")
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNone(self.manager._session)
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertIsNotNone(session_recovery.load_record())

    def test_manual_intent_racing_a_stale_start_preserves_review(self) -> None:
        self.start_auto()
        self.worker.on_manual_intent("polling")
        self.worker.complete("stale", write_attempted=True, reason="identity changed")
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNone(self.manager._session)
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertIsNotNone(session_recovery.load_record())

    def test_recovery_file_cannot_override_an_active_session(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.assertTrue(self.manager.view.can_end)
        self.assertTrue(self.manager.view.can_restore_recovery is False)
        self.assertTrue(self.manager.view.can_dismiss_recovery is False)

    def test_source_loss_during_an_auto_restore_goes_to_review(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.assertEqual(self.worker.requests[-1].action, "restore")
        self.observer.emit(GAMEMODE_UNKNOWN)
        self.worker.complete("cancelled")
        self.assertEqual(self.manager.view.phase, "review")
        self.assertAlmostEqual(self.worker.profile, 2)
        self.assertIsNotNone(self.manager.view.recovery)

    def test_failed_restore_never_retries_and_keeps_the_record(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.worker.complete("failed", write_attempted=True, reason="readback failed")
        self.assertEqual(self.manager.view.phase, "review")
        before = len(self.worker.requests)
        self.scheduler.advance(30.0)
        self.assertEqual(len(self.worker.requests), before)
        self.assertIsNotNone(session_recovery.load_record())

    def test_auto_disable_during_a_start_that_committed_requests_a_return(self) -> None:
        self.start_auto()
        self.rule = AutoRule("e1", False, 2)
        self.manager.refresh_rule()
        self.assertFalse(self.manager.view.auto_enabled)
        self.assertEqual(len(self.worker.requests), 1)
        self.assertTrue(self.worker.requests[0].action == "start")
        self.worker.complete("applied")
        self.assertEqual(len(self.worker.requests), 1)
        self.assertTrue(self.worker.requests[0].action == "restore")
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertEqual(self.worker.profile, 1)

    def test_auto_disable_during_a_start_that_did_not_write_never_restores(self) -> None:
        self.start_auto()
        self.rule = AutoRule("e1", False, 2)
        self.manager.refresh_rule()
        self.worker.complete("cancelled")
        self.assertEqual(self.worker.requests, [])
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertEqual(self.worker.profile, 1)

    def test_game_mode_return_during_auto_restore_cancels_the_return(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.worker.complete("cancelled")
        self.assertEqual(self.manager.view.phase, "active")
        self.assertEqual(self.worker.profile, 2)

    def test_recovery_without_enrollment_can_only_be_dismissed(self):
        self.worker.profile = 2
        for enrollment in (None, "", "  "):
            with self.subTest(enrollment=enrollment):
                self.assertTrue(session_recovery.write_record(
                    session_id="old", enrollment_id=enrollment, source="manual",
                    baseline=1, target=2, generation=1,
                ))
                self.manager.refresh_recovery()
                self.assertFalse(self.manager.view.can_restore_recovery)
                self.assertFalse(self.manager.restore_recovery())
                self.assertFalse(self.worker.requests)
                self.assertTrue(self.manager.dismiss_recovery())

    def test_restore_failure_does_not_clear_the_record(self) -> None:
        self.worker.profile = 2
        session_recovery.write_record(
            session_id="old", enrollment_id="e1", source="gamemode",
            baseline=1, target=2, generation=1,
        )
        self.manager.refresh_recovery()
        self.assertTrue(self.manager.restore_recovery())
        self.worker.complete("failed", write_attempted=False, reason="unavailable")
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(session_recovery.load_record())

    def test_recovery_restore_survives_source_loss_of_the_shared_signal(self) -> None:
        session_recovery.write_record(
            session_id="old", enrollment_id="e1", source="gamemode",
            baseline=1, target=2, generation=1,
        )
        self.worker.profile = 2
        self.manager.refresh_recovery()
        self.assertTrue(self.manager.restore_recovery())
        self.observer.emit(GAMEMODE_UNKNOWN)
        self.assertEqual(len(self.worker.requests), 1)
        self.worker.complete("applied")
        self.assertIsNone(self.manager.view.recovery)
        self.assertEqual(self.manager.view.phase, "idle")

    def test_manual_intent_during_pending_auto_restore_cancels_ownership(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.worker.on_manual_intent("polling")
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertIsNone(self.manager.view.recovery)
        self.assertTrue(session_recovery.record_exists())
        self.worker.complete("cancelled", write_attempted=False)
        self.assertEqual(self.manager.view.phase, "waiting")
        self.assertEqual(self.worker.profile, 2)
        self.assertFalse(session_recovery.record_exists())

    def test_manual_intent_during_pending_auto_restore_failed_write_keeps_review(
        self,
    ) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.worker.on_manual_intent("polling")
        self.assertIsNone(self.manager.view.recovery)
        self.assertTrue(session_recovery.record_exists())
        self.worker.complete(
            "failed", write_attempted=True, reason="The profile switch could not be confirmed."
        )
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertTrue(session_recovery.record_exists())

    def test_profile_change_during_auto_start_debounce_cancels_the_switch(self) -> None:
        self.enable_auto()
        self.arm_auto()
        self.observer.emit(GAMEMODE_ACTIVE)
        self.assertTrue(self.manager.view.auto_start_scheduled)
        self.manager.on_state(SimpleNamespace(profile=3))
        self.assertFalse(self.manager.view.auto_start_scheduled)
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(self.worker.requests, [])

    def test_manual_start_failure_does_not_report_an_automatic_start(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("failed", write_attempted=False, reason="Linux denied access.")
        self.assertIn("manual profile start", self.manager.view.message)
        self.assertNotIn("automatic profile start", self.manager.view.message)

    def test_manual_session_restore_is_retained_after_a_setting_edit(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.assertTrue(self.manager.end_session())
        self.worker.on_manual_intent("polling")
        self.assertTrue(self.worker.cancelled)
        self.worker.complete("cancelled")
        self.assertEqual(self.manager.view.phase, "active")
        self.assertEqual(self.worker.profile, 2)

    def test_profile_drift_ends_a_session_without_restore(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        # Consume the short post-start observation grace window.
        self.manager.on_state(SimpleNamespace(profile=2))
        self.manager.on_state(SimpleNamespace(profile=3))
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertIsNone(self.manager.view.recovery)

    def test_worker_generation_change_parks_an_active_session_for_review(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "active")
        self.worker.generation += 1
        self.manager.refresh_rule()
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertFalse(self.manager.view.can_end)
        self.assertTrue(self.manager.view.can_restore_recovery)
        self.assertTrue(self.manager.restore_recovery())
        self.assertEqual(self.worker.requests[0].generation, 2)
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "idle")

    def test_worker_generation_change_during_a_start_never_becomes_active(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.generation += 1
        self.manager.refresh_rule()
        self.assertTrue(self.worker.cancelled)
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertFalse(self.manager.view.can_end)

    def test_replacement_profile_drift_preserves_recovery_on_same_receiver(self):
        def rule(rf_id):
            identity = DeviceIdentity("v1", 1, 2, 3, 4, "receiver", 2, rf_id=rf_id)
            return AutoRule("e1", True, 2, identity=identity)

        self.rule = rule("AA BB CC")
        self.manager.refresh_rule()
        self.arm_auto()
        self.observer.emit(GAMEMODE_ACTIVE)
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.finish_auto_start()
        record = session_recovery.load_record()
        self.assertIsNotNone(record)
        self.scheduler.advance(5)
        # observe() resolves the new mouse before on_state(), even if its
        # enrollment and USB generation have not changed.
        self.rule = rule("DD EE FF")
        self.manager.on_state(SimpleNamespace(profile=3))
        self.manager.refresh_rule()
        self.assertEqual(self.manager.view.phase, "review")
        self.assertEqual(session_recovery.load_record(), record)
        self.assertEqual(self.worker.requests, [])

    def test_worker_pairing_can_change_before_the_rule_refreshes(self):
        identity = DeviceIdentity("v1", 1, 2, 3, 4, "receiver", 2, rf_id="AA BB CC")
        self.rule = AutoRule("e1", False, 2, identity=identity)
        self.manager.refresh_rule()
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.scheduler.advance(5)
        state = MouseState(vendor_id=1, product_id=2, cid=3, mid=4,
                           via_receiver=True, receiver_pid=2, rf_id="DD EE FF", profile=3)
        self.worker.state = state
        self.manager.on_state(state)
        self.manager.refresh_rule()
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(session_recovery.load_record())
        self.assertEqual(self.worker.requests, [])

    def test_unconfirmed_mouse_drift_does_not_clear_manual_session_record(self):
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.manager.on_state(SimpleNamespace(profile=2))
        self.rule = None
        self.manager.on_state(SimpleNamespace(profile=3))
        self.manager.refresh_rule()
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(session_recovery.load_record())
        self.assertFalse(self.manager.restore_recovery())
        self.assertEqual(self.worker.requests, [])

    def test_profile_drift_is_not_misread_as_a_generation_change(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.manager.on_state(SimpleNamespace(profile=2))
        self.worker.generation += 1
        self.manager.on_state(SimpleNamespace(profile=3))
        self.manager.refresh_rule()
        self.assertEqual(self.manager.view.phase, "idle")
        self.assertIsNone(self.manager.view.recovery)

    def test_link_loss_with_reactivation_never_rearms_the_session(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.manager.on_link(False)
        self.worker.complete("cancelled")
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertEqual(self.worker.profile, 2)

    def test_link_loss_during_a_manual_restore_never_keeps_it_active(self) -> None:
        self.assertTrue(self.manager.manual_start())
        self.worker.complete("applied")
        self.assertTrue(self.manager.end_session())
        self.worker.on_manual_intent("polling")
        self.manager.on_link(False)
        self.worker.complete("cancelled")
        self.assertEqual(self.manager.view.phase, "review")
        self.assertFalse(self.manager.view.link)
        self.manager.on_link(True)
        self.assertEqual(self.manager.view.phase, "review")
        self.assertIsNotNone(self.manager.view.recovery)
        self.assertTrue(self.manager.view.can_restore_recovery)

    def test_reactivation_followed_by_an_exit_schedules_the_return(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.observer.emit(GAMEMODE_INACTIVE)
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.observer.emit(GAMEMODE_ACTIVE)
        self.observer.emit(GAMEMODE_INACTIVE)
        self.worker.complete("cancelled")
        self.assertEqual(self.manager.view.phase, "active")
        self.scheduler.advance(END_DEBOUNCE_SECONDS)
        self.assertEqual(len(self.worker.requests), 1)
        self.assertEqual(self.worker.requests[0].action, "restore")
        self.worker.complete("applied")
        self.assertEqual(self.manager.view.phase, "waiting")

    def test_link_loss_surfaces_the_review_notice(self) -> None:
        self.start_auto()
        self.finish_auto_start()
        self.manager.on_link(False)
        self.assertTrue(any("waiting for review" in note for note in self.notices))

    def test_switching_from_suggestions_to_automatic_arms_the_next_launch(self) -> None:
        title_rule = TitleDetectionRule(
            enabled=True,
            enrollment_id="e1",
            links=(TitleLink("steam", "730", "Counter-Strike 2", 2),),
        )
        title_observers: list[_TitleObserver] = []

        def title_factory(callback, _wanted):
            observer = _TitleObserver(callback)
            title_observers.append(observer)
            return observer

        detection = TitleDetectionController(
            rule_provider=lambda: title_rule,
            on_change=self.manager.on_titles,
            observer_factories=(title_factory,),
        )
        detection.set_link(True)
        detection.refresh_rule()
        title_observers[0].emit(TITLE_WATCHING)

        # The app switches the stored launch mode from Suggest to Automatic.
        # The detection controller keeps its observer and must still notify the
        # session manager so the next launch is armed.
        self.rule = AutoRule("e1", True, 2, source="linked")
        self.manager.refresh_rule()
        title_rule = TitleDetectionRule(
            enabled=True,
            automatic=True,
            enrollment_id="e1",
            links=title_rule.links,
        )
        detection.refresh_rule()
        self.assertEqual(len(title_observers), 1)
        self.scheduler.advance(SETTLE_SECONDS)
        self.assertEqual(self.manager.view.phase, "waiting")

        title_observers[0].emit(TITLE_WATCHING, {"730"})
        self.scheduler.advance(START_DEBOUNCE_SECONDS)
        self.assertEqual(len(self.worker.requests), 1)
        self.assertEqual(self.worker.requests[0].target, 2)


if __name__ == "__main__":
    unittest.main()
