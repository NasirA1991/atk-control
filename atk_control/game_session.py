"""Opt-in, bounded GameMode profile sessions and crash recovery."""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Protocol

import gi

from . import session_recovery
from .game_mode import (
    GAMEMODE_ACTIVE,
    GAMEMODE_CONNECTING,
    GAMEMODE_INACTIVE,
    GAMEMODE_UNAVAILABLE,
    GAMEMODE_UNKNOWN,
    GameModeObservation,
    GameModeObserver,
)
from .game_profiles import DeviceIdentity, identity_from_device

gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402

logger = logging.getLogger(__name__)

PHASE_IDLE = "idle"
PHASE_WAITING = "waiting"
PHASE_STARTING = "starting"
PHASE_ACTIVE = "active"
PHASE_ENDING = "ending"
PHASE_REVIEW = "review"

SOURCE_MANUAL = "manual"
SOURCE_GAMEMODE = "gamemode"
SOURCE_RECOVERY = "recovery"
SOURCE_LINKED = "linked"
AUTO_SOURCES = (SOURCE_GAMEMODE, SOURCE_LINKED)

START_DEBOUNCE_SECONDS = 1.0
END_DEBOUNCE_SECONDS = 5.0
SETTLE_SECONDS = 3.0
PROFILE_OBSERVATION_GRACE = 1.0


class Scheduler(Protocol):
    def schedule(self, seconds: float, callback: Callable[[], None]) -> object: ...

    def cancel(self, token: object) -> None: ...


class GLibScheduler:
    """One-shot timers on the GTK main context."""

    def schedule(self, seconds: float, callback: Callable[[], None]) -> int:
        def fire() -> bool:
            callback()
            return False

        return GLib.timeout_add(max(1, int(seconds * 1000)), fire)

    def cancel(self, token: object) -> None:
        if not isinstance(token, (int, str)):
            return
        try:
            GLib.source_remove(int(token))
        except (TypeError, ValueError):
            pass


def _idle_dispatch(callback: Callable[[], None]) -> None:
    def run() -> bool:
        callback()
        return False

    GLib.idle_add(run)


@dataclass(frozen=True)
class AutoRule:
    enrollment_id: str | None
    enabled: bool
    target: int
    source: str = SOURCE_GAMEMODE
    identity: DeviceIdentity | None = None


@dataclass(frozen=True)
class SessionView:
    phase: str
    source: str | None
    baseline: int | None
    target: int | None
    auto_enabled: bool
    auto_target: int | None
    observer_state: str
    observer_version: int | None
    observer_reason: str
    message: str
    recovery: dict[str, Any] | None
    recovery_unreadable: bool
    pending: str | None
    auto_start_scheduled: bool
    can_start_manual: bool
    can_end: bool
    can_restore_recovery: bool
    can_dismiss_recovery: bool
    auto_locked: bool
    link: bool


@dataclass
class _Session:
    session_id: str
    source: str
    target: int
    baseline: int | None
    generation: int | None
    enrollment_id: str | None
    phase: str = PHASE_STARTING


@dataclass
class _Pending:
    kind: str
    session_id: str
    enrollment_id: str | None
    source: str
    target: int
    expected_current: int | None
    session: _Session | None = None
    from_auto: bool = False
    end_reason: str = ""
    abandoned_by_manual: bool = False
    manual_session_only: bool = False
    source_lost: bool = False
    link_lost: bool = False
    auto_disabled: bool = False
    reactivation_cancel: bool = False


