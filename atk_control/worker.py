"""Background device worker and in-memory demo device."""

from __future__ import annotations

import copy
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import capabilities, devices, diagnostics, session_recovery
from .controller import (
    BUTTON_ACTIONS,
    DEFAULT_BUTTON_ACTIONS,
    Controller,
    PersistenceUncertain,
    StaleSession,
    V2Controller,
    _check_target,
    controller_for,
    probe_range_for_report,
)
from .game_profiles import DeviceIdentity, identity_from_device
from .protocol import DeviceInfo, DeviceNotFound, PermissionDenied, ProtocolError, discover
from .state import Button, MouseState, read_only_reason
from .view_state import FORCE_STATE_REFRESH

StateCallback = Callable[[MouseState, set[str]], None]
LinkCallback = Callable[[bool, str | None], None]
ToastCallback = Callable[[str], None]

logger = logging.getLogger(__name__)

_BARRIER_METHODS = frozenset({"profile", "buttons_reset", "add_stage", "remove_stage"})
_ORDER_BARRIER_METHODS = frozenset({"buttons_reset", "add_stage", "remove_stage"})
_UNVERIFIED_MESSAGE = "Profile not confirmed yet. Wait for the profile to update and try again."
_READ_ONLY_METHODS = frozenset({"probe_ultra_long_range"})
# Worker operation names corresponding to capabilities.NO_PROFILE_COMMIT.
_NO_COMMIT_METHODS = frozenset({"ultra_long_range"})
_METHOD_LABELS = {
    "active_stage": "active DPI stage",
    "add_stage": "DPI stages",
    "angle": "sensor rotation",
    "button": "button mapping",
    "buttons_reset": "button reset",
    "debounce": "debounce",
    "led": "lighting",
    "lift_off": "lift-off distance",
    "motion_sync": "Motion Sync",
    "polling": "polling rate",
    "profile": "profile",
    "remove_stage": "DPI stages",
    "ripple": "ripple control",
    "sensor_mode": "sensor mode",
    "sleep": "sleep timer",
    "stage_color": "stage colour",
    "stage_dpi": "DPI stage",
    "stage_dpi_active": "active DPI stage",
    "straight_line": "straight-line correction",
    "ultra_long_range": "Ultra Long Range Mode",
    "probe_ultra_long_range": "Ultra Long Range Mode detection",
}


@dataclass(frozen=True)
class RequestGuard:
    """Identity of the device/profile/layout a delayed request targets."""

    generation: int
    profile: int | None
    stage_count: int | None


@dataclass
class _PendingOperation:
    method: str
    args: tuple
    key: str
    guard: RequestGuard | None = None


@dataclass(frozen=True)
class AutomationOutcome:
    """Completion result of one guarded start/restore request."""

    request_id: str
    session_id: str
    action: str
    status: str
    target_profile: int | None
    baseline_profile: int | None
    current_profile: int | None
    expected_current: int | None
    generation: int | None
    write_attempted: bool = False
    interference: bool = False
    reason: str = ""


@dataclass
class _AutomationRequest:
    request_id: str
    session_id: str
    action: str
    target: int
    expected_current: int | None
    generation: int
    manual_revision: int
    identity: DeviceIdentity | None
    callback: Callable[[AutomationOutcome], None]
    enrollment_id: str | None = None
    source: str = "manual"
    cancelled: bool = False


def _prioritise_candidates(candidates, preferred: str | None):
    """Keep the selected device first, but never hide the other links.

    If the selected mouse/receiver is unplugged or asleep, the worker must be
    able to fall through to the other mouse and switch automatically.
    """
    if not preferred:
        return list(candidates), preferred
    first = [item for item in candidates if item.path == preferred]
    rest = [item for item in candidates if item.path != preferred]
    return first + rest, preferred