class GameSessionManager:
    """Coordinate guarded switching, automatic GameMode edges and recovery.

    The worker owns the hardware transaction and refuses to write while its
    manual edit queue is dirty.  This class only decides *when* an explicit or
    opt-in automatic session should request a start or return.  It never writes
    mouse settings, never retries a failed hardware transition, and never
    starts a session from an already-active GameMode latch.
    """

    def __init__(
        self,
        *,
        worker,
        rule_provider: Callable[[], AutoRule | None],
        on_change: Callable[[SessionView], None] | None = None,
        on_notice: Callable[[str], None] | None = None,
        scheduler: Scheduler | None = None,
        dispatcher: Callable[[Callable[[], None]], None] | None = None,
        slot_label: Callable[[int], str] | None = None,
        observer: Any | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.worker = worker
        self._rule_provider = rule_provider
        self._on_change = on_change
        self._on_notice = on_notice
        self._scheduler = scheduler or GLibScheduler()
        self._dispatcher = dispatcher or _idle_dispatch
        self._slot_label = slot_label or (lambda slot: f"Profile {slot}")
        self._clock = clock
        if observer is None:
            self._source_observer = GameModeObserver(self._on_game_mode)
        else:
            self._source_observer = observer
            try:
                self._source_observer.on_change = self._on_game_mode
            except Exception:
                pass
        if hasattr(worker, "on_manual_intent"):
            worker.on_manual_intent = self.manual_intent
        self._linked_target: int | None = None
        self._link = False
        self._rule: AutoRule | None = None
        self._auto_enabled = False
        self._phase = PHASE_IDLE
        self._session: _Session | None = None
        self._pending: _Pending | None = None
        self._timer_token: object | None = None
        self._timer_kind: str | None = None
        self._start_profile: int | None = None
        self._last_profile: int | None = None
        self._settled = False
        self._handled_active = False
        self._suppress_until_inactive = False
        self._source_state = "off"
        self._observer_version: int | None = None
        self._observer_reason = ""
        self._message = ""
        self._profile_grace_until = 0.0
        self._closed = False
        self._last_view: SessionView | None = None
        self._recovery: dict[str, Any] | None = None
        self._recovery_unreadable = False
        self._refresh_recovery()
        self._load_rule()
        self._notify()

    # -- public API ---------------------------------------------------------
    @property
    def view(self) -> SessionView:
        return self._make_view()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cancel_timer()
        self._stop_observer()
        self._cancel_worker_request()
        if hasattr(self.worker, "on_manual_intent"):
            try:
                if self.worker.on_manual_intent == self.manual_intent:
                    self.worker.on_manual_intent = None
            except Exception:
                pass

    def refresh_rule(self) -> None:
        self._load_rule()
        self._reconcile_worker_generation()
        self._notify()

    def refresh_recovery(self) -> None:
        self._refresh_recovery()
        self._settle_idle_phase()
        self._notify()

    def on_link(self, connected: bool) -> None:
        connected = bool(connected)
        if self._closed or connected == self._link:
            return
        self._link = connected
        self._last_profile = None
        if connected:
            self._settled = False
            self._handled_active = False
            self._suppress_until_inactive = False
            self._start_observer_if_allowed()
            self._maybe_schedule_settle()
            self._settle_idle_phase()
        else:
            self._cancel_timer()
            self._stop_observer()
            self._settled = False
            owned_session = self._session is not None and self._pending is None
            if self._pending is not None:
                self._pending.link_lost = True
            self._cancel_worker_request()
            if self._pending is None and self._session is not None:
                self._session = None
                self._phase = PHASE_REVIEW if (
                    self._recovery is not None or self._recovery_unreadable
                ) else PHASE_IDLE
            if self._phase == PHASE_REVIEW:
                self._message = (
                    "The mouse disconnected. The previous session is waiting for review."
                )
                if owned_session:
                    self._notify_notice(self._message)
            else:
                self._message = "The mouse disconnected. Automatic switching is paused."
        self._notify()

    def on_state(self, state) -> None:
        if self._closed or state is None:
            return
        profile = getattr(state, "profile", None)
        if profile in (1, 2, 3, 4):
            self._last_profile = profile
            if (self._timer_kind == "start" and self._session is None
                    and self._pending is None and self._start_profile is not None
                    and profile != self._start_profile):
                # The mouse's own profile button changed the bank while the
                # automatic start debounce was armed. The manual choice wins.
                self._cancel_timer()
                self._handled_active = True
                self._message = (
                    "A manual profile change cancelled the pending automatic switch."
                )
                self._settle_idle_phase()
                self._notify()
                return
        session = self._session
        if session is None or self._pending is not None or session.baseline is None:
            return
        if self._phase != PHASE_ACTIVE:
            return
        if profile not in (1, 2, 3, 4):
            return
        if profile == session.target:
            self._profile_grace_until = 0.0
            return
        if self._clock() < self._profile_grace_until:
            return
        # The app has already resolved this snapshot's mouse. A replacement
        # on the same receiver can report a different profile without a link
        # event. Reconcile its pairing before discarding the recovery record.
        self._load_rule(pairing_only=True)
        if self._session is not session:
            self._notify()
            return
        if profile == session.baseline:
            self._message = (
                f"The starting profile ({self._profile(session.baseline)}) was "
                "selected manually. The session has ended."
            )
        else:
            self._message = (
                "A manual profile change ended the session; automatic "
                "restoration was cancelled."
            )
        self._cancel_timer()
        self._clear_session_and_record(session)
        if self._source_state == GAMEMODE_ACTIVE:
            self._handled_active = True
            self._suppress_until_inactive = True
        self._settle_idle_phase()
        self._notify()

    def manual_start(self, target: int | None = None) -> bool:
        if self._closed:
            return False
        if target is not None and (
            isinstance(target, bool) or not isinstance(target, int) or not 1 <= target <= 4
        ):
            self._message = "That profile is not available."
            self._notify()
            return False
        if not self._can_start_manual():
            self._message = self._start_refusal_message()
            self._notify()
            return False
        if self._timer_kind == "start":
            self._cancel_timer()
        if self._source_state == GAMEMODE_ACTIVE:
            self._handled_active = True
        return self._begin_start(SOURCE_MANUAL, automatic=False, target=target)

    def keep_current(self) -> bool:
        """Finish an active session without issuing a profile write."""
        if self._closed or not self.view.can_end:
            return False
        self._cancel_timer()
        self._clear_session_and_record(self._session)
        if self._source_state == GAMEMODE_ACTIVE:
            self._handled_active = True
            self._suppress_until_inactive = True
        self._message = "Session ended. Your current slot stays active."
        self._settle_idle_phase()
        self._notify()
        return True

    def end_session(self) -> bool:
        if self._closed or self._session is None or self._pending is not None:
            return False
        if self._phase != PHASE_ACTIVE:
            return False
        if self._timer_kind == "end":
            self._cancel_timer()
        if self._source_state == GAMEMODE_ACTIVE:
            self._suppress_until_inactive = True
            self._handled_active = True
        return self._begin_end("manual")

    def restore_recovery(self) -> bool:
        if self._closed or self._recovery is None or self._pending is not None:
            return False
        if self._session is not None or self._phase not in (PHASE_REVIEW, PHASE_IDLE, PHASE_WAITING):
            return False
        if not self._can_restore_recovery():
            self._message = "Connect the enrolled mouse before restoring the previous session."
            self._notify()
            return False
        self._cancel_timer()
        record = self._recovery
        self._pending = _Pending(
            kind="restore",
            session_id=record["session_id"],
            enrollment_id=record.get("enrollment_id"),
            source=record.get("source", SOURCE_MANUAL),
            target=record["baseline"],
            expected_current=record["target"],
            end_reason="recovery",
        )
        self._phase = PHASE_ENDING
        self._message = "Checking the current profile before restoring the previous session."
        accepted = self._request_restore(self._pending)
        if not accepted:
            self._pending = None
            self._phase = PHASE_REVIEW
            self._message = "Could not restore the previous session. The record is still waiting for review."
        self._notify()
        return accepted

    def dismiss_recovery(self) -> bool:
        if self._closed or self._pending is not None or self._session is not None:
            return False
        if self._recovery is None and not self._recovery_unreadable:
            return False
        if self._recovery is not None:
            session_id = self._recovery.get("session_id")
            if not isinstance(session_id, str):
                return False
            if not session_recovery.clear_if_session(session_id):
                self._message = "Could not clear the previous session record."
                self._notify()
                return False
        elif self._recovery_unreadable:
            if not session_recovery.clear_record():
                self._message = "Could not clear the unreadable session record."
                self._notify()
                return False
        self._recovery = None
        self._recovery_unreadable = False
        if self._source_state == GAMEMODE_ACTIVE:
            self._handled_active = True
            self._suppress_until_inactive = True
        self._message = "Previous session record dismissed; no profile was restored."
        self._settle_idle_phase()
        self._maybe_schedule_settle()
        self._notify()
        return True

    def manual_intent(self, method: str = "") -> None:
        """React to a manual device operation submitted by the app.

        Manual profile changes end both manual and automatic sessions.  A
        setting edit ends an automatic session, but a manual session remains
        available to the user's explicit End action.  Any manual operation
        also prevents a queued start or automatic return from writing later.
        """
        if self._closed:
            return
        method = str(method or "")
        pending = self._pending
        if pending is not None:
            if pending.kind == "restore":
                if pending.end_reason == "recovery":
                    # Recovery is a user-requested inspection; a manual edit
                    # still cancels its write, but the record stays for review.
                    pending.abandoned_by_manual = True
                    self._message = "A manual change interrupted the previous-session check."
                elif pending.source in AUTO_SOURCES:
                    pending.abandoned_by_manual = True
                    self._session = None
                    self._phase = PHASE_IDLE
                    # Keep the record file until the worker outcome proves
                    # whether the restore wrote. A failed write attempt must
                    # still reach review instead of silently losing the record.
                    self._recovery = None
                    self._recovery_unreadable = False
                    if self._source_state == GAMEMODE_ACTIVE:
                        self._handled_active = True
                        self._suppress_until_inactive = True
                    self._message = "A manual change cancelled automatic restoration."
                elif pending.session is not None and pending.session.source == SOURCE_MANUAL:
                    if method == "profile":
                        pending.abandoned_by_manual = True
                        self._clear_session_and_record(
                            pending.session, session_id=pending.session_id
                        )
                        self._session = None
                        self._phase = PHASE_IDLE
                        self._message = "A manual profile change cancelled the session."
                    else:
                        pending.manual_session_only = True
                        self._message = (
                            "A manual setting change interrupted the return; "
                            "use End to restore when ready."
                        )
                else:
                    pending.abandoned_by_manual = True
                    self._message = "A manual change interrupted the session."
            else:
                pending.abandoned_by_manual = True
                self._session = None
                self._phase = PHASE_IDLE if self._phase == PHASE_STARTING else self._phase
                self._message = "A manual change cancelled the pending profile start."
            self._cancel_timer()
            self._cancel_worker_request()
            self._notify()
            return
        if self._timer_kind == "start":
            self._cancel_timer()
            self._handled_active = True
            self._message = "A manual change cancelled the pending automatic switch."
            self._settle_idle_phase()
            self._notify()
            return
        session = self._session
        if session is not None and self._phase == PHASE_ACTIVE:
            if session.source in AUTO_SOURCES or method == "profile":
                self._cancel_timer()
                self._clear_session_and_record(session)
                self._session = None
                if self._source_state == GAMEMODE_ACTIVE:
                    self._handled_active = True
                    self._suppress_until_inactive = True
                self._message = (
                    "A manual change ended the session; automatic restoration "
                    "was cancelled."
                    if session.source in AUTO_SOURCES
                    else "A manual profile change ended the session."
                )
                self._settle_idle_phase()
                self._notify()
            return

    # -- rule and source management ----------------------------------------
    def _load_rule(self, *, pairing_only: bool = False) -> None:
        try:
            rule = self._rule_provider()
        except Exception:
            logger.exception("game-session rule provider failed")
            rule = None
        if not isinstance(rule, AutoRule):
            rule = None
        previous = self._rule
        pairing_changed = previous is not None and (
            rule is None or previous.enrollment_id != rule.enrollment_id
            or previous.identity != rule.identity
        )
        if pairing_only and not pairing_changed:
            # A queued profile update can arrive before the app resolves
            # a new pairing already visible in the worker's cached state.
            state = getattr(self.worker, "state", None)
            if rule is None or rule.identity is None or state is None:
                return
            if identity_from_device(state, getattr(self.worker, "device_info", None)) == rule.identity:
                return
            rule = None
            pairing_changed = True
        enabled = bool(
            rule is not None
            and rule.enabled
            and rule.source in AUTO_SOURCES
            and rule.enrollment_id
            and 1 <= rule.target <= 4
            and getattr(self.worker, "can_switch_profiles", False)
        )
        if pairing_changed:
            # Re-pairing need not disconnect the USB dongle. Never transfer
            # an active session or a pending debounce to the next mouse.
            self._cancel_timer()
            self._stop_observer()
            self._settled = False
            if self._pending is not None:
                self._pending.link_lost = True
                self._cancel_worker_request()
            else:
                self._session = None
            self._refresh_recovery()
            self._message = "Mouse connection changed. Check the selected profile before starting."
            self._auto_enabled = False
        if previous and rule and previous.source != rule.source:
            self._cancel_timer()
            self._stop_observer()
            self._auto_enabled = False
        was_enabled = self._auto_enabled
        self._rule = rule
        self._auto_enabled = enabled
        if enabled:
            if not was_enabled:
                self._settled = False
                self._handled_active = False
                self._suppress_until_inactive = False
            if (
                self._pending is not None
                and self._pending.kind == "start"
                and self._pending.source in AUTO_SOURCES
            ):
                self._pending.auto_disabled = False
            self._start_observer_if_allowed()
        else:
            self._stop_observer()
            if was_enabled or (self._session is not None and self._session.source in AUTO_SOURCES):
                self._handle_auto_disabled()
            self._cancel_timer("settle")
            self._cancel_timer("start")
            self._settled = False
        self._settle_idle_phase()

    def _reconcile_worker_generation(self) -> None:
        """Never keep owning a session from a replaced worker generation."""
        session = self._session
        if session is None or session.generation is None:
            return
        generation = getattr(self.worker, "generation", None)
        if generation is None or generation == session.generation:
            return
        self._cancel_timer()
        if self._pending is not None:
            # The pending request can no longer be trusted. Its outcome will
            # park the record for review instead of becoming an active session.
            self._pending.link_lost = True
            self._cancel_worker_request()
            self._message = (
                "The mouse connection changed while switching; checking the result."
            )
            return
        self._session = None
        self._refresh_recovery()
        self._settle_idle_phase()
        if self._recovery is not None or self._recovery_unreadable:
            self._message = (
                "The mouse connection changed. Automatic switching is paused "
                "until you review the previous session."
            )
            self._notify_notice(self._message)
        else:
            self._message = "The mouse connection changed; the gaming session ended."

    def _handle_auto_disabled(self) -> None:
        self._stop_observer()
        self._cancel_timer("settle")
        self._cancel_timer("start")
        pending = self._pending
        if pending is not None and pending.kind == "start" and pending.source in AUTO_SOURCES:
            pending.auto_disabled = True
            self._cancel_worker_request()
            self._message = "Automatic switching was turned off while a switch was pending."
            return
        if self._session is not None and self._session.source in AUTO_SOURCES and pending is None:
            if self._phase == PHASE_ACTIVE:
                self._message = "Automatic switching was turned off; returning to the starting profile."
                self._begin_end("auto disabled")

    def _start_observer_if_allowed(self) -> None:
        if not (self._auto_enabled and self._link and not self._closed):
            self._stop_observer()
            return
        try:
            if self._rule and self._rule.source == SOURCE_LINKED:
                return
            if not self._source_observer.running:
                self._source_state = GAMEMODE_CONNECTING
                self._observer_version = None
                self._observer_reason = ""
                self._source_observer.start()
        except Exception:
            logger.exception("could not start the GameMode observer")
            self._source_state = GAMEMODE_UNAVAILABLE
            self._observer_version = None
            self._observer_reason = "The GameMode observer could not be started."

    def _stop_observer(self) -> None:
        try:
            if self._source_observer.running:
                self._source_observer.stop()
        except Exception:
            logger.exception("could not stop the GameMode observer")
        self._source_state = "off"
        self._linked_target = None
        self._observer_version = None
        self._observer_reason = ""

    def on_titles(self, view) -> None:
        """Use the existing guarded session lifecycle for a single fresh target."""
        if (self._closed or not self._auto_enabled or not self._link
                or not self._rule or self._rule.source != SOURCE_LINKED):
            return
        if view.state != "watching" or not view.link:
            self._linked_target = None
            self._on_game_mode(GameModeObservation(GAMEMODE_UNKNOWN))
            return
        if not view.running:
            self._linked_target = None
            if self._source_state != GAMEMODE_INACTIVE:
                self._on_game_mode(GameModeObservation(GAMEMODE_INACTIVE))
            return
        # Pre-existing titles, conflicting profiles and suggestion-only evidence
        # must never cause a write. Wait until all games have exited to re-arm.
        match = view.match
        allowed = (len(match.slots) == 1 and view.running <= view.eligible
                   and view.running == frozenset(game.provider_id for game in match.games))
        target = next(iter(match.slots)) if allowed else None
        if self._session is not None and self._session.source == SOURCE_LINKED:
            if self._pending and self._pending.kind == "start" and target != self._session.target:
                self._on_game_mode(GameModeObservation(GAMEMODE_UNKNOWN))
                return
            if self._source_state != GAMEMODE_ACTIVE:
                self._on_game_mode(GameModeObservation(GAMEMODE_ACTIVE))
            return
        if self._source_state == GAMEMODE_ACTIVE and target == self._linked_target:
            return
        if target is None or self._source_state == GAMEMODE_ACTIVE:
            self._cancel_timer("start")
            self._handled_active = True
            self._linked_target = None
        else:
            self._linked_target = target
        self._on_game_mode(GameModeObservation(GAMEMODE_ACTIVE))

    def _on_game_mode(self, observation: GameModeObservation) -> None:
        if self._closed:
            return
        previous = self._source_state
        self._source_state = observation.state
        self._observer_version = observation.version
        self._observer_reason = observation.reason
        if not self._auto_enabled or not self._link:
            self._notify()
            return
        if observation.state in (GAMEMODE_CONNECTING, GAMEMODE_UNKNOWN, GAMEMODE_UNAVAILABLE):
            self._on_source_lost(previous, observation)
        elif observation.state == GAMEMODE_INACTIVE:
            self._handle_source_inactive(previous)
        elif observation.state == GAMEMODE_ACTIVE:
            self._handle_source_active(previous)
        self._notify()

    def _on_source_lost(self, previous: str, observation: GameModeObservation) -> None:
        self._cancel_timer()
        self._settled = False
        self._handled_active = True
        pending = self._pending
        had_owned_session = False
        if (
            pending is not None
            and pending.source in AUTO_SOURCES
            and pending.end_reason != "recovery"
        ):
            pending.source_lost = True
            self._cancel_worker_request()
        if (
            self._session is not None
            and self._session.source in AUTO_SOURCES
            and pending is None
        ):
            had_owned_session = True
            self._session = None
            self._settle_idle_phase()
        if observation.state == GAMEMODE_UNKNOWN:
            self._message = "GameMode state is unknown; automatic switching is paused."
        elif observation.state == GAMEMODE_UNAVAILABLE:
            self._message = (
                observation.reason
                or "GameMode is unavailable; automatic switching is paused."
            )
        else:
            self._message = "GameMode is reconnecting; automatic switching is paused."
        if had_owned_session and self._phase == PHASE_REVIEW:
            self._notify_notice(self._message)

    def _handle_source_inactive(self, previous: str) -> None:
        if self._timer_kind == "start":
            self._cancel_timer()
        self._suppress_until_inactive = False
        self._handled_active = False
        session = self._session
        pending = self._pending
        if (
            session is not None
            and session.source in AUTO_SOURCES
            and self._phase == PHASE_ACTIVE
            and pending is None
        ):
            self._schedule_auto_end()
            self._message = "GameMode ended; the starting profile will be restored."
            return
        if session is not None and self._phase == PHASE_ACTIVE:
            return
        if pending is not None:
            # A start can finish after the game has already ended; the
            # outcome handler then schedules the bounded return.
            return
        self._settled = self._settled and previous in (GAMEMODE_INACTIVE, GAMEMODE_ACTIVE)
        self._maybe_schedule_settle()
        if not self._auto_enabled:
            return
        self._message = "Watching GameMode. Automatic switching is waiting for a new session."

    def _handle_source_active(self, previous: str) -> None:
        if self._timer_kind == "end":
            self._cancel_timer()
            self._message = "GameMode started again; the session is continuing."
            return
        if self._timer_kind == "settle":
            self._cancel_timer()
            self._handled_active = True
            self._message = "GameMode was already active; automatic switching waits for its next session."
            return
        session = self._session
        pending = self._pending
        if session is not None and session.source in AUTO_SOURCES:
            if self._phase == PHASE_ENDING and pending is not None and pending.end_reason == "gamemode":
                pending.reactivation_cancel = True
                self._cancel_worker_request()
                self._message = "GameMode started again while restoring; checking the session."
            return
        if session is not None:
            return
        if pending is not None:
            return
        if self._recovery is not None or self._recovery_unreadable:
            self._handled_active = True
            if self._message == "":
                self._message = "Previous gaming session needs review before automatic switching can resume."
            return
        if self._settled and not self._handled_active and not self._suppress_until_inactive:
            self._handled_active = True
            if self._timer_kind != "start":
                self._cancel_timer()
                self._schedule_timer("start", START_DEBOUNCE_SECONDS)
            self._message = "GameMode started; preparing to switch profiles."
        else:
            self._handled_active = True
            if not self._settled:
                self._message = "GameMode was already active; automatic switching waits for its next session."

    def _maybe_schedule_settle(self) -> None:
        if not (self._auto_enabled and self._link) or self._closed:
            return
        if self._source_state != GAMEMODE_INACTIVE:
            return
        if self._settled or self._timer_kind == "settle":
            return
        if self._session is not None and self._session.source in AUTO_SOURCES:
            return
        if self._pending is not None and self._pending.source in AUTO_SOURCES:
            return
        self._schedule_timer("settle", SETTLE_SECONDS)

    # -- timers -------------------------------------------------------------
    def _current_profile(self) -> int | None:
        state = getattr(self.worker, "state", None)
        profile = getattr(state, "profile", None)
        if profile in (1, 2, 3, 4):
            return profile
        profile = getattr(self.worker, "profile", None)
        if profile in (1, 2, 3, 4):
            return profile
        return self._last_profile

    def _schedule_timer(self, kind: str, seconds: float) -> None:
        self._cancel_timer()
        self._timer_kind = kind
        self._start_profile = self._current_profile() if kind == "start" else None

        def fire() -> None:
            if self._closed or self._timer_kind != kind:
                return
            self._timer_token = None
            self._timer_kind = None
            if kind == "start":
                self._start_profile = None
            self._on_timer(kind)

        self._timer_token = self._scheduler.schedule(seconds, fire)

    def _schedule_auto_end(self) -> None:
        if self._timer_kind != "end":
            self._schedule_timer("end", END_DEBOUNCE_SECONDS)

    def _cancel_timer(self, kind: str | None = None) -> None:
        if kind is not None and self._timer_kind != kind:
            return
        if self._timer_kind == "start":
            self._start_profile = None
        token = self._timer_token
        self._timer_token = None
        self._timer_kind = None
        if token is not None:
            try:
                self._scheduler.cancel(token)
            except Exception:
                logger.exception("could not cancel a game-session timer")

    def _on_timer(self, kind: str) -> None:
        if self._closed:
            return
        if kind == "settle":
            if (
                self._auto_enabled
                and self._link
                and self._source_state == GAMEMODE_INACTIVE
                and self._session is None
                and self._pending is None
            ):
                self._settled = True
                self._message = "Watching GameMode. Automatic switching is ready for a new session."
            self._notify()
            return
        if kind == "start":
            if (
                self._auto_enabled
                and self._link
                and self._source_state == GAMEMODE_ACTIVE
                and self._settled
                and self._session is None
                and self._pending is None
                and self._recovery is None
                and not self._recovery_unreadable
            ):
                if self._rule and self._rule.source == SOURCE_LINKED:
                    if self._linked_target is not None:
                        self._begin_start(SOURCE_LINKED, automatic=True, target=self._linked_target)
                else:
                    self._begin_start(SOURCE_GAMEMODE, automatic=True)
            self._notify()
            return
        if kind == "end":
            if (
                self._session is not None
                and self._session.source in AUTO_SOURCES
                and self._phase == PHASE_ACTIVE
                and self._pending is None
                and self._source_state == GAMEMODE_INACTIVE
            ):
                self._begin_end("gamemode")
            self._notify()

    # -- guarded start/end requests ----------------------------------------
    def _begin_start(
        self,
        source: str,
        *,
        automatic: bool,
        target: int | None = None,
    ) -> bool:
        rule = self._rule
        if rule is None or self._session is not None or self._pending is not None:
            return False
        chosen_target = rule.target if target is None else target
        if chosen_target not in (1, 2, 3, 4) or not self._link:
            return False
        if self._recovery is not None or self._recovery_unreadable:
            self._message = "Resolve the previous gaming session before starting another."
            self._notify()
            return False
        if not bool(getattr(self.worker, "can_switch_profiles", False)):
            self._message = "No supported, writable mouse is connected for profile switching."
            self._handled_active = True
            self._notify()
            return False
        if source in AUTO_SOURCES and not (
            self._auto_enabled
            and self._source_state == GAMEMODE_ACTIVE
            and self._settled
        ):
            return False
        session_id = uuid.uuid4().hex
        session = _Session(
            session_id=session_id,
            source=source,
            target=chosen_target,
            baseline=None,
            generation=getattr(self.worker, "generation", None),
            enrollment_id=rule.enrollment_id,
        )
        pending = _Pending(
            kind="start",
            session_id=session_id,
            enrollment_id=rule.enrollment_id,
            source=source,
            target=chosen_target,
            expected_current=None,
            session=session,
            from_auto=(source in AUTO_SOURCES),
        )
        self._cancel_timer()
        self._session = session
        self._phase = PHASE_STARTING
        self._pending = pending
        if self._source_state == GAMEMODE_ACTIVE:
            self._handled_active = True
        self._message = (
            "Starting a manual gaming session."
            if source == SOURCE_MANUAL
            else "GameMode started; switching profiles."
        )
        accepted = self._request_start(pending)
        if not accepted:
            self._pending = None
            self._session = None
            self._settle_idle_phase()
            self._message = "Could not queue the guarded profile switch. No settings were changed."
            if source in AUTO_SOURCES:
                self._handled_active = True
        self._notify()
        return accepted

    def _begin_end(self, reason: str) -> bool:
        session = self._session
        if session is None or session.baseline is None or self._pending is not None:
            return False
        if self._phase not in (PHASE_ACTIVE,):
            return False
        if self._timer_kind == "end":
            self._cancel_timer()
        pending = _Pending(
            kind="restore",
            session_id=session.session_id,
            enrollment_id=session.enrollment_id,
            source=session.source,
            target=session.baseline,
            expected_current=session.target,
            session=session,
            end_reason=reason,
        )
        self._pending = pending
        self._phase = PHASE_ENDING
        session.phase = PHASE_ENDING
        self._message = "Restoring the starting profile."
        accepted = self._request_restore(pending)
        if not accepted:
            self._pending = None
            self._phase = PHASE_ACTIVE
            session.phase = PHASE_ACTIVE
            self._message = "Could not queue the restore. Use End to try again."
        self._notify()
        return accepted

    def _request_start(self, pending: _Pending) -> bool:
        def complete(outcome) -> None:
            self._dispatch(lambda: self._handle_outcome(pending, outcome))

        try:
            return bool(self.worker.request_profile_transition(
                session_id=pending.session_id,
                action="start",
                target=pending.target,
                expected_current=None,
                generation=self._session_generation(pending),
                expected_identity=self._rule.identity if self._rule else None,
                enrollment_id=pending.enrollment_id,
                source=pending.source,
                callback=complete,
            ))
        except Exception:
            logger.exception("could not queue a game-session start")
            return False

    def _request_restore(self, pending: _Pending) -> bool:
        def complete(outcome) -> None:
            self._dispatch(lambda: self._handle_outcome(pending, outcome))

        try:
            return bool(self.worker.request_profile_transition(
                session_id=pending.session_id,
                action="restore",
                target=pending.target,
                expected_current=pending.expected_current,
                generation=self._session_generation(pending),
                expected_identity=self._rule.identity if self._rule else None,
                enrollment_id=pending.enrollment_id,
                source=pending.source,
                callback=complete,
            ))
        except Exception:
            logger.exception("could not queue a game-session restore")
            return False

    def _session_generation(self, pending: _Pending) -> object:
        if pending.session is not None and pending.session.generation is not None:
            return pending.session.generation
        return getattr(self.worker, "generation", None)

    def _dispatch(self, callback: Callable[[], None]) -> None:
        try:
            self._dispatcher(callback)
        except Exception:
            logger.exception("could not dispatch a game-session result")

    def _cancel_worker_request(self) -> None:
        cancel = getattr(self.worker, "cancel_automation", None)
        if cancel is None:
            return
        try:
            cancel()
        except Exception:
            logger.exception("could not cancel a game-session request")

    # -- worker outcomes ----------------------------------------------------
    def _handle_outcome(self, pending: _Pending, outcome) -> None:
        if self._closed or self._pending is not pending:
            return
        if pending.kind == "start":
            self._finish_start(pending, outcome)
        else:
            self._finish_restore(pending, outcome)

    def _finish_start(self, pending: _Pending, outcome) -> None:
        status = getattr(outcome, "status", "failed")
        self._pending = None
        self._refresh_recovery()
        if pending.abandoned_by_manual:
            write_attempted = bool(getattr(outcome, "write_attempted", False))
            # A manual revision can arrive after the worker's final guard and
            # the profile may now be switched. A manual action still wins and
            # no automatic return is owned, but keep the record for review
            # instead of treating the write as never attempted. The outcome
            # may be delivered after the manual action even for an applied or
            # failed worker transaction, so every write attempt is uncertain.
            if write_attempted:
                self._session = None
                if self._source_state == GAMEMODE_ACTIVE:
                    self._handled_active = True
                    self._suppress_until_inactive = True
                if self._recovery is not None or self._recovery_unreadable:
                    self._phase = PHASE_REVIEW
                    self._message = (
                        "A manual change raced the profile switch. Inspect the "
                        "current profile and the previous-session record."
                    )
                    self._notify_notice(self._message)
                else:
                    self._message = (
                        "A manual change raced the profile switch; inspect the "
                        "current profile."
                    )
                    self._settle_idle_phase()
                self._notify()
                return
            self._clear_record(pending.session_id)
            self._refresh_recovery()
            self._session = None
            self._settle_idle_phase()
            self._maybe_schedule_settle()
            self._notify()
            return
        if pending.source_lost or pending.link_lost:
            self._session = None
            self._refresh_recovery()
            if self._recovery is not None or self._recovery_unreadable:
                self._phase = PHASE_REVIEW
                self._message = (
                    "The switch was interrupted before it could be confirmed. "
                    "Inspect the current profile and the previous-session record."
                )
                self._notify_notice(self._message)
            else:
                self._settle_idle_phase()
                if getattr(outcome, "write_attempted", False):
                    self._message = (
                        "The switch could not be confirmed; inspect the current profile."
                    )
            self._notify()
            return
        if (
            getattr(outcome, "interference", False)
            and not pending.auto_disabled
            and pending.session is not None
        ):
            # Manual input reached the worker without this manager first
            # seeing it; manual input still wins and no automatic return is
            # owned.
            self._clear_record(pending.session_id)
            self._refresh_recovery()
            self._session = None
            if self._source_state == GAMEMODE_ACTIVE:
                self._handled_active = True
                self._suppress_until_inactive = True
            self._message = "A manual change interrupted the profile switch; no session was started."
            self._settle_idle_phase()
            self._notify()
            return
        if status == "applied":
            session = pending.session
            if session is None:
                self._settle_idle_phase()
                self._notify()
                return
            session.baseline = getattr(outcome, "baseline_profile", None)
            session.target = getattr(outcome, "target_profile", None) or pending.target
            session.generation = getattr(outcome, "generation", session.generation)
            session.phase = PHASE_ACTIVE
            self._session = session
            self._phase = PHASE_ACTIVE
            self._profile_grace_until = self._clock() + PROFILE_OBSERVATION_GRACE
            if pending.from_auto or self._source_state == GAMEMODE_ACTIVE:
                self._handled_active = True
            self._refresh_recovery()
            if pending.auto_disabled and session.source in AUTO_SOURCES:
                self._message = "Automatic switching was turned off; returning to the starting profile."
                self._begin_end("auto disabled")
            else:
                self._message = (
                    f"End this session to return to {self._profile(session.baseline)}."
                    if session.source == SOURCE_MANUAL else
                    f"Return to {self._profile(session.baseline)} when the session ends."
                )
                if session.source in AUTO_SOURCES and self._source_state == GAMEMODE_INACTIVE:
                    self._schedule_auto_end()
                if self._on_notice is not None:
                    self._notice(
                        f"Switched to {self._profile(session.target)} for the session; "
                        f"will restore {self._profile(session.baseline)}."
                    )
            self._notify()
            return
        if status == "already_active":
            self._session = None
            self._refresh_recovery()
            if self._source_state == GAMEMODE_ACTIVE:
                self._handled_active = True
            self._message = (
                f"{self._profile(pending.target)} was already active; no session was started."
            )
            self._settle_idle_phase()
            self._notify()
            return
        self._session = None
        self._refresh_recovery()
        if self._recovery is not None or self._recovery_unreadable:
            self._phase = PHASE_REVIEW
        else:
            self._settle_idle_phase()
        if self._auto_enabled and self._source_state == GAMEMODE_ACTIVE:
            self._handled_active = True
        action = (
            "automatic profile start"
            if pending.source in AUTO_SOURCES else "manual profile start"
        )
        self._message = self._failure_message(
            getattr(outcome, "reason", ""), action
        )
        self._notify()
        self._notify_notice(self._message)

    def _finish_restore(self, pending: _Pending, outcome) -> None:
        status = getattr(outcome, "status", "failed")
        session = pending.session
        self._pending = None
        self._refresh_recovery()
        if status in ("applied", "already_restored", "manual_override"):
            # The worker normally clears this too.  The manager also clears
            # after a confirmed end so a simulated or partially written record
            # cannot outlive the session.
            self._clear_record(pending.session_id)
            self._refresh_recovery()
        if pending.abandoned_by_manual:
            resolved = status in ("applied", "already_restored", "manual_override")
            write_attempted = bool(getattr(outcome, "write_attempted", False))
            if (status == "cancelled" and not write_attempted
                    and pending.source in AUTO_SOURCES
                    and pending.end_reason != "recovery"):
                self._clear_record(pending.session_id)
                self._refresh_recovery()
            elif (not resolved
                  and pending.source in AUTO_SOURCES
                  and pending.end_reason != "recovery"
                  and (write_attempted or self._recovery is not None
                       or self._recovery_unreadable)):
                self._message = (
                    "A manual change interrupted the restore. Inspect the "
                    "current profile and the previous-session record."
                )
                self._notify_notice(self._message)
            self._session = None
            self._settle_idle_phase()
            self._maybe_schedule_settle()
            self._notify()
            return
        loss_interrupted = pending.link_lost or (
            pending.source in AUTO_SOURCES and pending.source_lost
        )
        if loss_interrupted and status not in (
            "applied", "already_restored", "manual_override",
        ):
            self._restore_interrupted(
                "The mouse or shared activity was lost while restoring. "
                "The previous session record remains for review."
            )
            return
        if pending.manual_session_only:
            if status == "cancelled":
                self._session = session
                self._phase = PHASE_ACTIVE
                if session is not None:
                    session.phase = PHASE_ACTIVE
                self._message = "The return was interrupted. The session is still active; use End to restore."
            else:
                self._session = None
                if (
                    (status == "failed" or status == "stale")
                    and (self._recovery is not None or self._recovery_unreadable)
                ):
                    self._phase = PHASE_REVIEW
                elif (status == "failed" or status == "stale") and session is not None:
                    self._session = session
                    self._phase = PHASE_ACTIVE
                    session.phase = PHASE_ACTIVE
                else:
                    self._settle_idle_phase()
                if self._source_state == GAMEMODE_ACTIVE:
                    self._handled_active = True
                    self._suppress_until_inactive = True
                self._message = self._restore_result_message(status)
            self._notify()
            return
        if status in ("applied", "already_restored", "manual_override"):
            self._session = None
            self._pending = None
            if pending.kind == "restore" and pending.end_reason == "recovery":
                self._message = (
                    "Previous session restored."
                    if status == "applied"
                    else "The previous session record was resolved without a write."
                )
            else:
                self._message = self._restore_result_message(status)
            if self._source_state == GAMEMODE_ACTIVE:
                self._handled_active = True
                self._suppress_until_inactive = True
            if self._source_state != GAMEMODE_ACTIVE and self._auto_enabled:
                self._handled_active = False
            self._settle_idle_phase()
            self._maybe_schedule_settle()
            self._notify()
            if self._on_notice is not None:
                label = self._profile(pending.target)
                if pending.end_reason == "recovery":
                    if status == "applied":
                        self._notice(f"Previous session restored to {label}.")
                    else:
                        self._notice("The previous session record was resolved without a write.")
                elif status == "applied":
                    self._notice(f"Gaming session ended; restored {label}.")
                elif status == "already_restored":
                    self._notice(f"{label} was already active.")
                else:
                    self._notice("The active profile changed manually; no restore was performed.")
            return
        if status == "cancelled":
            if pending.reactivation_cancel and session is not None:
                if self._link and self._source_state in (
                    GAMEMODE_ACTIVE, GAMEMODE_INACTIVE,
                ):
                    self._session = session
                    self._phase = PHASE_ACTIVE
                    session.phase = PHASE_ACTIVE
                    if self._source_state == GAMEMODE_INACTIVE:
                        self._schedule_auto_end()
                        self._message = (
                            "GameMode ended again; the starting profile will be restored."
                        )
                    else:
                        self._message = "GameMode started again; the session is continuing."
                    self._notify()
                    return
                self._restore_interrupted(
                    "The shared activity changed while restoring. "
                    "The previous session record remains for review."
                )
                return
            if self._recovery is not None or self._recovery_unreadable:
                self._session = None
                self._phase = PHASE_REVIEW
                self._message = "The restore was interrupted. The previous session record remains for review."
                self._notify()
                self._notify_notice(self._message)
                return
            self._session = None
            self._settle_idle_phase()
            self._notify()
            return
        if self._recovery is not None or self._recovery_unreadable:
            self._session = None
            self._phase = PHASE_REVIEW
        elif session is not None:
            self._session = session
            self._phase = PHASE_ACTIVE
            session.phase = PHASE_ACTIVE
        else:
            self._session = None
            self._settle_idle_phase()
        self._message = self._failure_message(
            getattr(outcome, "reason", ""), "starting-profile restore"
        )
        self._notify()
        self._notify_notice(self._message)

    def _restore_interrupted(self, message: str) -> None:
        """Stop owning a restore after device/source loss and keep its record."""
        self._session = None
        self._refresh_recovery()
        if self._recovery is not None or self._recovery_unreadable:
            self._phase = PHASE_REVIEW
            self._message = message
            self._notify()
            self._notify_notice(message)
            return
        self._settle_idle_phase()
        self._message = "The restore was interrupted; the session ended."
        self._notify()

    # -- recovery and phase helpers ----------------------------------------
    def _refresh_recovery(self) -> None:
        record = session_recovery.load_record()
        self._recovery = record
        self._recovery_unreadable = record is None and session_recovery.record_exists()

    def _settle_idle_phase(self) -> None:
        if self._session is not None or self._pending is not None:
            return
        if self._phase in (PHASE_STARTING, PHASE_ACTIVE, PHASE_ENDING):
            self._phase = PHASE_IDLE
        if self._recovery is not None or self._recovery_unreadable:
            self._phase = PHASE_REVIEW
        elif self._auto_enabled:
            self._phase = PHASE_WAITING
        else:
            self._phase = PHASE_IDLE
        self._maybe_schedule_settle()

    def _clear_session_and_record(
        self, session: _Session | None, *, session_id: str | None = None
    ) -> None:
        target_session = session or self._session
        identifier = session_id or (target_session.session_id if target_session else None)
        if target_session is not None:
            self._session = None
        if identifier:
            self._clear_record(identifier)
        self._refresh_recovery()

    def _clear_record(self, session_id: str) -> None:
        if not session_recovery.clear_if_session(session_id):
            logger.warning("could not clear the previous-session record")

    # -- view ---------------------------------------------------------------
    def _can_start_manual(self) -> bool:
        rule = self._rule
        return bool(
            self._link
            and self._session is None
            and self._pending is None
            and self._phase in (PHASE_IDLE, PHASE_WAITING)
            and rule is not None
            and 1 <= rule.target <= 4
            and self._recovery is None
            and not self._recovery_unreadable
            and getattr(self.worker, "can_switch_profiles", False)
        )

    def _start_refusal_message(self) -> str:
        if self._recovery is not None or self._recovery_unreadable:
            return "Resolve the previous gaming session before starting another."
        if not self._link:
            return "Connect a supported mouse before starting a session."
        if self._rule is None:
            return "The enrolled mouse is not available."
        if self._session is not None or self._pending is not None:
            return "A gaming session is already active or starting."
        if not bool(getattr(self.worker, "can_switch_profiles", False)):
            return "Profile switching is unavailable on this mouse."
        return "A gaming session cannot be started right now."

    def _can_restore_recovery(self) -> bool:
        record = self._recovery
        if record is None or self._session is not None or self._pending is not None:
            return False
        if not self._link or not bool(getattr(self.worker, "can_switch_profiles", False)):
            return False
        rule = self._rule
        enrollment = record.get("enrollment_id")
        # Older records without an enrollment can be reviewed and dismissed,
        # but they cannot establish which mouse should receive a restore.
        return bool(enrollment and enrollment.strip() and rule and rule.enrollment_id == enrollment)

    def _can_dismiss_recovery(self) -> bool:
        return bool(
            self._session is None
            and self._pending is None
            and (self._recovery is not None or self._recovery_unreadable)
        )

    def _make_view(self) -> SessionView:
        session = self._session
        pending = self._pending
        record = self._recovery
        phase: str
        source: str | None
        baseline: int | None
        target: int | None
        if session is not None:
            phase = self._phase
            source = session.source
            baseline = session.baseline
            target = session.target
        elif pending is not None and pending.session is None:
            phase = PHASE_ENDING
            source = SOURCE_RECOVERY
            baseline = record.get("baseline") if record else pending.target
            target = record.get("target") if record else pending.expected_current
        elif phase_is_review(self._phase) and record is not None:
            phase = PHASE_REVIEW
            source = record.get("source")
            baseline = record.get("baseline")
            target = record.get("target")
        else:
            phase = self._phase
            source = None
            baseline = None
            target = None
        rule = self._rule
        auto_target = rule.target if rule is not None else None
        auto_locked = bool(
            (session is not None and session.source in AUTO_SOURCES)
            or (pending is not None and pending.from_auto)
        )
        return SessionView(
            phase=phase,
            source=source,
            baseline=baseline,
            target=target,
            auto_enabled=self._auto_enabled,
            auto_target=auto_target,
            observer_state=self._source_state,
            observer_version=self._observer_version,
            observer_reason=self._observer_reason,
            message=(self._message.replace("GameMode", "Game detection")
                     if rule and rule.source == SOURCE_LINKED else self._message),
            recovery=record,
            recovery_unreadable=self._recovery_unreadable,
            pending=pending.kind if pending is not None else None,
            auto_start_scheduled=self._timer_kind == "start",
            can_start_manual=self._can_start_manual(),
            can_end=bool(
                session is not None
                and pending is None
                and self._phase == PHASE_ACTIVE
            ),
            can_restore_recovery=self._can_restore_recovery(),
            can_dismiss_recovery=self._can_dismiss_recovery(),
            auto_locked=auto_locked,
            link=self._link,
        )

    def _profile(self, slot: int | None) -> str:
        if not isinstance(slot, int) or isinstance(slot, bool):
            return "the starting profile"
        try:
            return str(self._slot_label(slot))
        except Exception:
            return f"Profile {slot}"

    def _restore_result_message(self, status: str) -> str:
        if status == "applied":
            return "Restored the starting profile."
        if status == "already_restored":
            return "The starting profile was already active."
        if status == "manual_override":
            return "The active profile changed manually; no restore was performed."
        return "The restore did not complete."

    def _failure_message(self, reason: str, action: str) -> str:
        detail = f" {reason}" if reason else ""
        return (
            f"The {action} could not be completed; no automatic retry was attempted."
            f"{detail}"
        )

    def _notify_notice(self, message: str) -> None:
        if self._on_notice is not None:
            self._notice(message)

    def _notice(self, message: str) -> None:
        if self._on_notice is None:
            return
        try:
            self._on_notice(message)
        except Exception:
            logger.exception("game-session notice callback failed")

    def _notify(self) -> None:
        if self._closed or self._on_change is None:
            return
        view = self._make_view()
        if view == self._last_view:
            return
        self._last_view = view
        try:
            self._on_change(view)
        except Exception:
            logger.exception("game-session view callback failed")


def phase_is_review(phase: str) -> bool:
    return phase == PHASE_REVIEW