class DeviceWorker:
    """Owns the hidraw session on a background thread."""

    def __init__(
        self,
        on_state: StateCallback,
        on_link: LinkCallback,
        on_toast: ToastCallback | None = None,
        live_seconds: float = 3.0,
        full_seconds: float = 30.0,
    ) -> None:
        self.on_state = on_state
        self.on_link = on_link
        self.on_toast = on_toast
        self.live_seconds = max(1.0, live_seconds)
        self.full_seconds = max(10.0, full_seconds)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._pending: list[_PendingOperation] = []
        self._automation_request: _AutomationRequest | None = None
        self._automation_active: _AutomationRequest | None = None
        self._profile_unverified = False
        self._manual_revision = 0
        # Set by the app when a game session is watching manual device edits.
        self.on_manual_intent: Callable[[str], None] | None = None
        self._generation = 0
        self._connection_generation = 0
        self._force_full = False
        self._force_live = False
        self._repaint_requested = 0
        self._repaint_emitted = 0
        self._refresh_id = 0
        self._refresh_failures = 0
        self._refresh_retry_at = 0.0
        self._retry_now = False
        self._rescan_devices = False
        self._preferred_path: str | None = None
        self._available: list[DeviceInfo] = []
        self._report_requests: list[tuple[str, bool]] = []
        self._state = MouseState()
        self._last_rf_id = ""
        self._caps = devices.default_capabilities()
        self._controller: Controller | V2Controller | None = None
        self._connected = False
        self._last_link_error: str | None = None
        self._waiting_path: str | None = None
        self._waiting_model: tuple[int | None, int | None] | None = None
        self._last_link_key: tuple[bool, str | None, bool] | None = None
        self._last_emit = 0.0
        self._last_full = 0.0
        self._query_misses = 0
        self._permission_denied = False
        self._permission_path: str | None = None
        self._foreground = False
        self._last_path_check = 0.0
        self._online_misses = 0
        self._last_online_ping = 0.0

    # -- public API -------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="atk-hid", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.5) -> None:
        self._stop.set()
        self._wake.set()
        with self._lock:
            self._report_requests.clear()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout)

    @property
    def waiting_for_mouse(self) -> bool:
        return self._waiting_path is not None

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def state(self) -> MouseState:
        with self._lock:
            return copy.deepcopy(self._state)

    @property
    def permission_denied(self) -> bool:
        """True when a supported mouse is present but hidraw access is blocked."""
        with self._lock:
            return self._permission_denied

    @property
    def permission_path(self) -> str | None:
        with self._lock:
            return self._permission_path

    @property
    def device_path(self) -> str | None:
        with self._lock:
            controller = self._controller
        return controller.path if controller else None

    @property
    def device_info(self) -> DeviceInfo | None:
        """The connected interface's discovery record, including HID_UNIQ.

        Only local enrollment matching uses the unique identifier.  It is
        intentionally not included in state snapshots or diagnostics.
        """
        with self._lock:
            controller = self._controller
        return controller.info if controller is not None else None

    @property
    def capabilities(self):
        """The controller's own capabilities, snapshotted with the state.

        Rebuilding them here would lose the controller's per-model
        adjustments (the wired 0xFF05 report-rate table, the discovered
        capability flags) and let the window, the tray and the CLI disagree.
        """
        with self._lock:
            return copy.deepcopy(self._caps)

    @property
    def can_switch_profiles(self) -> bool:
        """Whether this connected state can be guarded into a profile change."""
        with self._lock:
            controller = self._controller
            state = copy.deepcopy(self._state)
            caps = copy.deepcopy(self._caps)
        if controller is None or getattr(controller, "read_only", False):
            return False
        if (
            state.cid is None
            or state.profile not in (1, 2, 3, 4)
            or state.read_only
            or state.telemetry_only
            or not caps.profiles
        ):
            return False
        if not state.can_write("profile"):
            return False
        return True

    def _store_state(self, state: MouseState, *, confirmed: bool = False) -> None:
        """Publish state and capabilities together, under one lock."""
        controller = self._controller
        caps = copy.deepcopy(controller.caps) if controller is not None else None
        with self._lock:
            self._state = copy.deepcopy(state)
            # A missed receiver reply must not erase the last known pairing.
            if state.rf_id:
                self._last_rf_id = state.rf_id
            if confirmed and state.profile in (1, 2, 3, 4):
                self._profile_unverified = False
            if caps is not None:
                self._caps = caps

    def submit(
        self,
        method: str,
        *args,
        key: str | None = None,
        guard: RequestGuard | None = None,
    ) -> None:
        """Queue one verified device operation.

        Absolute settings coalesce only with the same key/target inside the
        current profile segment.  Profile switches, button resets and stage
        layout changes are ordering barriers and are never coalesced.
        """
        operation = _PendingOperation(method, args, key or method, guard)
        cancelled: _AutomationRequest | None = None
        with self._lock:
            if self.waiting_for_mouse:
                return
            editing = method not in _READ_ONLY_METHODS
            if editing and self._profile_unverified:
                refused = _UNVERIFIED_MESSAGE
            elif editing and guard is not None and not self._guard_matches_locked(guard):
                refused = "Discarded a stale edit after the device, profile or stage layout changed."
            else:
                refused = ""
                if editing:
                    self._manual_revision += 1
                    cancelled = self._automation_request
                    self._automation_request = None
                self._queue_locked(operation)
            if refused:
                self._force_full = True
                self._repaint_requested += 1
        if refused:
            self._wake.set()
            self._toast(refused)
            return
        if method not in _READ_ONLY_METHODS and self.on_manual_intent is not None:
            try:
                self.on_manual_intent(method)
            except Exception:
                logger.exception("manual-intent callback failed")
        if cancelled is not None:
            self._finish_request(
                cancelled, "cancelled", reason="A manual action cancelled the queued request."
            )
        self._wake.set()

    def _queue_locked(self, operation: _PendingOperation) -> None:
        if operation.method not in _BARRIER_METHODS:
            for index in range(len(self._pending) - 1, -1, -1):
                existing = self._pending[index]
                if existing.method in _BARRIER_METHODS:
                    break
                if existing.key == operation.key and existing.guard == operation.guard:
                    self._pending[index] = operation
                    return
        self._pending.append(operation)

    def _has_edits_locked(self) -> bool:
        return any(op.method not in _READ_ONLY_METHODS for op in self._pending)

    @staticmethod
    def _identity(controller, state: MouseState) -> DeviceIdentity | None:
        info = controller.info
        return identity_from_device(state, info if isinstance(info, DeviceInfo) else None)

    def request_profile_transition(
        self,
        *,
        session_id: str,
        action: str,
        target: int,
        expected_current: int | None = None,
        generation: int | None = None,
        enrollment_id: str | None = None,
        source: str = "manual",
        expected_identity: DeviceIdentity | None = None,
        callback: Callable[[AutomationOutcome], None],
    ) -> bool:
        """Queue one guarded automatic profile switch or restoration.

        This is separate from the manual queue so it can never combine a
        profile switch with queued setting edits.  The worker requires an
        empty manual queue now and immediately before writing.  A manual
        operation cancels a queued request and invalidates an in-flight one
        before its write whenever possible.
        """
        if action not in ("start", "restore"):
            return False
        if source not in ("manual", "gamemode", "linked"):
            return False
        if not isinstance(target, int) or isinstance(target, bool) or not 1 <= target <= 4:
            return False
        if action == "restore":
            if (
                not isinstance(expected_current, int)
                or isinstance(expected_current, bool)
                or not 1 <= expected_current <= 4
            ):
                return False
        with self._lock:
            if self._controller is None or self.waiting_for_mouse or self._profile_unverified:
                return False
            if self._automation_request is not None or self._automation_active is not None:
                return False
            if self._has_edits_locked():
                return False
            identity = self._identity(self._controller, self._state)
            if source in ("gamemode", "linked") and (identity is None or not identity.has_strong):
                return False
            if expected_identity is not None and identity != expected_identity:
                return False
            current_generation = self._generation
            if generation is not None and generation != current_generation:
                return False
            request = _AutomationRequest(
                request_id=uuid.uuid4().hex,
                session_id=session_id,
                action=action,
                target=target,
                expected_current=expected_current,
                generation=current_generation,
                manual_revision=self._manual_revision,
                identity=identity,
                callback=callback,
                enrollment_id=enrollment_id,
                source=source,
            )
            self._automation_request = request
        self._wake.set()
        return True

    def cancel_automation(self, request_id: str | None = None) -> bool:
        """Cancel a queued request, or ask an in-flight request not to write."""
        queued: _AutomationRequest | None = None
        with self._lock:
            if (
                self._automation_request is not None
                and (request_id is None or self._automation_request.request_id == request_id)
            ):
                queued = self._automation_request
                self._automation_request = None
            elif (
                self._automation_active is not None
                and (request_id is None or self._automation_active.request_id == request_id)
            ):
                self._automation_active.cancelled = True
                return True
            else:
                return False
        if queued is not None:
            self._finish_request(
                queued, "cancelled", reason="The automation request was cancelled."
            )
        return True

    def _finish_request(
        self,
        request: _AutomationRequest,
        status: str,
        *,
        baseline_profile: int | None = None,
        current_profile: int | None = None,
        write_attempted: bool = False,
        interference: bool = False,
        reason: str = "",
    ) -> None:
        self._deliver_outcome(
            self._outcome(
                request,
                status,
                baseline_profile=baseline_profile,
                current_profile=current_profile,
                write_attempted=write_attempted,
                interference=interference,
                reason=reason,
            ),
            request.callback,
        )

    @staticmethod
    def _outcome(
        request: _AutomationRequest,
        status: str,
        *,
        baseline_profile: int | None = None,
        current_profile: int | None = None,
        write_attempted: bool = False,
        interference: bool = False,
        reason: str = "",
    ) -> AutomationOutcome:
        return AutomationOutcome(
            request_id=request.request_id,
            session_id=request.session_id,
            action=request.action,
            status=status,
            target_profile=request.target,
            baseline_profile=baseline_profile,
            current_profile=current_profile,
            expected_current=request.expected_current,
            generation=request.generation,
            write_attempted=write_attempted,
            interference=interference,
            reason=reason,
        )

    @staticmethod
    def _deliver_outcome(
        outcome: AutomationOutcome,
        callback: Callable[[AutomationOutcome], None],
    ) -> None:
        try:
            callback(outcome)
        except Exception:
            logger.exception("automation completion callback failed")

    def _queued_automation(self) -> _AutomationRequest | None:
        with self._lock:
            return self._automation_request

    def _pop_queued_automation(self) -> _AutomationRequest | None:
        with self._lock:
            request = self._automation_request
            self._automation_request = None
            return request

    def _request_full_refresh(self) -> None:
        with self._lock:
            self._force_full = True

    def refresh(self, full: bool = True) -> None:
        with self._lock:
            if full:
                self._force_full = True
            else:
                self._force_live = True
            self._refresh_id += 1
            self._refresh_failures = 0
            self._refresh_retry_at = 0.0
            self._rescan_devices = True
        self._wake.set()

    def set_foreground(self, foreground: bool) -> None:
        """Use faster battery polling while the window is visible."""
        with self._lock:
            changed = bool(foreground) != self._foreground
            self._foreground = bool(foreground)
            if changed and foreground:
                self._force_full = True
                self._refresh_id += 1
                self._refresh_failures = 0
                self._refresh_retry_at = 0.0
        if changed and foreground:
            # A reconnect may be sleeping on the hidden-mode backoff.  Opening
            # the window should retry immediately.
            self._wake.set()

    def set_refresh_intervals(self, live: float, full: float) -> None:
        with self._lock:
            self.live_seconds = max(1.0, live)
            self.full_seconds = max(10.0, full)
            self._force_full = True
            self._refresh_id += 1
            self._refresh_failures = 0
            self._refresh_retry_at = 0.0
        self._wake.set()

    def _intervals(self) -> tuple[float, float]:
        with self._lock:
            foreground = self._foreground
            live = self.live_seconds
            full = self.full_seconds
        if foreground:
            return live, full
        # A tray-only utility should not keep a wireless mouse awake with
        # three-second traffic. Each slower tick still performs the
        # target-checked live read, so stale permissions are invalidated.
        return max(30.0, live * 10.0), max(300.0, full * 10.0)

    def retry(self) -> None:
        """Ask the worker to re-scan immediately."""
        with self._lock:
            self._retry_now = True
        self._wake.set()

    def available_devices(self) -> list[DeviceInfo]:
        """Cached configuration interfaces, refreshed on connect/retry.

        This is deliberately a cache: the GTK thread must not run udev/sysfs
        discovery on every state update.
        """
        with self._lock:
            return list(self._available)

    def select_device(self, path: str) -> None:
        """Switch to another receiver or cable when more than one is present."""
        with self._lock:
            self._preferred_path = path
            self._retry_now = True
        self._wake.set()

    @property
    def generation(self) -> int:
        """Identify the current device session; reused paths get a new value."""
        with self._lock:
            return self._generation

    @property
    def connection_generation(self) -> int:
        """Count connection sessions only; setting edits do not advance it."""
        with self._lock:
            return self._connection_generation

    def save_support_report(self, path: str, include_raw: bool = False) -> None:
        """Queue a read-only support report on the worker thread."""
        with self._lock:
            self._report_requests.append((path, bool(include_raw)))
        self._wake.set()

    # -- callbacks --------------------------------------------------------
    def _emit_state(
        self,
        state: MouseState,
        changed: set[str] | None = None,
        *,
        force: bool = False,
    ) -> None:
        with self._lock:
            repaint_target = self._repaint_requested
            pending_repaint = repaint_target > self._repaint_emitted
        effective = set(changed or ())
        if force or pending_repaint:
            effective.add(FORCE_STATE_REFRESH)
        try:
            self.on_state(copy.deepcopy(state), effective)
        except Exception:
            logger.exception("state callback failed")
        else:
            if pending_repaint:
                with self._lock:
                    if self._repaint_emitted < repaint_target:
                        self._repaint_emitted = repaint_target

    def _emit_link(self, connected: bool, error: str | None = None) -> None:
        key = (connected, error, self.waiting_for_mouse)
        self._connected = connected
        self._last_link_error = error
        if key == self._last_link_key:
            # Avoid repainting the same connection state twice a second.
            return
        self._last_link_key = key
        try:
            self.on_link(connected, error)
        except Exception:
            logger.exception("link callback failed")

    def _toast(self, message: str) -> None:
        if self.on_toast is not None:
            try:
                self.on_toast(message)
            except Exception:
                logger.exception("toast callback failed")

    # -- connection -------------------------------------------------------
    def _connect(self) -> bool:
        candidates = discover()
        with self._lock:
            if not any(i.path == self._waiting_path and i.is_receiver for i in candidates):
                self._waiting_path = None
            self._available = candidates
            self._permission_denied = False
            self._permission_path = None
        if not candidates:
            self._emit_link(False, "No ATK/VXE mouse or receiver found.")
            return False
        with self._lock:
            preferred = self._preferred_path
        candidates, preferred = _prioritise_candidates(candidates, preferred)
        if preferred is not None and not any(item.path == preferred for item in candidates):
            with self._lock:
                self._preferred_path = None

        errors: list[str] = []
        denied_path: str | None = None
        switched_from = preferred
        for info in candidates:
            controller = controller_for(info)
            try:
                state = controller.open()
                still_missing = (
                    info.path == self._waiting_path and state.profile is None
                    and self._waiting_model == (state.cid, state.mid)
                )
                if info.is_receiver and (state.receiver_online is False or still_missing):
                    controller.close()
                    raise ProtocolError("The paired mouse is offline.")
            except PermissionDenied:
                if denied_path is None:
                    denied_path = info.path
                errors.append(
                    f"{info.hidraw_name}: Linux is blocking access to {info.path}. "
                    "Install the ATK Control udev rule, then reconnect the mouse."
                )
                continue
            except (ProtocolError, OSError) as exc:
                receiver = devices.receiver_for(info.product_id, info.product_name)
                if info.is_receiver:
                    link = receiver.name if receiver else info.product_name
                    detail = str(exc)
                    if "paired mouse" in detail.lower():
                        errors.append(
                            f"Receiver {link} is connected, but the paired mouse is asleep "
                            "or out of range. Move the mouse to wake it."
                        )
                    else:
                        errors.append(f"Receiver {link}: {detail}")
                else:
                    errors.append(f"{info.product_name}: {exc}")
                continue
            self._controller = controller
            with self._lock:
                self._waiting_path = None
                self._generation += 1
                self._connection_generation += 1
            self._query_misses = 0
            self._online_misses = 0
            now = time.monotonic()
            self._last_online_ping = now
            with self._lock:
                self._permission_denied = False
                self._permission_path = None
            self._last_full = now
            # The successful open already produced and emitted a full snapshot.
            # Do not immediately follow it with an extra live poll.
            self._last_emit = now
            self._store_state(state, confirmed=True)
            with self._lock:
                switched = switched_from is not None and info.path != switched_from
                self._preferred_path = info.path
            self._emit_link(True, None)
            self._emit_state(state, set())
            if switched:
                self._toast(
                    f"Switched automatically to {state.connected_name} "
                    f"on {state.link_label}."
                )
            return True

        if denied_path is not None:
            with self._lock:
                self._permission_denied = True
                self._permission_path = denied_path
                if self._waiting_path == denied_path:
                    self._waiting_path = None
        self._emit_link(False, errors[0] if errors else "The mouse did not answer.")
        return False

    def _permission_failed(self, controller, exc: PermissionDenied) -> None:
        with self._lock:
            self._permission_denied = True
            self._permission_path = controller.path
        self._disconnect(str(exc))

    def _disconnect(self, reason: str | None = None) -> None:
        if reason:
            logger.info("device disconnected: %s", reason)
        controller = self._controller
        self._controller = None
        if controller is not None:
            controller.close()
        with self._lock:
            self._waiting_path = (
                controller.path if reason and controller is not None
                and controller.info.is_receiver and not self._permission_denied
                and os.path.exists(controller.path) else None
            )
            self._waiting_model = (
                (self._state.cid, self._state.mid) if self._state.profile is not None else None
            )
            self._state = MouseState()
            self._last_rf_id = ""
            self._profile_unverified = False
            self._pending.clear()
            self._generation += 1
            self._connection_generation += 1
            queued = self._automation_request
            self._automation_request = None
            if self._automation_active is not None:
                self._automation_active.cancelled = True
        self._query_misses = 0
        self._online_misses = 0
        self._emit_link(False, reason)
        if queued is not None:
            self._finish_request(
                queued, "stale", reason="The mouse connection was lost."
            )

    # -- operations -------------------------------------------------------
    def _apply_automation(self) -> None:
        """Run one accepted automatic transition before the next poll."""
        with self._lock:
            request = self._automation_request
            if (
                request is None
                or self._automation_active is not None
                or self._pending
            ):
                return
            self._automation_request = None
            self._automation_active = request
        try:
            try:
                outcome = self._perform_automation(request)
            except Exception:
                logger.exception("automatic profile transition failed")
                with self._lock:
                    self._force_full = True
                outcome = self._outcome(
                    request,
                    "failed",
                    reason="The automatic profile transition failed unexpectedly.",
                )
        finally:
            with self._lock:
                if self._automation_active is request:
                    self._automation_active = None
        self._deliver_outcome(outcome, request.callback)

    def _remember_fresh(self, state: MouseState) -> None:
        self._last_full = time.monotonic()
        self._store_state(state, confirmed=True)
        self._emit_state(state, set())

    def _automation_check(
        self,
        request: _AutomationRequest,
        controller,
        baseline: MouseState | None = None,
        *, begin_write: bool = False,
    ) -> tuple[str, str] | None:
        with self._lock:
            if (
                request.cancelled
                or self._has_edits_locked()
                or self._manual_revision != request.manual_revision
            ):
                return ("cancelled", "A manual action interrupted the request.")
            if (
                controller is None
                or self._controller is not controller
                or self._generation != request.generation
            ):
                return ("stale", "The mouse connection changed.")
            if self._identity(controller, self._state) != request.identity or (
                baseline is not None and self._identity(controller, baseline) != request.identity
            ):
                self._force_full = True
                return ("stale", "The mouse identity changed.")
            if begin_write:
                # The last cancellation check and closing the edit queue must
                # be atomic. No HID calls or callbacks run under this lock.
                self._profile_unverified = True
        return None

    def _perform_automation(self, request: _AutomationRequest) -> AutomationOutcome:
        with self._lock:
            controller = self._controller
        interrupted = self._automation_check(request, controller)
        if interrupted is not None:
            return self._outcome(request, interrupted[0], reason=interrupted[1])
        if controller is None:
            return self._outcome(request, "stale", reason="No mouse is connected.")
        if getattr(controller, "read_only", False):
            return self._outcome(
                request, "unavailable", reason="This mouse is read-only."
            )
        try:
            baseline = controller.read_full()
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return self._outcome(
                request, "unavailable", reason="Linux denied access to the mouse."
            )
        except StaleSession as exc:
            self._cancel_stale_edits(exc)
            return self._outcome(
                request, "stale", reason="The mouse changed while reading it."
            )
        except (ProtocolError, OSError):
            with self._lock:
                self._force_full = True
            return self._outcome(
                request, "failed", reason="Could not read the current mouse profile."
            )
        except Exception:
            logger.exception("automatic profile baseline read failed")
            with self._lock:
                self._force_full = True
            return self._outcome(
                request, "failed", reason="Could not read the current mouse profile."
            )
        if self._pairing_changed(baseline):
            self._invalidate_edits()
            self._request_full_refresh()
            return self._outcome(request, "stale", reason="The paired mouse changed.")
        interrupted = self._automation_check(request, controller, baseline)
        if interrupted is not None:
            return self._outcome(request, interrupted[0], reason=interrupted[1])
        with self._lock:
            caps = self._caps
        if (
            baseline.profile not in (1, 2, 3, 4)
            or baseline.read_only
            or baseline.telemetry_only
            or not caps.profiles
            or not baseline.can_write("profile")
            or baseline.receiver_online is False
        ):
            return self._outcome(
                request,
                "unavailable",
                baseline_profile=baseline.profile,
                current_profile=baseline.profile,
                reason="Profile switching is not available on this mouse.",
            )

        if request.action == "start":
            if baseline.profile == request.target:
                self._remember_fresh(baseline)
                return self._outcome(
                    request,
                    "already_active",
                    baseline_profile=baseline.profile,
                    current_profile=baseline.profile,
                    reason="The requested profile was already active.",
                )
        else:
            if baseline.profile == request.target:
                self._clear_recovery(request)
                self._remember_fresh(baseline)
                return self._outcome(
                    request,
                    "already_restored",
                    baseline_profile=request.target,
                    current_profile=baseline.profile,
                    reason="The mouse was already back on the starting profile.",
                )
            if baseline.profile != request.expected_current:
                self._clear_recovery(request)
                self._remember_fresh(baseline)
                return self._outcome(
                    request,
                    "manual_override",
                    baseline_profile=request.target,
                    current_profile=baseline.profile,
                    reason="The active profile changed manually.",
                )
        restore_baseline = (
            request.target if request.action == "restore" else baseline.profile
        )

        try:
            _check_target(controller)
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return self._outcome(
                request,
                "unavailable",
                baseline_profile=baseline.profile,
                current_profile=baseline.profile,
                reason="Linux denied access to the mouse.",
            )
        except StaleSession as exc:
            return self._automation_guard_failed(
                request, controller, baseline, exc
            )
        interrupted = self._automation_check(request, controller, baseline)
        if interrupted is not None:
            return self._outcome(request, interrupted[0], reason=interrupted[1])

        if request.action == "start":
            existing = session_recovery.load_record()
            if session_recovery.record_exists() and existing is None:
                return self._outcome(
                    request,
                    "failed",
                    baseline_profile=baseline.profile,
                    current_profile=baseline.profile,
                    reason="The previous game-session record could not be read; no profile was switched.",
                )
            if existing is not None and existing["session_id"] != request.session_id:
                return self._outcome(
                    request,
                    "failed",
                    baseline_profile=baseline.profile,
                    current_profile=baseline.profile,
                    reason="An earlier game session still needs review before starting another.",
                )
            if not session_recovery.write_record(
                session_id=request.session_id,
                enrollment_id=request.enrollment_id,
                source=request.source,
                baseline=baseline.profile,
                target=request.target,
                generation=request.generation,
            ):
                return self._outcome(
                    request,
                    "failed",
                    baseline_profile=baseline.profile,
                    current_profile=baseline.profile,
                    reason=session_recovery.recovery_error(),
                )
            interrupted = self._automation_check(request, controller, baseline)
            if interrupted is not None:
                self._clear_recovery(request)
                return self._outcome(request, interrupted[0], reason=interrupted[1])

        # The recovery file may have taken time to persist. CID/MID alone
        # cannot distinguish two paired mice of the same model.
        if baseline.via_receiver and baseline.rf_id:
            try:
                pairing = controller.transport.receiver_online()
            except (OSError, ProtocolError):
                pairing = None
            if not pairing or not pairing.get("online") or pairing.get("rf_id") != baseline.rf_id:
                if pairing and pairing.get("rf_id") and pairing["rf_id"] != baseline.rf_id:
                    self._invalidate_edits()
                self._request_full_refresh()
                if request.action == "start":
                    self._clear_recovery(request)
                return self._outcome(request, "stale", reason="Could not confirm the paired mouse.")

        interrupted = self._automation_check(request, controller, baseline, begin_write=True)
        if interrupted is not None:
            if request.action == "start":
                self._clear_recovery(request)
            return self._outcome(request, interrupted[0], reason=interrupted[1])

        write_attempted = True
        try:
            OPERATIONS["profile"](controller, request.target)
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return self._outcome(
                request,
                "failed",
                baseline_profile=restore_baseline,
                current_profile=baseline.profile,
                write_attempted=write_attempted,
                reason="Linux denied access while switching the profile.",
            )
        except StaleSession as exc:
            self._cancel_stale_edits(exc)
            return self._outcome(
                request,
                "failed",
                baseline_profile=restore_baseline,
                current_profile=None,
                write_attempted=write_attempted,
                reason="The mouse changed while switching the profile.",
            )
        except Exception as exc:
            if not isinstance(exc, (ProtocolError, ValueError, OSError)):
                logger.exception("automatic profile switch failed")
            self._request_full_refresh()
            recovered = self._recover_state(controller)
            return self._outcome(
                request,
                "failed",
                baseline_profile=restore_baseline,
                current_profile=self.state.profile if recovered else None,
                write_attempted=write_attempted,
                reason="The profile switch could not be confirmed.",
            )
        try:
            fresh = controller.read_full()
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return self._outcome(
                request,
                "failed",
                baseline_profile=restore_baseline,
                current_profile=None,
                write_attempted=write_attempted,
                reason="Linux denied access while checking the switch.",
            )
        except Exception:
            logger.exception("automatic profile verification failed")
            with self._lock:
                self._force_full = True
            return self._outcome(
                request,
                "failed",
                baseline_profile=restore_baseline,
                current_profile=None,
                write_attempted=write_attempted,
                reason="The new profile could not be verified.",
            )
        with self._lock:
            same_device = (
                self._controller is controller
                and self._identity(controller, fresh) == request.identity
                and self._generation == request.generation
            )
        if not same_device:
            self._invalidate_edits()
            self._request_full_refresh()
            return self._outcome(
                request,
                "stale",
                baseline_profile=restore_baseline,
                current_profile=fresh.profile,
                write_attempted=write_attempted,
                reason="The mouse identity changed while switching the profile.",
            )
        if fresh.profile not in (1, 2, 3, 4):
            self._request_full_refresh()
        self._remember_fresh(fresh)
        if fresh.profile != request.target:
            return self._outcome(
                request,
                "failed",
                baseline_profile=restore_baseline,
                current_profile=fresh.profile,
                write_attempted=write_attempted,
                reason="The mouse did not settle on the requested profile.",
            )
        if request.action == "restore":
            self._clear_recovery(request)
        with self._lock:
            interference = (
                request.cancelled
                or self._has_edits_locked()
                or self._manual_revision != request.manual_revision
            )
        return self._outcome(
            request,
            "applied",
            baseline_profile=restore_baseline,
            current_profile=fresh.profile,
            write_attempted=write_attempted,
            interference=interference,
        )

    @staticmethod
    def _clear_recovery(request: _AutomationRequest) -> None:
        if not session_recovery.clear_if_session(request.session_id):
            logger.warning("could not clear the game-session recovery record")

    def _automation_guard_failed(
        self,
        request: _AutomationRequest,
        controller,
        baseline: MouseState,
        exc: StaleSession,
    ) -> AutomationOutcome:
        try:
            fresh = controller.read_full()
        except PermissionDenied as denied:
            self._permission_failed(controller, denied)
            return self._outcome(
                request,
                "unavailable",
                baseline_profile=baseline.profile,
                current_profile=baseline.profile,
                reason="Linux denied access to the mouse.",
            )
        except Exception:
            self._cancel_stale_edits(exc)
            return self._outcome(
                request,
                "stale",
                baseline_profile=baseline.profile,
                current_profile=None,
                reason="The mouse changed before the switch.",
            )
        with self._lock:
            same_device = (
                self._controller is controller
                and self._identity(controller, fresh) == request.identity
            )
        if not same_device:
            self._cancel_stale_edits(exc)
            return self._outcome(
                request,
                "stale",
                baseline_profile=baseline.profile,
                current_profile=None,
                reason="The mouse changed before the switch.",
            )
        self._remember_fresh(fresh)
        self._request_full_refresh()
        status = "manual_override" if fresh.profile != baseline.profile else "failed"
        return self._outcome(
            request,
            status,
            baseline_profile=(
                request.target if request.action == "restore" else baseline.profile
            ),
            current_profile=fresh.profile,
            reason=(
                "The active profile changed manually."
                if fresh.profile != baseline.profile
                else "The mouse could not confirm its active profile."
            ),
        )

    def _apply_pending(self) -> None:
        controller = self._controller
        if controller is None:
            return
        if getattr(controller, "read_only", False):
            with self._lock:
                had_pending = bool(self._pending)
                self._pending.clear()
            if had_pending:
                self._toast(read_only_reason(controller.state) or "Device is read-only")
                # A direct caller can change a bound control before the worker
                # rejects the write. Re-emit so the window shows the real state.
                self._emit_state(controller.state, force=True)
            return
        with self._lock:
            # An edit may have arrived after the previous batch was taken
            # but before its manual profile switch closed the queue.
            refused = self._profile_unverified and self._has_edits_locked()
            pending = list(self._pending)
            self._pending.clear()
            if refused:
                self._force_full = True
                self._repaint_requested += 1
                pending = [op for op in pending if op.method in _READ_ONLY_METHODS]
        if refused:
            self._toast(_UNVERIFIED_MESSAGE)
        if not pending:
            return
        wrote = False
        index = 0
        while index < len(pending):
            queued = pending[index]
            index += 1
            if queued.guard is not None and not self._guard_matches(queued.guard):
                self._toast(
                    "Discarded a stale edit after the device, profile or "
                    "stage layout changed."
                )
                self._emit_state(controller.state, force=True)
                continue
            if queued.method == "profile":
                if wrote:
                    if not self._commit_segment(
                        controller,
                        [queued] + pending[index:],
                        before_profile=True,
                    ):
                        return
                    wrote = False
                if not self._switch_profile(controller, queued, pending[index:]):
                    return
                continue
            status = self._apply_operation(controller, queued)
            if status == "fatal":
                return
            if status == "ok":
                if (
                    queued.method not in _READ_ONLY_METHODS
                    and queued.method not in _NO_COMMIT_METHODS
                ):
                    wrote = True
            elif queued.method in _ORDER_BARRIER_METHODS:
                skipped = pending[index:]
                if skipped:
                    self._toast(self._skip_summary(skipped))
                return
        if wrote:
            self._commit_segment(controller, [], before_profile=False)

    def _guard_matches(self, guard: RequestGuard) -> bool:
        with self._lock:
            return self._guard_matches_locked(guard)

    def _guard_matches_locked(self, guard: RequestGuard) -> bool:
        return (
            guard.generation == self._generation
            and guard.profile == self._state.profile
            and guard.stage_count == self._state.stage_count
        )

    @staticmethod
    def _skip_summary(operations: list[_PendingOperation]) -> str:
        labels: list[str] = []
        for operation in operations:
            label = _METHOD_LABELS.get(
                operation.method, operation.method.replace("_", " ")
            )
            if label not in labels:
                labels.append(label)
        if not labels:
            return ""
        shown = ", ".join(labels[:4])
        if len(labels) > 4:
            shown += f" and {len(labels) - 4} more"
        return f"Skipped {len(operations)} queued change(s): {shown}."

    def _cancel_stale_edits(self, exc: StaleSession) -> None:
        self._disconnect(str(exc))
        self._toast(f"{exc} Queued changes cancelled.")

    def _pairing_changed(self, state: MouseState) -> bool:
        return bool(self._last_rf_id and state.rf_id and self._last_rf_id != state.rf_id)

    def _verified_refresh(self, controller, destination: int | None = None) -> MouseState:
        """A fresh snapshot can be valid but belong to a different edit target."""
        previous = self.state
        profile = previous.profile if destination is None else destination
        state = controller.read_full()
        if self._pairing_changed(state) or (
            state.cid, state.mid, state.profile
        ) != (previous.cid, previous.mid, profile):
            raise StaleSession("Mouse or profile changed while verifying the edit.")
        return state

    def _recover_state(self, controller) -> bool:
        try:
            state = self._verified_refresh(controller)
        except StaleSession as exc:
            self._cancel_stale_edits(exc)
            return False
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return False
        except Exception:
            logger.exception("failed to re-read state after a rejected write")
            return False
        self._last_full = time.monotonic()
        self._store_state(state, confirmed=True)
        self._emit_state(state, force=True)
        return True

    def _invalidate_edits(self) -> None:
        with self._lock:
            self._generation += 1
            self._pending.clear()
            queued = self._automation_request
            self._automation_request = None
            if self._automation_active is not None:
                self._automation_active.cancelled = True
        if queued is not None:
            self._finish_request(
                queued, "stale", reason="The device session was invalidated."
            )

    def _apply_operation(self, controller, queued: _PendingOperation) -> str:
        operation = OPERATIONS.get(queued.method)
        if operation is None:
            return "ok"
        try:
            result = operation(controller, *queued.args)
            full_refresh = queued.method in ("add_stage", "remove_stage")
            state = self._verified_refresh(controller) if full_refresh else controller.state
            if full_refresh:
                self._last_full = time.monotonic()
            self._store_state(state)
            self._emit_state(state, set())
            if queued.method == "probe_ultra_long_range" and result is False:
                self._toast(
                    "Could not read Ultra Long Range Mode. The current state is unknown."
                )
            return "ok"
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return "fatal"
        except StaleSession as exc:
            self._cancel_stale_edits(exc)
            return "fatal"
        except (ProtocolError, ValueError) as exc:
            # Re-read the confirmed state so a rejected write cannot leave the
            # UI showing an optimistic value that the mouse rejected.
            previous = self.state
            recovered = self._recover_state(controller)
            if self._controller is not controller:
                return "fatal"
            self._toast(str(exc))
            if not recovered or (previous.cid, previous.mid, previous.profile) != (
                self._state.cid, self._state.mid, self._state.profile
            ):
                self._invalidate_edits()
                return "fatal"
            return "failed" if controller is self._controller else "fatal"
        except Exception as exc:  # keep the HID loop alive
            logger.exception("setting operation failed")
            self._toast(f"Could not apply setting: {exc}")
            return "failed"

    def _commit_segment(
        self,
        controller,
        skipped: list[_PendingOperation],
        *,
        before_profile: bool,
    ) -> bool:
        try:
            controller.commit_settings()
        except StaleSession as exc:
            self._cancel_stale_edits(exc)
            return False
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return False
        except PersistenceUncertain as exc:
            prefix = (
                "Could not confirm queued changes were saved before switching profile"
                if before_profile
                else "Setting may have been saved, but persistence could not be confirmed"
            )
            message = f"{prefix}: {exc}"
            if skipped:
                message += f". {self._skip_summary(skipped)}"
            self._request_full_refresh()
            self._wake.set()
            self._toast(message)
            return False
        except (ProtocolError, ValueError) as exc:
            prefix = (
                "Could not save queued changes before switching profile"
                if before_profile
                else "Setting applied but not saved to onboard memory"
            )
            message = f"{prefix}: {exc}"
            if skipped:
                message += f". {self._skip_summary(skipped)}"
            self._toast(message)
            return False
        except Exception as exc:
            logger.exception("settings commit failed")
            prefix = (
                "Could not save queued changes before switching profile"
                if before_profile
                else "Setting applied but could not be saved"
            )
            message = f"{prefix}: {exc}"
            if skipped:
                message += f". {self._skip_summary(skipped)}"
            self._toast(message)
            return False
        try:
            state = self._verified_refresh(controller)
        except StaleSession as exc:
            self._cancel_stale_edits(exc)
            return False
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return False
        except (ProtocolError, ValueError) as exc:
            self._request_full_refresh()
            self._wake.set()
            message = f"Could not verify settings: {exc}"
            if skipped:
                message += f". {self._skip_summary(skipped)}"
            self._toast(message)
            return False
        except Exception as exc:
            logger.exception("settings verification failed")
            self._request_full_refresh()
            self._wake.set()
            message = f"Could not verify settings: {exc}"
            if skipped:
                message += f". {self._skip_summary(skipped)}"
            self._toast(message)
            return False
        self._last_full = time.monotonic()
        self._store_state(state, confirmed=True)
        self._emit_state(state, set())
        return True

    def _switch_profile(
        self,
        controller,
        queued: _PendingOperation,
        skipped: list[_PendingOperation],
    ) -> bool:
        with self._lock:
            self._profile_unverified = True
        try:
            OPERATIONS["profile"](controller, *queued.args)
        except StaleSession as exc:
            self._cancel_stale_edits(exc)
            return False
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return False
        except Exception as exc:
            if not isinstance(exc, (ProtocolError, ValueError, OSError)):
                logger.exception("profile switch failed")
            self._request_full_refresh()
            self._recover_state(controller)
            if self._controller is not controller:
                return False  # Recovery already reported the disconnect.
            message = f"Could not switch profile: {exc}"
            if skipped:
                message += f". {self._skip_summary(skipped)}"
            self._toast(message)
            return False
        try:
            state = self._verified_refresh(controller, queued.args[0])
        except StaleSession as exc:
            self._cancel_stale_edits(exc)
            return False
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return False
        except (ProtocolError, ValueError) as exc:
            self._request_full_refresh()
            self._wake.set()
            message = f"Could not verify settings after switching profile: {exc}"
            if skipped:
                message += f". {self._skip_summary(skipped)}"
            self._toast(message)
            return False
        except Exception as exc:
            logger.exception("profile verification failed")
            self._request_full_refresh()
            self._wake.set()
            message = f"Could not verify settings after switching profile: {exc}"
            if skipped:
                message += f". {self._skip_summary(skipped)}"
            self._toast(message)
            return False
        self._last_full = time.monotonic()
        self._store_state(state, confirmed=True)
        self._emit_state(state, set())
        return True

    def _write_support_report(self, path: str, include_raw: bool = False) -> None:
        controller = self._controller
        target = Path(path).expanduser()
        if controller is None:
            try:
                saved = diagnostics.write_discovery_report(
                    target,
                    interfaces=None,
                )
                self._toast(f"Discovery report saved: {saved}")
            except OSError as exc:
                self._toast(f"Could not write report: {exc}")
            except Exception as exc:
                logger.exception("discovery report creation failed")
                self._toast(f"Could not create discovery report: {exc}")
            return
        try:
            try:
                state = controller.read_full()
            except PermissionDenied as exc:
                self._permission_failed(controller, exc)
                return
            except ProtocolError:
                state = controller.state
            state = probe_range_for_report(controller)
            raw = controller.collect_raw_registers() if include_raw else None
            saved = diagnostics.write_report(
                target,
                state,
                controller.path,
                controller.caps,
                raw_registers=raw,
            )
            privacy = "raw registers included" if raw is not None else "sanitized"
            self._toast(f"Support report saved: {saved} ({privacy})")
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return
        except OSError as exc:
            self._toast(f"Could not write report: {exc}")
        except Exception as exc:
            logger.exception("support report creation failed")
            self._toast(f"Could not create support report: {exc}")

    def _drain_report_requests(self) -> None:
        with self._lock:
            report_requests = list(self._report_requests)
            self._report_requests.clear()
        for report_path, include_raw in report_requests:
            if self._stop.is_set():
                break
            self._write_support_report(report_path, include_raw)

    def _heartbeat_due(self, now: float, live_interval: float,
                       foreground: bool) -> bool:
        """Whether a hidden receiver liveness check is due now."""
        controller = self._controller
        return bool(
            not foreground
            and controller is not None
            and getattr(controller.info, "is_receiver", False)
            and now - self._last_online_ping >= live_interval
        )

    def _idle_wait(self) -> float:
        """Wait until the next unplug check, poll or refresh retry is due."""
        now = time.monotonic()
        live_interval, _full_interval = self._intervals()
        with self._lock:
            if self._pending or self._automation_request is not None:
                return 0.0
            force_requested = self._force_full or self._force_live
            if force_requested and now >= self._refresh_retry_at:
                return 0.0
            retry_at = self._refresh_retry_at
            last_path = self._last_path_check
            last_emit = self._last_emit
            foreground = self._foreground
            controller = self._controller
        deadlines = [
            max(0.0, last_path + 1.0 - now),
            max(0.0, last_emit + live_interval - now),
        ]
        if force_requested:
            deadlines.append(max(0.0, retry_at - now))
        if (
            controller is not None
            and getattr(getattr(controller, "info", None), "is_receiver", False)
            and not foreground
        ):
            deadlines.append(
                max(0.0, self._last_online_ping + live_interval - now)
            )
        return min(deadlines)

    def _reconnect_cap(self) -> float:
        """Keep retrying fast in the foreground, slowly while hidden."""
        with self._lock:
            foreground = self._foreground
        return 4.0 if foreground else 60.0

    def _check_online_heartbeat(self) -> None:
        """A cheap liveness ping, used only while the window is hidden."""
        controller = self._controller
        if controller is None or not controller.info.is_receiver:
            return
        try:
            status = controller.online_status()
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return
        if status is False:
            self._online_misses += 1
            if self._online_misses >= 2:
                self._disconnect(
                    "The paired mouse is offline; looking for another connected mouse."
                )
        elif status is True:
            self._online_misses = 0

    def _poll(self, force_full: bool = False) -> bool:
        controller = self._controller
        if controller is None:
            return False
        if not os.path.exists(controller.path):
            self._disconnect("Mouse disconnected.")
            return False
        now = time.monotonic()
        _live_interval, full_interval = self._intervals()
        try:
            with self._lock:
                unverified = self._profile_unverified
                # Keep the redraw request even if every forced read fails.
                if force_full or unverified:
                    self._repaint_requested += 1
            full = (
                force_full or unverified or self.waiting_for_mouse
                or now - self._last_full >= full_interval
            )
            if full:
                state = controller.read_full()
                self._last_full = now
            else:
                state = controller.read_live()
            # A receiver can answer while the mouse is asleep. Never publish
            # a partial profile or allow edits to survive that gap.
            lost_profile = (
                self._state.profile is not None and state.profile is None
                and (state.cid, state.mid) == (self._state.cid, self._state.mid)
            )
            if controller.info.is_receiver and (state.receiver_online is False or lost_profile):
                self._query_misses += 1
                self._last_emit = now
                if self._query_misses >= 2:
                    self._disconnect(
                        "The paired mouse is offline; looking for another connected mouse."
                    )
                else:
                    with self._lock:
                        self._waiting_path = controller.path
                        self._state = self._state.without_feature_access()
                    self._invalidate_edits()
                    self._emit_link(False, "Waiting for the paired mouse.")
                return False
            if self._pairing_changed(state) or (
                self._state.profile, self._state.cid, self._state.mid
            ) != (state.profile, state.cid, state.mid):
                self._invalidate_edits()
            self._query_misses = 0
            self._store_state(state, confirmed=full)
            if self.waiting_for_mouse:
                self._waiting_path = None
                self._emit_link(True, None)
            self._emit_state(state, set())
            self._last_emit = now
            return True
        except DeviceNotFound:
            self._disconnect("Mouse disconnected.")
            return False
        except PermissionDenied as exc:
            self._permission_failed(controller, exc)
            return False
        except StaleSession as exc:
            # Drop queued edits and the old UI snapshot before reconnecting.
            self._disconnect(str(exc))
            return False
        except ProtocolError as exc:
            self._query_misses += 1
            logger.warning("device poll failed (%d/4): %s", self._query_misses, exc)
            # Do not immediately retry in the 40 ms loop.  A sleeping mouse or
            # one dropped wireless reply would otherwise be polled again and
            # again until the miss counter disconnects it.
            self._last_emit = time.monotonic()
            message = str(exc)
            if self._query_misses >= 4:
                self._disconnect(message)
            return False
        except OSError as exc:
            self._disconnect(f"Device error: {exc}")
            return False

    def _run(self) -> None:
        backoff = 0.8
        while not self._stop.is_set():
            with self._lock:
                retry = self._retry_now
                self._retry_now = False
            with self._lock:
                preferred = self._preferred_path
            self._drain_report_requests()
            if (
                retry
                and self._controller is not None
                and preferred
                and self._controller.path != preferred
            ):
                self._disconnect(None)
            if self._controller is None:
                self._emit_link(False, self._last_link_error)
                if self._connect():
                    backoff = 0.8
                    continue
                self._wake.wait(0.15 if retry else backoff)
                self._wake.clear()
                backoff = min(backoff * 1.5, self._reconnect_cap())
                continue
            if time.monotonic() - self._last_path_check >= 1.0:
                self._last_path_check = time.monotonic()
                if not os.path.exists(self._controller.path):
                    self._disconnect("Mouse disconnected; looking for another connected mouse.")
                    continue
            with self._lock:
                rescan = self._rescan_devices
                self._rescan_devices = False
                has_pending = bool(self._pending)
                has_automation = self._automation_request is not None
            if rescan:
                try:
                    discovered = discover()
                except Exception:
                    logger.exception("device rescan failed")
                    discovered = []
                with self._lock:
                    self._available = discovered
            if has_pending:
                self._apply_pending()
            elif has_automation:
                self._apply_automation()
            else:
                live_interval, _full_interval = self._intervals()
                now = time.monotonic()
                with self._lock:
                    force_full = self._force_full
                    force_live = self._force_live
                    refresh_id = self._refresh_id
                    retry_due = now >= self._refresh_retry_at
                force_due = (force_full or force_live) and retry_due
                if force_due or now - self._last_emit >= live_interval:
                    ok = self._poll(force_full=force_full and retry_due)
                    self._last_online_ping = time.monotonic()
                    if force_due:
                        if ok:
                            with self._lock:
                                if self._refresh_id == refresh_id:
                                    self._force_full = False
                                    self._force_live = False
                                    self._refresh_failures = 0
                                    self._refresh_retry_at = 0.0
                        else:
                            with self._lock:
                                self._refresh_failures += 1
                                failed_attempt = self._refresh_failures
                                if failed_attempt >= 3:
                                    self._force_full = False
                                    self._force_live = False
                                    self._refresh_failures = 0
                                    self._refresh_retry_at = 0.0
                                else:
                                    self._refresh_retry_at = time.monotonic() + 1.0
                            if failed_attempt >= 3:
                                self._toast("Could not refresh device state.")
                            else:
                                self._toast("Could not refresh device state; retrying.")
                else:
                    with self._lock:
                        foreground = self._foreground
                    if self._heartbeat_due(now, live_interval, foreground):
                        self._last_online_ping = now
                        self._check_online_heartbeat()
            self._wake.wait(self._idle_wait())
            self._wake.clear()
        self._disconnect(None)


def _set_stage_dpi(controller: Controller, index: int, x: int, y: int) -> None:
    controller.set_stage_dpi(int(index), int(x), int(y))


def _set_angle(controller: Controller, degrees: int, enabled: bool) -> None:
    controller.set_angle(int(degrees), bool(enabled))


def _set_led(controller: Controller, mode: int, brightness: int, speed: int) -> None:
    controller.set_led_mode(int(mode), int(brightness), int(speed))


def _probe_range(controller: Controller | V2Controller) -> bool:
    if isinstance(controller, V2Controller):
        raise ProtocolError("Ultra Long Range detection requires a V1 mouse")
    return controller.probe_features(strict=False)


OPERATIONS: dict[str, Callable[..., Any]] = {
    "polling": lambda c, hz: c.set_polling(int(hz)),
    "active_stage": lambda c, index: c.set_active_stage(int(index)),
    "stage_dpi": _set_stage_dpi,
    "stage_dpi_active": lambda c, x, y: c.set_active_stage_dpi(int(x), int(y)),
    "stage_color": lambda c, index, color: c.set_stage_color(int(index), str(color)),
    "lift_off": lambda c, code: c.set_lift_off_code(int(code)),
    "debounce": lambda c, ms: c.set_debounce(int(ms)),
    "motion_sync": lambda c, enabled: c.set_motion_sync(bool(enabled)),
    "sleep": lambda c, seconds: c.set_sleep(int(seconds)),
    "ripple": lambda c, enabled: c.set_ripple(bool(enabled)),
    "straight_line": lambda c, enabled: c.set_straight_line(bool(enabled)),
    "angle": _set_angle,
    "performance": lambda c, enabled: c.set_performance_mode(bool(enabled)),
    "sensor_mode": lambda c, mode: c.set_sensor_mode(int(mode)),
    "button": lambda c, index, action, force=False: c.set_button_action(
        int(index), str(action), force=bool(force)
    ),
    "buttons_reset": lambda c: c.reset_buttons(),
    "add_stage": lambda c: c.add_stage(),
    "remove_stage": lambda c: c.remove_last_stage(),
    "led": _set_led,
    "profile": lambda c, profile: c.set_profile(int(profile)),
    "ultra_long_range": lambda c, enabled: c.set_ultra_long_range(bool(enabled)),
    "probe_ultra_long_range": _probe_range,
}


class DemoWorker:
    """Interactive fake MAD R+ used by --demo, docs and screenshot jobs."""

    def __init__(self, on_state: StateCallback, on_link: LinkCallback,
                 on_toast: ToastCallback | None = None,
                 live_seconds: float = 3.0, full_seconds: float = 30.0) -> None:
        self.on_state = on_state
        self.on_link = on_link
        self.on_toast = on_toast
        self._state = self._demo_state()
        self.on_manual_intent: Callable[[str], None] | None = None
        self._generation = 1
        self._connection_generation = 1
        self._stop = threading.Event()

    @staticmethod
    def _demo_state() -> MouseState:
        state = MouseState(
            vendor_id=0x373B,
            product_id=0x1040,
            usb_name="Compx MAD 8K DONGLE",
            cid=2,
            mid=54,
            model_name="MAD R +",
            brand="ATK",
            sensor="PAW3395",
            firmware="3.00",
            usb_bcd="1.12",
            via_receiver=True,
            receiver_name="MAD 8K Dongle",
            receiver_pid=0x1040,
            rf_id="A4 19 7C",
            receiver_online=True,
            wired=False,
            battery=76,
            charging=False,
            voltage_mv=3980,
            dpi=1600,
            dpi_y=1600,
            stages=[(400, 400), (800, 800), (1600, 1600), (3200, 3200)],
            active_stage=2,
            stage_count=4,
            polling_observed=True,
            stages_observed=True,
            stage_colors=["#4cd7d0", "#8ee36b", "#ff8a4c", "#ffd166"],
            polling_rate=8000,
            lod_code=1,
            lod_mm=1.0,
            debounce_ms=2,
            motion_sync=True,
            sleep_seconds=300,
            ripple_control=True,
            straight_line=False,
            angle_enabled=False,
            angle_degrees=0,
            performance_mode=True,
            sensor_mode=1,
            led_mode=1,
            led_brightness=1,
            led_speed=1,
            profile=2,
            buttons=[
                Button("Left", "Left click", action_id="left"),
                Button("Right", "Right click", action_id="right"),
                Button("Middle", "Middle click", action_id="middle"),
                Button("Back", "Back", action_id="back"),
                Button("Forward", "Forward", action_id="forward"),
            ],
            supports_angle=True,
            supports_performance_mode=True,
            supports_sensor_max=True,
            supports_button_remap=True,
            supports_lighting=True,
            supports_stage_colors=True,
            ultra_long_range=False,
            ultra_long_range_checked=True,
            ultra_long_range_reply_length=10,
        )
        model = devices.MODEL_BY_CIDMID.get((2, 54))
        receiver = devices.receiver_for(0x1040)
        capabilities.identify(state, model)
        capabilities.resolve(state, model, receiver)
        return state

    @property
    def connected(self) -> bool:
        return True

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def connection_generation(self) -> int:
        return self._connection_generation

    @property
    def can_switch_profiles(self) -> bool:
        return bool(
            self._state.profile in (1, 2, 3, 4)
            and not self._state.read_only
            and not self._state.telemetry_only
            and self._state.can_write("profile")
        )

    @property
    def state(self) -> MouseState:
        return copy.deepcopy(self._state)

    @property
    def device_path(self) -> str | None:
        return "/dev/hidraw-demo"

    @property
    def device_info(self) -> DeviceInfo | None:
        return self.available_devices()[0] if self.available_devices() else None

    @property
    def capabilities(self):
        state = copy.deepcopy(self._state)
        return capabilities.resolve(
            state,
            devices.MODEL_BY_CIDMID.get((2, 54)),
            devices.receiver_for(0x1040),
        )

    def start(self) -> None:
        self.on_link(True, None)
        self.on_state(copy.deepcopy(self._state), set())

    def stop(self, timeout: float = 2.5) -> None:
        self._stop.set()

    def refresh(self, full: bool = True) -> None:
        self.on_state(copy.deepcopy(self._state), set())

    def request_profile_transition(
        self,
        *,
        session_id: str,
        action: str,
        target: int,
        expected_current: int | None = None,
        generation: int | None = None,
        enrollment_id: str | None = None,
        source: str = "manual",
        expected_identity: DeviceIdentity | None = None,
        callback: Callable[[AutomationOutcome], None],
    ) -> bool:
        """Simulate the guarded transaction without HID writes or recovery files."""
        if action not in ("start", "restore") or target not in (1, 2, 3, 4):
            return False
        identity = identity_from_device(self._state, self.device_info)
        if source in ("gamemode", "linked") and (identity is None or not identity.has_strong):
            return False
        if expected_identity is not None and identity != expected_identity:
            return False
        if generation is not None and generation != self._generation:
            return False
        if not self.can_switch_profiles:
            return False
        baseline = int(self._state.profile or 0)
        write_attempted = False
        interference = False
        if action == "start":
            if baseline == target:
                status = "already_active"
                baseline_profile = target
            else:
                self._state.profile = target
                self.on_state(copy.deepcopy(self._state), set())
                status = "applied"
                baseline_profile = baseline
                write_attempted = True
        else:
            if (
                not isinstance(expected_current, int)
                or isinstance(expected_current, bool)
                or expected_current not in (1, 2, 3, 4)
            ):
                return False
            if baseline == target:
                status = "already_restored"
                baseline_profile = target
            elif baseline != expected_current:
                status = "manual_override"
                baseline_profile = target
            else:
                self._state.profile = target
                self.on_state(copy.deepcopy(self._state), set())
                status = "applied"
                baseline_profile = target
                write_attempted = True
        outcome = AutomationOutcome(
            request_id=uuid.uuid4().hex,
            session_id=session_id,
            action=action,
            status=status,
            target_profile=target,
            baseline_profile=baseline_profile,
            current_profile=self._state.profile,
            expected_current=expected_current,
            generation=self._generation,
            write_attempted=write_attempted,
            interference=interference,
        )
        callback(outcome)
        return True

    def cancel_automation(self, request_id: str | None = None) -> bool:
        return False

    def available_devices(self) -> list[DeviceInfo]:
        return [DeviceInfo(
            path="/dev/hidraw-demo",
            vendor_id=0x373B,
            product_id=0x1040,
            product_name="Compx MAD 8K DONGLE",
            bcd_device="0215",
            accessible=True,
        )]

    def select_device(self, path: str) -> None:
        return None

    def set_foreground(self, foreground: bool) -> None:
        return None

    def retry(self) -> None:
        return None

    def save_support_report(self, path: str, include_raw: bool = False) -> None:
        target = Path(path).expanduser()
        saved = diagnostics.write_report(
            target,
            self._state,
            "/dev/hidraw-demo",
            self.capabilities,
            raw_registers=None,
        )
        if self.on_toast is not None:
            self.on_toast(f"Support report saved: {saved} (sanitized)")

    def submit(
        self,
        method: str,
        *args,
        key: str | None = None,
        guard: RequestGuard | None = None,
    ) -> None:
        if method not in _READ_ONLY_METHODS and self.on_manual_intent is not None:
            try:
                self.on_manual_intent(method)
            except Exception:
                logger.exception("demo manual-intent callback failed")
        state = self._state
        try:
            if method == "polling":
                state.polling_rate = int(args[0])
            elif method == "active_stage":
                state.active_stage = int(args[0])
                state.dpi, state.dpi_y = state.stages[state.active_stage]
            elif method == "stage_dpi":
                index, x, y = int(args[0]), int(args[1]), int(args[2])
                state.stages[index] = (x, y)
                if index == state.active_stage:
                    state.dpi, state.dpi_y = x, y
            elif method == "stage_dpi_active":
                x, y = int(args[0]), int(args[1])
                index = state.active_stage
                state.stages[index] = (x, y)
                state.dpi, state.dpi_y = x, y
            elif method == "stage_color":
                index, color = int(args[0]), str(args[1])
                state.stage_colors[index] = color
            elif method == "lift_off":
                state.lod_code = int(args[0])
                state.lod_mm = {1: 1.0, 2: 2.0, 3: 0.7}.get(state.lod_code)
            elif method == "debounce":
                state.debounce_ms = int(args[0])
            elif method == "motion_sync":
                state.motion_sync = bool(args[0])
            elif method == "sleep":
                state.sleep_seconds = int(args[0])
            elif method == "ripple":
                state.ripple_control = bool(args[0])
            elif method == "straight_line":
                state.straight_line = bool(args[0])
            elif method == "angle":
                state.angle_degrees = int(args[0])
                state.angle_enabled = bool(args[1])
            elif method == "performance":
                state.sensor_mode = 1 if bool(args[0]) else 0
                state.performance_mode = bool(args[0])
            elif method == "sensor_mode":
                state.sensor_mode = int(args[0])
                state.performance_mode = state.sensor_mode != 0
            elif method == "button":
                index, action = int(args[0]), str(args[1])
                spec = BUTTON_ACTIONS.get(action)
                if spec is None or not (0 <= index < len(state.buttons)):
                    return
                button = state.buttons[index]
                state.buttons[index] = type(button)(
                    name=button.name,
                    action=spec[3],
                    raw="",
                    action_id=action,
                )
            elif method == "buttons_reset":
                for index, action in enumerate(DEFAULT_BUTTON_ACTIONS):
                    if index >= len(state.buttons):
                        break
                    button = state.buttons[index]
                    spec = BUTTON_ACTIONS[action]
                    state.buttons[index] = type(button)(
                        name=button.name,
                        action=spec[3],
                        raw="",
                        action_id=action,
                    )
            elif method == "add_stage":
                if state.stage_count < 8:
                    nx, ny = state.stages[-1] if state.stages else (800, 800)
                    state.stages.append((nx, ny))
                    state.stage_colors.append(
                        state.stage_colors[-1] if state.stage_colors else "#ffffff"
                    )
                    state.stage_count += 1
            elif method == "remove_stage":
                if state.stage_count > 1:
                    state.stage_count -= 1
                    state.stages = state.stages[:state.stage_count]
                    state.stage_colors = state.stage_colors[:state.stage_count]
                    state.active_stage = min(state.active_stage, state.stage_count - 1)
                    state.dpi, state.dpi_y = state.stages[state.active_stage]
            elif method == "led":
                state.led_mode, state.led_brightness, state.led_speed = map(int, args[:3])
            elif method == "profile":
                state.profile = int(args[0])
            elif method == "ultra_long_range":
                state.ultra_long_range = bool(args[0])
                state.ultra_long_range_checked = True
                state.ultra_long_range_reply_length = 10
            elif method == "probe_ultra_long_range":
                state.ultra_long_range_checked = True
        except (IndexError, TypeError, ValueError):
            return
        self._state = state
        self.on_state(copy.deepcopy(state), set())
