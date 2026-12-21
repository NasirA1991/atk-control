"""GTK page and dialogs for local Game Profiles."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk, Pango  # noqa: E402

from . import config, game_icons, game_library  # noqa: E402
from .game_detection import (  # noqa: E402
    TITLE_OFF,
    TITLE_WATCHING,
    TitleDetectionController,
    detectable_title,
)
from .game_files import game_file  # noqa: E402
from .game_hints import GameHints  # noqa: E402
from .game_icon_ui import GameAvatar, GameIconLoader  # noqa: E402
from .game_preview import (  # noqa: E402
    PROFILE_SCOPE_NOTE,
    format_age,
    preview_rows,
    snapshot_is_stale,
    summary_line,
    values_from_state,
)
from .game_profiles import (  # noqa: E402
    PROFILE_COUNT,
    GameRecord,
    default_profile_name,
    effective_target_slot,
    profile_choice_label,
    profile_name,
)

logger = logging.getLogger(__name__)


def _detection_source_label(source: str) -> str:
    return {
        "steam-log": "Steam's activity log",
        "steam-scopes": "Steam user scopes",
    }.get(source, "local game detection")


class _SignalHost:
    """Disconnect a one-use dialog's signal handlers after it closes."""

    def _track_connections(self) -> None:
        self._handlers: list[tuple[Gtk.Widget, int]] = []

    def _connect(self, widget: Gtk.Widget, signal: str, callback) -> int:
        handler = widget.connect(signal, callback)
        self._handlers.append((widget, handler))
        return handler

    def _disconnect_connections(self) -> None:
        for widget, handler in self._handlers:
            try:
                widget.disconnect(handler)
            except (TypeError, ValueError):
                pass
        self._handlers.clear()


class GameProfilesPage:
    """The dedicated Game Profiles page.

    It is deliberately independent from the device worker: this page only
    renders local profile metadata, reviewed snapshots and explicit library
    operations.
    """

    def __init__(self, window) -> None:
        self.window = window
        self.service = getattr(window, "_profile_service", None)
        self._icon_loader: GameIconLoader | None = None
        self._games_dialog: GamesDialog | None = None
        self._preview_dialog: ProfilePreviewDialog | None = None
        self._target_updating = False
        self._auto_updating = False
        self._names_signature: tuple[str | None, tuple[str, ...]] | None = None
        self._link_signature: object | None = None
        self._recovery_dialog: Adw.AlertDialog | None = None
        self._detection_consent_dialog: Adw.AlertDialog | None = None
        self._detection_updating = False
        self._detected_action_kind: str | None = None
        self._detected_target: int | None = None
        self._detection_platform_blocked = config.in_flatpak()
        self._hints = GameHints(self.refresh)
        self._icon_signature: tuple | None = None
        self._closed = False
        self._build()
        self.refresh()

    # -- construction ------------------------------------------------------
    def _build(self) -> None:
        self.scroller, self.root = self.window._page("Game Profiles", "")
        self.widget = self.scroller
        if self.service is None:
            self.root.append(self.window._label(
                "Local profile data is unavailable. Game Profiles needs the "
                "application's local profile store.",
                "row-sub", wrap=True,
            ))
            return
        self.notice_label = self.window._label("", "row-sub", wrap=True)
        self.root.append(self.notice_label)
        self._build_hero()
        self._build_controls()
        self._build_detection_card()
        self._build_recovery_card()
        self._build_session_card()
        self.scroller.connect("map", lambda *_: self.refresh())
        self.scroller.connect("unmap", lambda *_: self._hints.stop())

    def _hero_cell(self, icon_name: str, caption: str):
        cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        cell.set_hexpand(True)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        head.append(Gtk.Image.new_from_icon_name(icon_name))
        caption_label = self.window._label(caption, "row-title")
        head.append(caption_label)
        cell.append(head)
        name_label = self.window._label("—", "metric-value", wrap=True)
        name_label.set_max_width_chars(24)
        name_label.set_tooltip_text("")
        cell.append(name_label)
        summary_label = self.window._label("—", "row-sub", wrap=True)
        cell.append(summary_label)
        return cell, caption_label, name_label, summary_label

    def _build_hero(self) -> None:
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        hero.add_css_class("hero-card")
        left, self.current_caption, self.current_name, self.current_summary = self._hero_cell(
            "computer-symbolic", "Current"
        )
        right, self.target_caption, self.target_name, self.target_summary = self._hero_cell(
            "applications-games-symbolic", "Gaming profile"
        )
        arrow = Gtk.Image.new_from_icon_name("go-next-symbolic")
        arrow.set_valign(Gtk.Align.CENTER)
        hero.append(left)
        hero.append(arrow)
        hero.append(right)
        self.root.append(hero)

    def _build_controls(self) -> None:
        card, body = self.window._card()
        self.target_dropdown = Gtk.DropDown.new_from_strings(
            [default_profile_name(slot) for slot in range(1, PROFILE_COUNT + 1)]
        )
        self.target_dropdown.set_hexpand(True)
        self.target_dropdown.connect("notify::selected", self._target_changed)
        self.window._setting_row(
            "Use profile", "Set up onboard profiles in Device.", self.target_dropdown, body
        )
        body.append(Gtk.Separator())

        linked = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        linked.set_valign(Gtk.Align.CENTER)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)
        self.linked_title = self.window._label("Linked games", "row-title")
        self.linked_title.set_tooltip_text(
            "Choose the games that use this profile."
        )
        self.linked_subtitle = self.window._label("", "row-sub", wrap=True)
        text.append(self.linked_title)
        text.append(self.linked_subtitle)
        linked.append(text)
        right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        right.set_valign(Gtk.Align.CENTER)
        self.linked_summary_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        right.append(self.linked_summary_box)
        self.linked_button = Gtk.Button()
        self.linked_button.add_css_class("pill")
        linked_child = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.linked_button_label = self.window._label("", "row-title")
        linked_child.append(self.linked_button_label)
        linked_child.append(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.linked_button.set_child(linked_child)
        self.linked_button.connect("clicked", lambda *_: self._open_games_dialog())
        right.append(self.linked_button)
        linked.append(right)
        body.append(linked)
        body.append(Gtk.Separator())

        detection = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        detection.set_valign(Gtk.Align.CENTER)
        detection_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        detection_text.set_hexpand(True)
        self.detection_title = self.window._label(
            "When a game starts", "row-title"
        )
        self.detection_subtitle = self.window._label("", "row-sub", wrap=True)
        detection_text.append(self.detection_title)
        detection_text.append(self.detection_subtitle)
        detection.append(detection_text)
        self.launch_mode = Gtk.DropDown.new_from_strings([
            "Manual", "Suggest profile", "Switch automatically",
        ])
        self._requested_mode = 1
        self.launch_mode.set_valign(Gtk.Align.CENTER)
        self.launch_mode.connect("notify::selected", self._launch_mode_changed)
        self.window._set_a11y_label(self.launch_mode, "When a game starts")
        self.include_files = Gtk.Button(label="Include game files")
        self.include_files.add_css_class("flat")
        self.include_files.connect("clicked", lambda *_: self._ask_detection_consent(
            self.service.launch_mode() if self.service else 1
        ))
        detection.append(self.include_files)
        detection.append(self.launch_mode)
        body.append(detection)
        body.append(Gtk.Separator())

        self.details_button = Gtk.Button(label="View settings")
        self.details_button.add_css_class("pill")
        self.details_button.connect("clicked", lambda *_: self._open_preview())
        self.window._setting_row("Mouse settings", "", self.details_button, body)
        self.root.append(card)

    def _build_detection_card(self) -> None:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("card")
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        line.set_valign(Gtk.Align.CENTER)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)
        self.detected_icon = Gtk.Box()
        self.detected_icon.set_valign(Gtk.Align.CENTER)
        line.append(self.detected_icon)
        self.detected_title = self.window._label("", "row-title", wrap=True)
        self.detected_detail = self.window._label("", "row-sub", wrap=True)
        text.append(self.detected_title)
        text.append(self.detected_detail)
        line.append(text)
        self.detected_action = Gtk.Button()
        self.detected_action.add_css_class("suggested-action")
        self.detected_action.connect("clicked", lambda *_: self._detected_action_clicked())
        line.append(self.detected_action)
        card.append(line)
        self.detection_card = card
        card.set_visible(False)
        self.root.append(card)

    def _build_recovery_card(self) -> None:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        card.add_css_class("card")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = self.window._label("Previous gaming session", "card-title")
        title.set_hexpand(True)
        head.append(title)
        head.append(self.window._label("REVIEW", "status-pill warning"))
        card.append(head)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        card.append(body)
        self.recovery_detail = self.window._label("", "row-sub", wrap=True)
        self.recovery_current = self.window._label("", "row-sub", wrap=True)
        self.recovery_note = self.window._label(
            "No automatic restore was attempted. ATK Control re-reads the "
            "current mouse state before restoring anything.",
            "row-sub", wrap=True,
        )
        body.append(self.recovery_detail)
        body.append(self.recovery_current)
        body.append(self.recovery_note)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        self.recovery_review_button = Gtk.Button(label="Review previous session")
        self.recovery_review_button.add_css_class("suggested-action")
        self.recovery_review_button.set_tooltip_text(
            "Inspect the last known starting and session profiles before restoring."
        )
        self.recovery_review_button.connect("clicked", lambda *_: self._review_recovery())
        self.recovery_clear_button = Gtk.Button(label="Clear unreadable record")
        self.recovery_clear_button.connect("clicked", lambda *_: self._confirm_clear_unreadable())
        actions.append(self.recovery_review_button)
        actions.append(self.recovery_clear_button)
        body.append(actions)
        self.recovery_actions = actions
        self.recovery_card = card
        card.set_visible(False)
        self.root.append(card)

    def _build_session_card(self) -> None:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        card.add_css_class("card")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = self.window._label("Gaming session", "card-title")
        title.set_hexpand(True)
        head.append(title)
        self.session_pill = self.window._label("OFF", "status-pill offline")
        self.session_pill.set_valign(Gtk.Align.CENTER)
        head.append(self.session_pill)
        card.append(head)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        card.append(body)
        self.auto_switch = Gtk.Switch()
        self.auto_switch.set_valign(Gtk.Align.CENTER)
        self.auto_switch.connect("notify::active", self._auto_switch_changed)
        self.advanced = Gtk.Expander(label="GameMode settings")
        self.advanced.set_margin_start(8)
        self.advanced.set_margin_end(8)
        self.advanced.set_child(self.window._setting_row(
            "Switch with GameMode",
            "Any app using GameMode can trigger this profile, even if it isn’t linked.",
            self.auto_switch,
        ))
        self.session_status = self.window._label(
            "No gaming session active.", "row-title", wrap=True
        )
        self.session_detail = self.window._label("", "row-sub", wrap=True)
        body.append(self.session_status)
        body.append(self.session_detail)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        self.start_button = Gtk.Button(label="Start gaming session")
        self.start_button.add_css_class("suggested-action")
        self.start_button.set_tooltip_text(
            "Switch to the selected profile for a manual session. End restores "
            "the profile that was active before it."
        )
        self.start_button.connect("clicked", lambda *_: self._start_manual())
        self.end_button = Gtk.Button(label="End and restore")
        self.end_button.set_tooltip_text(
            "Switch back to the profile that was active before the session."
        )
        self.end_button.connect("clicked", lambda *_: self._end_manual())
        actions.append(self.start_button)
        actions.append(self.end_button)
        body.append(actions)
        self.session_actions = actions
        self.session_card = card
        self.root.append(card)
        self.root.append(self.advanced)

    # -- helpers -----------------------------------------------------------
    def _icon_loader_if_needed(self) -> GameIconLoader:
        if self._icon_loader is None:
            self._icon_loader = GameIconLoader()
        return self._icon_loader

    def _effective_target(self) -> int | None:
        if self.service is None or self.service.active_id is None:
            return None
        view = self._session_view()
        if self._target_locked(view) and view.target is not None:
            return view.target
        stored = self.service.target_slot()
        state = self.window._state
        current = state.profile if state is not None else None
        return effective_target_slot(stored, current)

    def _manager(self):
        return getattr(self.window, "game_session", None)

    def _session_view(self):
        manager = self._manager()
        return manager.view if manager is not None else None

    @staticmethod
    def _target_locked(view) -> bool:
        return bool(
            view is not None
            and getattr(view, "source", None) in ("manual", "gamemode", "linked")
            and getattr(view, "phase", None) in ("starting", "active", "ending")
        )

    def _display_names(self) -> Sequence[str]:
        if self.service is not None and self.service.names:
            return self.service.names
        return tuple(
            default_profile_name(slot) for slot in range(1, PROFILE_COUNT + 1)
        )

    def _recovery_names(self, record) -> Sequence[str]:
        names = None
        enrollment = record.get("enrollment_id") if record else None
        if enrollment and self.service is not None:
            names = self.service.store.names(enrollment)
        return names or self._display_names()

    def _current_profile_slot(self) -> int | None:
        state = self.window._state
        if not self.window._connected or state is None:
            return None
        profile = getattr(state, "profile", None)
        return profile if profile in (1, 2, 3, 4) else None

    def _record_enrollment_matches(self, record) -> bool:
        enrollment = record.get("enrollment_id") if record else None
        if not enrollment:
            return True
        return bool(self.service is not None and self.service.active_id == enrollment)

    def on_session_changed(self, _view=None) -> None:
        if self.service is None or not hasattr(self, "session_card"):
            return
        self.refresh()

    def on_detection_changed(self, _view=None) -> None:
        if self.service is None or not hasattr(self, "launch_mode"):
            return
        self.refresh()

    # -- gaming sessions ---------------------------------------------------
    def _session_texts(self, view, names: Sequence[str]):
        def slot_name(slot) -> str:
            if slot in (1, 2, 3, 4):
                return profile_name(names, slot)
            return "the selected profile"

        baseline = slot_name(getattr(view, "baseline", None))
        target = slot_name(view.target or view.auto_target)
        phase = getattr(view, "phase", "idle")
        source = getattr(view, "source", None)
        observer = getattr(view, "observer_state", "off")
        if not getattr(view, "link", False) and phase in ("idle", "waiting"):
            return (
                "OFF",
                "offline",
                "No mouse connected",
                "Connect a supported mouse to use gaming sessions.",
            )
        if phase == "active":
            if source == "linked":
                return ("ACTIVE", "", "Game profile active",
                        f"Return to {baseline} when linked games close.")
            if source == "gamemode":
                return (
                    "ACTIVE",
                    "",
                    "GameMode session active",
                    f"{target} is active; {baseline} is restored when GameMode ends.",
                )
            if source == "manual":
                return (
                    "ACTIVE",
                    "",
                    "",
                    f"End this session to return to {baseline}.",
                )
            return ("ACTIVE", "", "Gaming session active", f"{target} is active.")
        if phase == "starting":
            return (
                "STARTING",
                "warning",
                "Starting gaming session",
                f"Switching to {target}…",
            )
        if phase == "ending":
            if source == "recovery":
                return (
                    "CHECKING",
                    "warning",
                    "Checking previous session",
                    "Re-reading the active profile before any restore.",
                )
            return (
                "RESTORING",
                "warning",
                "Restoring starting profile",
                f"Returning to {baseline}…",
            )
        if phase == "review":
            return (
                "REVIEW",
                "warning",
                "Previous gaming session needs review",
                "Review the record below before starting another session.",
            )
        if phase == "waiting":
            if getattr(view, "auto_start_scheduled", False):
                return (
                    "STARTING",
                    "warning",
                    "GameMode started",
                    f"Switching to {target} shortly.",
                )
            if observer == "active":
                return (
                    "ACTIVE",
                    "warning",
                    "GameMode is active",
                    "Automatic switching waits for the next GameMode session.",
                )
            if observer == "inactive":
                return (
                    "WATCHING",
                    "",
                    "Watching GameMode",
                    f"Automatic switching is on and will use {target}.",
                )
            if observer == "connecting":
                return (
                    "CHECKING",
                    "warning",
                    "Checking GameMode",
                    "Waiting for a stable inactive baseline.",
                )
            if observer == "unavailable":
                return (
                    "PAUSED",
                    "offline",
                    "GameMode is unavailable",
                    getattr(view, "observer_reason", "")
                    or "Automatic switching cannot run until GameMode is available.",
                )
            if observer == "unknown":
                return (
                    "PAUSED",
                    "offline",
                    "GameMode state is unknown",
                    "Automatic switching is paused until the signal is known.",
                )
            if observer == "off":
                return (
                    "OFF",
                    "offline",
                    "Automatic switching is off",
                    "Use Start for a manual session.",
                )
        if getattr(view, "auto_enabled", False):
            return (
                "WATCHING",
                "",
                "Watching GameMode",
                f"Automatic switching is on and will use {target}.",
            )
        return (
            "OFF",
            "offline",
            "",
            "Start now and return to your previous profile when you finish.",
        )

    def _refresh_session(self, view) -> None:
        if not hasattr(self, "session_card"):
            return
        assert self.service is not None
        manager = self._manager()
        if view is None or manager is None:
            self._auto_updating = True
            try:
                self.auto_switch.set_active(False)
            finally:
                self._auto_updating = False
            self.auto_switch.set_sensitive(False)
            self.auto_switch.set_tooltip_text(
                "The session controller is not attached to this window."
            )
            self._set_session_pill("OFF", "offline")
            self.session_status.set_visible(True)
            self.session_status.set_text("Gaming sessions unavailable")
            self.session_detail.set_text(
                "The session controller is not attached to this window."
            )
            self.session_detail.set_visible(True)
            self.start_button.set_visible(False)
            self.end_button.set_visible(False)
            self.session_actions.set_visible(False)
            return

        names = self._display_names()
        pill, css, status, fallback = self._session_texts(view, names)
        linked = self.service.launch_mode() == 2
        if linked and view.auto_enabled and view.phase in ("waiting", "idle"):
            pill, css, status, fallback = "AUTO", "", "Automatic switching", ""
            if view.observer_state in ("unknown", "off", "unavailable"):
                pill, css, status = "PAUSED", "offline", "Waiting for game detection"
        if pill == "OFF" and self.service.detection_enabled():
            pill = "IDLE"
        self._set_session_pill(pill, css)
        self.session_status.set_text(status)
        self.session_status.set_visible(bool(status))
        detail = getattr(view, "message", "") or fallback
        if linked and view.auto_enabled and view.phase in ("waiting", "idle", "active"):
            detail = fallback if view.source != "manual" else detail
        self.session_detail.set_text(detail)
        self.session_detail.set_visible(bool(detail))

        self._auto_updating = True
        try:
            self.auto_switch.set_active(bool(view.auto_enabled and not linked))
        finally:
            self._auto_updating = False
        identity = self.service.identity
        can_identify = identity is not None and identity.has_strong
        can_toggle = bool(
            self.service.active_id is not None
            and self.service.store.writable
            and not view.auto_locked
            and (view.auto_enabled or (can_identify and self.window.worker.can_switch_profiles))
        )
        self.auto_switch.set_sensitive(can_toggle and not linked)
        self.advanced.set_visible(not linked)
        if self.auto_switch.get_active():
            self.advanced.set_expanded(True)
        if view.auto_locked:
            toggle_tip = "End the active gaming session before changing automatic switching."
        elif self.service.active_id is None:
            toggle_tip = "Confirm or save this mouse before enabling automatic switching."
        elif not can_identify:
            toggle_tip = "Automatic switching needs a unique mouse identity. Use Start instead."
        elif not self.window.worker.can_switch_profiles:
            toggle_tip = "Profile switching is unavailable on this mouse."
        elif not self.service.store.writable:
            toggle_tip = "The local game-profile store is read-only."
        else:
            toggle_tip = "Opt-in: use the selected profile while GameMode is active."
        self.auto_switch.set_tooltip_text(toggle_tip)

        self.start_button.set_sensitive(bool(view.can_start_manual))
        self.end_button.set_sensitive(bool(view.can_end))
        show_end = bool(
            view.source in ("manual", "gamemode", "linked")
            and view.phase in ("starting", "active", "ending")
        )
        self.start_button.set_visible(not show_end)
        self.end_button.set_visible(show_end)
        recovery_pending = bool(view.source == "recovery" and view.phase == "ending")
        self.session_actions.set_visible(not recovery_pending)
        if view.can_start_manual:
            self.start_button.set_tooltip_text(
                "Switch to the selected profile for a manual session. End restores "
                "the profile that was active before it."
            )
        elif view.recovery is not None or view.recovery_unreadable:
            self.start_button.set_tooltip_text(
                "Resolve the previous gaming session before starting another."
            )
        else:
            self.start_button.set_tooltip_text(
                getattr(view, "message", "") or "Profile switching is unavailable."
            )

    def _set_session_pill(self, text: str, css: str) -> None:
        self.session_pill.set_text(text)
        for name in ("offline", "warning"):
            self.session_pill.remove_css_class(name)
        if css:
            self.session_pill.add_css_class(css)

    def _refresh_recovery(self, view) -> None:
        if not hasattr(self, "recovery_card"):
            return
        if (
            view is None
            or view.phase != "review"
            or (view.recovery is None and not view.recovery_unreadable)
        ):
            self.recovery_card.set_visible(False)
            return
        self.recovery_card.set_visible(True)
        if view.recovery_unreadable:
            self.recovery_detail.set_text(
                "The previous-session record could not be read. No automatic "
                "restore is possible, and no profile was changed."
            )
            self.recovery_current.set_text("")
            self.recovery_current.set_visible(False)
            self.recovery_note.set_text(
                "Clearing the record only removes this local warning."
            )
            self.recovery_review_button.set_visible(False)
            self.recovery_clear_button.set_visible(True)
            self.recovery_clear_button.set_sensitive(bool(view.can_dismiss_recovery))
            self.recovery_actions.set_visible(True)
            return
        record = view.recovery
        names = self._recovery_names(record)
        baseline = profile_name(names, record["baseline"])
        target = profile_name(names, record["target"])
        source = {"linked": "Linked game session", "gamemode": "GameMode session"}.get(record.get("source"), "Manual session")
        current_slot = self._current_profile_slot()
        current_names = self._display_names()
        current = (
            f"Current profile: {profile_name(current_names, current_slot)}."
            if current_slot is not None
            else "Current profile: unavailable (no mouse connected)."
        )
        if not self._record_enrollment_matches(record):
            current += " This record belongs to a different saved mouse."
        elif current_slot == record["baseline"]:
            current += " The starting profile is already active."
        elif current_slot is not None and current_slot != record["target"]:
            current += " The active profile changed manually."
        self.recovery_detail.set_text(
            f"Last recorded {format_age(record['created_at'])}: started on "
            f"{baseline}, switched to {target} ({source})."
        )
        self.recovery_current.set_text(current)
        self.recovery_current.set_visible(True)
        self.recovery_note.set_text(
            "No automatic restore was attempted. ATK Control re-reads the "
            "current mouse state before restoring anything."
        )
        self.recovery_review_button.set_visible(True)
        self.recovery_review_button.set_sensitive(
            bool(view.can_restore_recovery or view.can_dismiss_recovery)
        )
        self.recovery_clear_button.set_visible(False)
        self.recovery_actions.set_visible(True)

    def _review_recovery(self) -> None:
        manager = self._manager()
        view = self._session_view()
        if manager is None or view is None or view.recovery is None:
            return
        record = view.recovery
        names = self._recovery_names(record)
        baseline = profile_name(names, record["baseline"])
        target = profile_name(names, record["target"])
        source = {"linked": "Linked game session", "gamemode": "GameMode session"}.get(record.get("source"), "Manual session")
        current_slot = self._current_profile_slot()
        current_names = self._display_names()
        current_label = (
            profile_name(current_names, current_slot)
            if current_slot is not None
            else "unavailable (no mouse connected)"
        )
        matched = self._record_enrollment_matches(record)
        safe_restore = bool(
            view.can_restore_recovery
            and matched
            and current_slot == record["target"]
        )
        body = (
            f"Last recorded {format_age(record['created_at'])}: started on "
            f"{baseline}, switched to {target} ({source}).\n\n"
            f"Current profile: {current_label}.\n\n"
            "No automatic restore was attempted. ATK Control re-reads the mouse "
            "and verifies the active profile before switching."
        )
        if not matched:
            body += (
                "\n\nThis record belongs to a different saved mouse and cannot "
                "be applied to the connected mouse."
            )
        elif current_slot is None:
            body += "\n\nConnect the enrolled mouse to restore."
        elif current_slot == record["baseline"]:
            body += "\n\nThe starting profile is already active; no switch is needed."
        elif safe_restore:
            body += (
                f"\n\nRestore switches back to {baseline} only after the mouse "
                f"confirms that it is still on {target}."
            )
        else:
            body += (
                "\n\nThe current profile is neither the starting nor the session "
                "profile. No restore will be made."
            )
        dialog = Adw.AlertDialog(heading="Review previous session", body=body)
        dialog.add_response("cancel", "Cancel")
        if safe_restore:
            dialog.add_response("restore", f"Restore {baseline}")
            dialog.set_response_appearance(
                "restore", Adw.ResponseAppearance.SUGGESTED
            )
        if view.can_dismiss_recovery:
            label = (
                "Clear record"
                if safe_restore is False
                and (
                    current_slot == record["baseline"]
                    or not matched
                    or current_slot is None
                    or current_slot != record["target"]
                )
                else "Keep current"
            )
            dialog.add_response("clear", label)
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        self._recovery_dialog = dialog
        dialog.choose(self.window, None, self._recovery_response)

    def _recovery_response(self, dialog: Adw.AlertDialog, result) -> None:
        self._recovery_dialog = None
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            return
        manager = self._manager()
        if manager is None:
            return
        if response == "restore":
            if not manager.restore_recovery():
                self.window.toast(
                    manager.view.message or "Could not restore the previous session."
                )
        elif response == "clear":
            if not manager.dismiss_recovery():
                self.window.toast(
                    manager.view.message or "Could not clear the previous session record."
                )

    def _confirm_clear_unreadable(self) -> None:
        manager = self._manager()
        view = self._session_view()
        if manager is None or view is None or not view.recovery_unreadable:
            return
        dialog = Adw.AlertDialog(
            heading="Clear unreadable previous-session record?",
            body=(
                "The record cannot be read, so no restore can be made from it. "
                "Clearing it only removes this local warning; no profile is changed."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("clear", "Clear record")
        dialog.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        self._recovery_dialog = dialog
        dialog.choose(self.window, None, self._unreadable_clear_response)

    def _unreadable_clear_response(self, dialog: Adw.AlertDialog, result) -> None:
        self._recovery_dialog = None
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            return
        if response != "clear":
            return
        manager = self._manager()
        if manager is not None and not manager.dismiss_recovery():
            self.window.toast(
                manager.view.message or "Could not clear the previous session record."
            )

    # -- actions -----------------------------------------------------------
    def _start_manual(self) -> None:
        manager = self._manager()
        if manager is None:
            return
        if not manager.manual_start():
            self.window.toast(
                manager.view.message or "Could not start a gaming session."
            )

    def _end_manual(self) -> None:
        manager = self._manager()
        if manager is None:
            return
        if not manager.end_session():
            self.window.toast(
                manager.view.message or "Could not end the gaming session."
            )

    def _revert_auto_switch(self) -> None:
        view = self._session_view()
        desired = bool(view.auto_enabled) if view is not None else False
        self._auto_updating = True
        try:
            self.auto_switch.set_active(desired)
        finally:
            self._auto_updating = False

    def _auto_switch_changed(self, switch: Gtk.Switch, _param) -> None:
        if self._auto_updating or self.service is None:
            return
        manager = self._manager()
        view = self._session_view()
        if manager is None:
            self._revert_auto_switch()
            return
        enabled = bool(switch.get_active())
        if view is not None and view.auto_locked and not enabled:
            self._revert_auto_switch()
            self.window.toast(
                "End the active gaming session before changing automatic switching."
            )
            return
        if enabled and self.service.active_id is None:
            self._revert_auto_switch()
            self.window.toast(
                "Confirm or save this mouse before enabling automatic switching."
            )
            return
        if not self.service.store.writable:
            self._revert_auto_switch()
            self.window.toast(
                self.service.store.error or "The local game-profile store is read-only."
            )
            return
        if not self.service.set_automation_enabled(enabled):
            self._revert_auto_switch()
            self.window.toast(
                self.service.view.error or "Could not save automatic switching."
            )
            return
        self.refresh()

    # -- observed title detection -----------------------------------------
    def _detection_controller(self):
        return getattr(self.window, "game_detection", None)

    def _detection_view(self):
        controller = self._detection_controller()
        return controller.view if controller is not None else None

    def _launch_mode_changed(self, dropdown, _param) -> None:
        if self._detection_updating or self.service is None:
            return
        mode = dropdown.get_selected()
        self._refresh_detection()
        if not self.launch_mode.get_sensitive() or mode == self.service.launch_mode():
            return
        if mode == 2:
            identity = self.service.identity
            if self.service.automation_enabled():
                self.window.toast("Turn off GameMode in Gaming session first.")
                return
            if not (identity and identity.has_strong and self.window.worker.can_switch_profiles):
                self.window.toast("Automatic switching requires a uniquely identified, writable mouse.")
                return
        settings = self.service.store.detection(self.service.active_id)
        if mode == 2 or (mode and not settings.get("hints")):
            self._ask_detection_consent(mode)
        else:
            if not self.service.set_launch_mode(mode):
                self.window.toast("Could not save the game detection setting.")
            self._refresh_detection()

    def offer_detection(self) -> None:
        service = self.service
        if not service or not self.launch_mode.get_sensitive():
            return
        settings = service.store.detection(service.active_id)
        if settings.get("asked") or settings.get("files"):
            return
        for key in service.links():
            game = service.game(key)
            if game and (game_file(game.context_path) or (
                not settings.get("consent") and detectable_title(game.provider, game.provider_id)
            )):
                self._ask_detection_consent(1)
                return

    def _ask_detection_consent(self, mode: int = 1) -> None:
        if self.service is None or self._detection_consent_dialog is not None:
            return
        self._requested_mode = mode
        auto = mode == 2
        detail = (
            "Switch to the linked profile and restore the previous one on exit. "
            "Wine, ROM and less certain matches only show suggestions."
            if auto else "Get a profile suggestion when you launch a linked game."
        )
        dialog = Adw.AlertDialog(
            heading="Switch profiles automatically?" if auto else "Suggest game profiles?",
            body=detail + "\n\nATK Control checks local Steam activity. For linked game files "
            "it checks running apps and Wine or emulator arguments. "
            "Shared game signals (GameMode, game-performance or falcond) can suggest a profile here. "
            "No play history is saved.",
        )
        dialog.add_response("cancel", "No thanks")
        dialog.add_response("allow", "Enable switching" if auto else "Suggest profiles")
        dialog.set_response_appearance("allow", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        self._detection_consent_dialog = dialog
        dialog.choose(self.window, None, self._detection_consent_response, self.service.active_id)

    def _detection_consent_response(self, dialog: Adw.AlertDialog, result, enrollment_id) -> None:
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            response = "cancel"
        if dialog is not self._detection_consent_dialog:
            return
        self._detection_consent_dialog = None
        service = self.service
        if (service is None or enrollment_id is None or service.active_id != enrollment_id
                or not self.launch_mode.get_sensitive()):
            return
        if response == "allow":
            if self._requested_mode == 2 and not (
                service.identity and service.identity.has_strong
                and self.window.worker.can_switch_profiles
            ):
                self.window.toast("The mouse is no longer available for automatic switching.")
                return
            if not service.set_launch_mode(self._requested_mode, consent=True):
                self.window.toast(service.view.error or "Could not save game detection.")
        else:
            service.set_launch_mode(service.launch_mode())
        self.refresh()

    def _refresh_detection(self) -> None:
        if self.service is None:
            return
        controller = self._detection_controller()
        view = self._detection_view()
        active = self.service.active_id
        mode = self.service.launch_mode()
        self._detection_updating = True
        try:
            self.launch_mode.set_selected(mode)
        finally:
            self._detection_updating = False
        session = self._session_view()
        self.launch_mode.set_sensitive(bool(
            active and self.service.store.writable and controller is not None
            and not self._detection_platform_blocked and not (session and session.auto_locked)
        ))
        settings = self.service.store.detection(active)
        legacy = bool(mode and not settings.get("files"))
        self.include_files.set_label("Include game files" if legacy else "Include other games")
        self.include_files.set_visible(bool(
            mode and not settings.get("hints") and self.launch_mode.get_sensitive()
        ))
        if (mode and active and settings.get("hints") and self.scroller.get_mapped()
                and self.window._connected and not self._detection_platform_blocked
                and not self.service.automation_enabled() and self.service.store.writable
                and isinstance(controller, TitleDetectionController) and not self._closed
                and session and session.can_start_manual):
            self._hints.start()
        else:
            self._hints.stop()
        if self._detection_platform_blocked:
            subtitle = "Game detection is unavailable inside Flatpak."
        elif not active:
            subtitle = "Save or confirm this mouse first."
        elif controller is None:
            subtitle = "Game detection is unavailable."
        elif not mode:
            subtitle = "Start sessions yourself."
        elif view is None or view.state == TITLE_OFF:
            subtitle = "Link a Steam game or choose a game file."
        elif view.state != TITLE_WATCHING:
            subtitle = view.reason or "Checking for linked games…"
        elif view.reason:
            subtitle = view.reason
        elif legacy:
            subtitle = "Steam only"
        elif mode == 2:
            subtitle = "Restore the previous profile on exit. Some games only support suggestions."
        else:
            subtitle = "You choose whether to switch."
        self.detection_subtitle.set_text(subtitle)
        self._refresh_detection_card(view, bool(mode))

    def _game_icon(self, games) -> None:
        """Reuse the library artwork, including user-selected icons."""
        record = None
        if self.service and len(games) == 1:
            link = games[0]
            for key, slot in self.service.links().items():
                if slot != link.slot:
                    continue
                game = self.service.game(key)
                if game and (
                    (link.provider == "file" and "file:" + game.context_path == link.provider_id)
                    or (game.provider, game.provider_id) == (link.provider, link.provider_id)
                ):
                    record = game
                    break
        signature = (record.id, record.title, record.icon) if record else None
        self.detected_icon.set_visible(record is not None)
        if signature == self._icon_signature:
            return
        self._icon_signature = signature
        for child in list(self.detected_icon):
            self.detected_icon.remove(child)
        if record:
            self.detected_icon.append(GameAvatar(
                record.title, record.id, record.icon, size=40, loader=self._icon_loader_if_needed(),
            ).widget)

    def _refresh_detection_card(self, view, enabled: bool) -> None:
        if not enabled or view is None or view.state != TITLE_WATCHING:
            self.detection_card.set_visible(False)
            self._detected_action_kind = None
            self._detected_target = None
            return
        match = getattr(view, "match", None)
        if match is None:
            self.detection_card.set_visible(False)
            self._detected_action_kind = None
            self._detected_target = None
            return
        games = getattr(match, "games", ())
        if not games:
            self.detection_card.set_visible(False)
            self._detected_action_kind = None
            self._detected_target = None
            return
        self._game_icon(games)
        titles = list(getattr(match, "titles", ()))
        if len(titles) == 1:
            headline = f"{titles[0]} is running"
        elif len(titles) == 2:
            headline = f"{titles[0]} and {titles[1]} are running"
        else:
            headline = ", ".join(titles[:-1]) + f" and {titles[-1]} are running"
        self.detected_title.set_text(headline)
        names = self._display_names()
        current = self._current_profile_slot()
        self.detected_action.set_visible(True)
        if match.conflict:
            slots = sorted(match.slots)
            labels = ", ".join(profile_name(names, slot) for slot in slots)
            self.detected_detail.set_text(
                f"Different profiles ({labels}). Open Linked games to choose."
            )
            self.detected_action.set_label("Open linked games")
            self.detected_action.set_sensitive(True)
            self._detected_action_kind = "conflict"
            self._detected_target = None
        else:
            slot = next(iter(match.slots))
            name = profile_name(names, slot)
            source = _detection_source_label(getattr(view, "source", ""))
            self._detected_action_kind = "use"
            self._detected_target = slot
            session = self._session_view()
            if (session and session.auto_start_scheduled
                    and self.service and self.service.launch_mode() == 2):
                self.detected_detail.set_text(f"Switching to {name}…")
                self.detected_action.set_visible(False)
                self._detected_action_kind = None
            elif current == slot:
                self.detected_detail.set_text(
                    f"Detected via {source}. {name} is already active."
                )
                self.detected_action.set_visible(False)
                self._detected_action_kind = None
            else:
                can_start = bool(session is not None and session.can_start_manual)
                self.detected_detail.set_text(
                    "Use End and restore when you finish playing."
                )
                self.detected_action.set_label(f"Use {name}")
                self.detected_action.set_sensitive(can_start)
                if not can_start:
                    self.detected_action.set_tooltip_text(
                        "End the current gaming session or resolve its review first."
                    )
                else:
                    self.detected_action.set_tooltip_text(f"Start a session using {name}")
        self.detection_card.set_visible(True)

    def _detected_action_clicked(self) -> None:
        if self._detected_action_kind == "conflict":
            self._open_games_dialog()
            return
        if self._detected_action_kind != "use" or self._detected_target is None:
            return
        manager = self._manager()
        view = self._detection_view()
        if (
            manager is None or view is None or view.state != TITLE_WATCHING
            or view.match.slots != {self._detected_target}
            or self.service is None or not self.service.detection_enabled()
        ):
            self.refresh()
            return
        if not manager.manual_start(target=self._detected_target):
            self.window.toast(
                manager.view.message or "Could not start that gaming session."
            )
        self.refresh()

    # -- public refresh ----------------------------------------------------
    def refresh(self) -> None:
        if self.service is None or not hasattr(self, "target_dropdown"):
            return
        state = self.window._state
        active = self.service.active_id
        names = self.service.names
        target = self._effective_target()
        self._refresh_hero(state, active, names, target)
        self._refresh_targets(active, names, target)
        self._refresh_linked(state, active, names, target)
        self._refresh_controls(active, target)
        self._refresh_notice(active)
        view = self._session_view()
        self._refresh_session(view)
        self._refresh_recovery(view)
        self._refresh_detection()
        self.session_card.set_visible(True)
        hint = self._hints.sources
        detection = self._detection_view()
        if (hint and view and view.can_start_manual and target and target != self._current_profile_slot()
                and not self.detection_card.get_visible() and detection and not detection.running
                and not view.auto_start_scheduled and view.phase in ("idle", "waiting")):
            self.session_status.set_text("Gaming activity detected")
            self.session_status.set_visible(True)
            self.session_detail.set_text(" + ".join(sorted(hint)) + " · Game title unknown")
            self.session_detail.set_visible(True)
            self._set_session_pill("SUGGESTION", "")
            self.start_button.set_label(f"Use {profile_name(names, target)}")
            self.start_button.add_css_class("suggested-action")
        elif self._detected_action_kind == "use" and view and view.can_start_manual:
            # Offer a second action only if it selects a different bank.
            if self._detected_target == target:
                self.start_button.set_visible(False)
                self.session_actions.set_visible(False)
                if not view.auto_enabled and not view.message:
                    self.session_detail.set_visible(False)
                    self.session_card.set_visible(False)
            elif target is not None:
                self.start_button.set_label(f"Start with {profile_name(names, target)}")
                self.start_button.remove_css_class("suggested-action")
        else:
            self.start_button.set_label("Start gaming session")
            self.start_button.add_css_class("suggested-action")

    # -- hero and profile selection ---------------------------------------
    def _refresh_hero(
        self,
        state,
        active: str | None,
        names: Sequence[str],
        target: int | None,
    ) -> None:
        assert self.service is not None
        connected = bool(self.window._connected and state is not None)
        current = state.profile if connected and state.profile else None
        view = self._session_view()
        returning = self._target_locked(view) and view.baseline is not None
        self.current_caption.set_text("Return to" if returning else "Current")
        self.target_caption.set_text("In game" if returning else "Gaming profile")
        if returning:
            current = view.baseline
        current_label = profile_name(names, current) if current else "—"
        self.current_name.set_text(current_label)
        self.current_name.set_tooltip_text(
            profile_choice_label(names, current) if current else ""
        )
        if returning:
            snapshot = self.service.snapshot(current)
            self.current_summary.set_text(summary_line(snapshot["values"]) if snapshot else "")
        elif current and not state.telemetry_only:
            self.current_summary.set_text(summary_line(values_from_state(state)))
        else:
            self.current_summary.set_text("—")

        if active is not None and target is not None:
            target_name = profile_name(names, target)
            self.target_name.set_text(target_name)
            self.target_name.set_tooltip_text(profile_choice_label(names, target))
            live = bool(connected and state.profile == target and not state.telemetry_only)
            if live:
                target_summary = summary_line(values_from_state(state))
            else:
                snapshot = self.service.snapshot(target)
                target_summary = (
                    summary_line(snapshot["values"])
                    if snapshot is not None
                    else "No snapshot yet"
                )
            self.target_summary.set_text(target_summary)
        else:
            self.target_name.set_text("—")
            self.target_name.set_tooltip_text("")
            self.target_summary.set_text("—")

    def _refresh_targets(
        self, active: str | None, names: Sequence[str], target: int | None
    ) -> None:
        assert self.service is not None
        view = self._session_view()
        locked = self._target_locked(view)
        signature = (active, tuple(names))
        labels = [profile_name(names, slot) for slot in range(1, PROFILE_COUNT + 1)]
        self._target_updating = True
        try:
            if signature != self._names_signature:
                self._names_signature = signature
                self.target_dropdown.set_model(Gtk.StringList.new(labels))
            if target is not None:
                self.target_dropdown.set_selected(target - 1)
            self.target_dropdown.set_sensitive(
                bool(active is not None and self.service.store.writable and not locked)
            )
            self.target_dropdown.set_tooltip_text(
                "End the active gaming session before changing its target."
                if locked
                else (
                    "Profile selected for local links and gaming sessions"
                    if active is not None
                    else "Open Device to confirm or save this mouse first"
                )
            )
        finally:
            self._target_updating = False

    def _target_changed(self, *_args) -> None:
        if self._target_updating or self.service is None:
            return
        selected = self.target_dropdown.get_selected()
        if selected < 0 or selected >= PROFILE_COUNT:
            return
        if self._target_locked(self._session_view()):
            self._refresh_targets(
                self.service.active_id, self.service.names, self._effective_target()
            )
            return
        slot = selected + 1
        active = self.service.active_id
        if active is None or not self.service.store.writable:
            self._refresh_targets(active, self.service.names, self._effective_target())
            return
        if not self.service.set_target_slot(slot):
            self.window.toast(self.service.view.error or "Could not save that profile selection.")
            self._refresh_targets(active, self.service.names, self._effective_target())
            return
        self.refresh()

    # -- linked-game summary ----------------------------------------------
    def _refresh_linked(
        self,
        state,
        active: str | None,
        names: Sequence[str],
        target: int | None,
    ) -> None:
        assert self.service is not None
        linked_records: list[GameRecord] = []
        if active is not None and target is not None:
            links = self.service.links()
            for game_id, slot in links.items():
                if slot != target:
                    continue
                game = self.service.game(game_id)
                if game is not None:
                    linked_records.append(game)
            linked_records.sort(key=lambda item: (item.title.casefold(), item.id))
        self._refresh_linked_group(active, target, linked_records)
        self._refresh_linked_text(active, target, names, linked_records)

    def _refresh_linked_text(
        self,
        active: str | None,
        target: int | None,
        names: Sequence[str],
        records: Sequence[GameRecord],
    ) -> None:
        assert self.service is not None
        if active is not None and target is not None:
            self.linked_title.set_text("Linked games")
            titles = [record.title for record in records]
            if not titles:
                subtitle = "No games linked to this profile."
                button = "Link games"
            else:
                subtitle = " · ".join(titles[:2])
                if len(titles) > 2:
                    subtitle += f"  +{len(titles) - 2}"
                button = f"{len(titles)} game" + ("" if len(titles) == 1 else "s")
            self.linked_subtitle.set_text(subtitle)
        else:
            self.linked_title.set_text("Game library")
            count = self.service.game_count()
            self.linked_subtitle.set_text(
                f"{count} game" + ("" if count == 1 else "s") + " in the local library."
                if count
                else "No games yet. Scan installed games or add one manually."
            )
            button = "Manage library"
        self.linked_button_label.set_text(button)
        self.window._set_a11y_label(self.linked_button, f"{button}: linked games")
        self.linked_button.set_sensitive(True)
        if active is not None and target is not None:
            self.details_button.set_sensitive(True)
        else:
            self.details_button.set_sensitive(False)

    def _refresh_linked_group(
        self, active: str | None, target: int | None, records: Sequence[GameRecord]
    ) -> None:
        signature = (
            active,
            target,
            tuple(
                (
                    record.id,
                    record.title,
                    tuple(sorted(record.icon.items())) if record.icon else (),
                )
                for record in records
            ),
        )
        if signature == self._link_signature:
            return
        self._link_signature = signature
        for child in list(self.linked_summary_box):
            self.linked_summary_box.remove(child)
        self.linked_summary_box.set_visible(bool(records))
        loader = self._icon_loader_if_needed() if any(
            record.icon and record.icon.get("kind") == "file" for record in records
        ) else None
        for record in records[:3]:
            self.linked_summary_box.append(
                GameAvatar(
                    record.title,
                    record.id,
                    record.icon,
                    size=24,
                    loader=loader,
                ).widget
            )

    def _refresh_controls(self, active: str | None, target: int | None) -> None:
        assert self.service is not None
        view = self._session_view()
        self.target_dropdown.set_sensitive(
            bool(
                active is not None
                and self.service.store.writable
                and not self._target_locked(view)
            )
        )
        self.details_button.set_sensitive(bool(active is not None and target is not None))
        self.linked_button.set_sensitive(not (view and view.source == "linked" and view.auto_locked))

    def _refresh_notice(self, active: str | None) -> None:
        assert self.service is not None
        text = ""
        state = self.window._state
        if self.service.store.error and not self.service.store.writable:
            text = self.service.store.error
        elif not self.window._connected:
            text = "No mouse connected. The local game library can still be managed."
        elif active is None:
            candidates = self.service.view.candidates
            if candidates:
                text = "This mouse needs confirmation in Device before saved local names and links are used."
            else:
                text = "This mouse has no saved local profile yet. Open Device to start one."
        elif state is not None and (state.read_only or state.telemetry_only):
            text = "This mouse is read-only. Local linking and previews remain available; switching is unavailable."
        elif self.service.store.error:
            text = self.service.store.error
        self.notice_label.set_text(text)
        self.notice_label.set_visible(bool(text))

    # -- actions -----------------------------------------------------------
    def _open_games_dialog(self) -> None:
        if self.service is None:
            return
        if self._games_dialog is not None and self._games_dialog.dialog.get_mapped():
            self._games_dialog.dialog.present(self.window)
            return
        self._games_dialog = GamesDialog(self)
        self._games_dialog.dialog.present(self.window)

    def _open_preview(self) -> None:
        if self.service is None:
            return
        target = self._effective_target()
        if target is None:
            return
        self._preview_dialog = ProfilePreviewDialog(self, target)
        self._preview_dialog.dialog.present(self.window)

    def close(self) -> None:
        self._closed = True
        self._hints.stop()
        if self._games_dialog is not None:
            self._games_dialog.close()
            self._games_dialog = None
        if self._preview_dialog is not None:
            self._preview_dialog.close()
            self._preview_dialog = None
        if self._recovery_dialog is not None:
            try:
                self._recovery_dialog.close()
            except Exception:
                pass
            self._recovery_dialog = None
        if self._detection_consent_dialog is not None:
            try:
                self._detection_consent_dialog.close()
            except Exception:
                pass
            self._detection_consent_dialog = None
        if self._icon_loader is not None:
            self._icon_loader.close()
            self._icon_loader = None


class ProfilePreviewDialog:
    """Read-only preview of one profile's last observed settings."""

    def __init__(self, page: GameProfilesPage, slot: int) -> None:
        self.page = page
        self.window = page.window
        service = page.service
        assert service is not None
        self.service = service
        self.slot = slot
        self.dialog = Adw.Dialog(title=profile_name(self.service.names, slot))
        self.dialog.set_content_width(620)
        self._mapped_handler = self.dialog.connect(
            "notify::mapped", self._mapped_changed
        )
        self._build()

    def _release_mapped_handler(self) -> None:
        if self._mapped_handler:
            try:
                self.dialog.disconnect(self._mapped_handler)
            except (TypeError, ValueError):
                pass
            self._mapped_handler = 0

    def _mapped_changed(self, *_args) -> None:
        if not self.dialog.get_mapped() and self.page._preview_dialog is self:
            self.page._preview_dialog = None
            self._release_mapped_handler()

    def close(self) -> None:
        self._release_mapped_handler()
        self.dialog.close()
        if self.page._preview_dialog is self:
            self.page._preview_dialog = None

    def _build(self) -> None:
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(14)
        content.set_margin_bottom(20)
        content.set_margin_start(18)
        content.set_margin_end(18)
        toolbar.set_content(content)
        self.dialog.set_child(toolbar)

        state = self.window._state
        connected = bool(self.window._connected and state is not None)
        live = bool(
            connected
            and state.profile == self.slot
            and not state.telemetry_only
        )
        snapshot = None if live else self.service.snapshot(self.slot)
        stale = None
        if live:
            values = values_from_state(state)
            state_text = f"Profile {self.slot} on this mouse · Live from the mouse"
        elif snapshot is not None:
            values = snapshot.get("values", {})
            state_text = (
                f"Profile {self.slot} on this mouse · Last seen "
                f"{format_age(snapshot['captured_at'])}"
            )
            if state is not None:
                stale = snapshot_is_stale(snapshot, state)
        else:
            values = {}
            state_text = f"Profile {self.slot} on this mouse · No snapshot yet"
        content.append(self.window._label(state_text, "row-sub", wrap=True))

        scope_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scope_row.append(self.window._label("SCOPE UNVERIFIED", "status-pill offline"))
        scope_row.append(self.window._label(
            "Field-level storage has not been tested in two banks.",
            "row-sub", wrap=True,
        ))
        content.append(scope_row)

        if stale:
            content.append(self.window._label(stale, "row-sub", wrap=True))

        rows = preview_rows(values)
        if rows:
            listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            listbox.add_css_class("boxed-list")
            for title, value in rows:
                item = Gtk.ListBoxRow()
                item.set_activatable(False)
                line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
                line.set_margin_top(7)
                line.set_margin_bottom(7)
                line.set_margin_start(10)
                line.set_margin_end(10)
                title_label = self.window._label(title, "row-title")
                title_label.set_size_request(165, -1)
                line.append(title_label)
                suffix = self.window._label(
                    value, "row-sub", xalign=1.0, wrap=True
                )
                suffix.set_hexpand(True)
                suffix.set_halign(Gtk.Align.END)
                suffix.set_justify(Gtk.Justification.RIGHT)
                line.append(suffix)
                item.set_child(line)
                listbox.append(item)
            content.append(listbox)
        else:
            content.append(self.window._label(
                "No supported settings have been observed for this profile yet. "
                "Use the profile once to capture a preview.",
                "row-sub", wrap=True,
            ))

        content.append(self.window._label(PROFILE_SCOPE_NOTE, "row-sub", wrap=True))
        content.append(self.window._label(
            "Editing stays in the usual mouse pages. Previews never replay values "
            "onto the mouse.",
            "row-sub", wrap=True,
        ))


class GamesDialog(_SignalHost):
    """Searchable local game library and link editor for one profile."""

    def __init__(self, page: GameProfilesPage) -> None:
        self.page = page
        self.window = page.window
        service = page.service
        assert service is not None
        self.service = service
        self.store = self.service.store
        self.enrollment_id = self.service.active_id
        self.names = self.service.names
        self.link_mode = bool(self.enrollment_id is not None and self.store.writable)
        self.target_slot = page._effective_target() if self.link_mode else None
        self.links = self.service.links() if self.link_mode else {}
        self._checked: dict[str, bool] = {}
        self._rows: list[dict[str, object]] = []
        self._all_games: tuple[GameRecord, ...] = ()
        self._duplicate_sources: dict[str, tuple[str, ...]] = {}
        self._scanning = False
        self._closed = False
        self._editor: GameEditorDialog | None = None
        self._scan_available = not config.in_flatpak()
        self._icon_loader = page._icon_loader_if_needed()
        self._track_connections()
        title = (
            f"Games for {profile_name(self.names, self.target_slot)}"
            if self.link_mode and self.target_slot is not None
            else "Game library"
        )
        self.dialog = Adw.Dialog(title=title)
        self.dialog.set_content_width(600)
        self.dialog.set_content_height(660)
        self._mapped_handler = self.dialog.connect(
            "notify::mapped", self._mapped_changed
        )
        self._build()
        self._reload_games()
        if not self._scan_available:
            self._set_status(
                "Installed-game scanning is unavailable inside Flatpak. Add games manually."
            )

    # -- construction ------------------------------------------------------
    def _release_mapped_handler(self) -> None:
        if self._mapped_handler:
            try:
                self.dialog.disconnect(self._mapped_handler)
            except (TypeError, ValueError):
                pass
            self._mapped_handler = 0

    def _mapped_changed(self, *_args) -> None:
        if not self.dialog.get_mapped():
            self._disconnect_connections()
            if self.page._games_dialog is self:
                self.page._games_dialog = None
            self._release_mapped_handler()

    def close(self) -> None:
        self._closed = True
        if self._editor is not None:
            self._editor.close()
            self._editor = None
        self._disconnect_connections()
        self._release_mapped_handler()
        self.dialog.close()
        if self.page._games_dialog is self:
            self.page._games_dialog = None

    def _build(self) -> None:
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(10)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)
        toolbar.set_content(content)
        self.dialog.set_child(toolbar)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.search = Gtk.SearchEntry(placeholder_text="Search games or launchers")
        self.search.set_hexpand(True)
        self.window._set_a11y_label(self.search, "Search games or launchers")
        self._connect(self.search, "search-changed", lambda *_: self._apply_filter())
        top.append(self.search)
        self.scan_button = Gtk.Button(label="Scan games")
        self.scan_button.add_css_class("pill")
        self._connect(self.scan_button, "clicked", lambda *_: self._scan_games())
        top.append(self.scan_button)
        content.append(top)

        self.status_label = self.window._label("", "row-sub", wrap=True)
        self.status_label.set_visible(False)
        content.append(self.status_label)
        self.empty_label = self.window._label("", "row-sub", wrap=True)
        self.empty_label.set_vexpand(True)
        self.empty_label.set_valign(Gtk.Align.CENTER)
        self.empty_label.set_halign(Gtk.Align.CENTER)
        content.append(self.empty_label)

        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_vexpand(True)
        self.scroller.set_min_content_height(360)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        self.window._set_a11y_label(self.listbox, "Game library")
        self.scroller.set_child(self.listbox)
        content.append(self.scroller)

        self.move_label = self.window._label("", "row-sub", wrap=True)
        self.move_label.set_visible(False)
        content.append(self.move_label)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.add_button = Gtk.Button(label="Add game manually")
        self.add_button.add_css_class("pill")
        self._connect(self.add_button, "clicked", lambda *_: self._open_editor(None))
        footer.append(self.add_button)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        footer.append(spacer)
        self.done_button = Gtk.Button(label="Save" if self.link_mode else "Done")
        self.done_button.add_css_class("suggested-action")
        self._connect(self.done_button, "clicked", lambda *_: self._save())
        footer.append(self.done_button)
        content.append(footer)
        self._update_buttons()

    # -- status and buttons ------------------------------------------------
    def _set_status(self, text: str) -> None:
        self.status_label.set_text(text)
        self.status_label.set_visible(bool(text))

    def _update_buttons(self) -> None:
        writable = self.store.writable
        if self._scan_available:
            label = "Scanning…" if self._scanning else (
                "Rescan" if self.store.library_timestamp() is not None else "Scan games"
            )
        else:
            label = "Scan unavailable"
        self.scan_button.set_label(label)
        self.scan_button.set_sensitive(
            writable and self._scan_available and not self._scanning
        )
        self.scan_button.set_tooltip_text(
            "Scan installed games using local launcher metadata"
            if self._scan_available
            else "Installed-game scanning is unavailable inside Flatpak"
        )
        self.add_button.set_sensitive(writable)
        self.done_button.set_sensitive(True)
        self.done_button.set_label("Save" if self.link_mode else "Done")
        if not writable and self.store.error:
            self._set_status(self.store.error)

    # -- rows --------------------------------------------------------------
    def _reload_games(self) -> None:
        games = self.service.games()
        self._all_games = games
        titles: dict[str, set[str]] = {}
        for game in games:
            titles.setdefault(game.title.casefold(), set()).add(game.source)
        self._duplicate_sources = {
            game.id: tuple(
                sorted(
                    source
                    for source in titles[game.title.casefold()]
                    if source != game.source
                )
            )
            for game in games
        }
        if self.link_mode:
            self.links = self.service.links()
            current_ids = {game.id for game in games}
            self._checked = {
                game_id: value
                for game_id, value in self._checked.items()
                if game_id in current_ids
            }
            for game in games:
                if game.id not in self._checked:
                    self._checked[game.id] = self.links.get(game.id) == self.target_slot
        else:
            self._checked = {}
            self.links = {}
        for child in list(self.listbox):
            self.listbox.remove(child)
        self._rows = []
        order = sorted(
            games,
            key=lambda game: (
                not (self.link_mode and self._checked.get(game.id)),
                game.title.casefold(),
                game.id,
            ),
        )
        for game in order:
            self._append_row(game)
        self._apply_filter()
        self._update_move_warning()
        self._update_buttons()

    def _append_row(self, game: GameRecord) -> None:
        row = Gtk.ListBoxRow()
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        line.set_margin_top(7)
        line.set_margin_bottom(7)
        line.set_margin_start(8)
        line.set_margin_end(8)
        line.set_valign(Gtk.Align.CENTER)
        check: Gtk.CheckButton | None = None
        if self.link_mode:
            assert self.target_slot is not None
            check = Gtk.CheckButton()
            check.set_active(bool(self._checked.get(game.id)))
            check.set_valign(Gtk.Align.CENTER)
            self.window._set_a11y_label(
                check,
                f"Link {game.title} ({game.source}) to "
                f"{profile_name(self.names, self.target_slot)}",
            )
            if self.store.writable:
                self._connect(
                    check,
                    "toggled",
                    lambda button, game_id=game.id: self._checked_changed(game_id, button),
                )
            else:
                check.set_sensitive(False)
            line.append(check)
        line.append(
            GameAvatar(
                game.title,
                game.id,
                game.icon,
                size=32,
                loader=self._icon_loader,
            ).widget
        )
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        text.set_hexpand(True)
        title = self.window._label(game.title, "row-title")
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_tooltip_text(game.title)
        subtitle_text = game.source
        if (
            (detectable_title(game.provider, game.provider_id) or game_file(game.context_path))
            and self._scan_available
            and getattr(self.window, "game_detection", None) is not None
        ):
            subtitle_text += " · detection available"
        else:
            subtitle_text += " · choose a game file" if self._scan_available else " · manual only"
        duplicates = self._duplicate_sources.get(game.id, ())
        if duplicates:
            subtitle_text += " · also in " + ", ".join(duplicates)
        if self.link_mode:
            other = self.links.get(game.id)
            if other is not None and other != self.target_slot:
                subtitle_text += f" · linked to {profile_name(self.names, other)}"
        subtitle = self.window._label(subtitle_text, "row-sub")
        subtitle.set_ellipsize(Pango.EllipsizeMode.END)
        text.append(title)
        text.append(subtitle)
        line.append(text)
        if self.store.writable:
            edit = Gtk.Button.new_from_icon_name("document-edit-symbolic")
            edit.set_tooltip_text(f"Edit {game.title}")
            self.window._set_a11y_label(edit, f"Edit {game.title}")
            self._connect(
                edit,
                "clicked",
                lambda _button, game_id=game.id: self._open_editor(game_id),
            )
            line.append(edit)
        row.set_child(line)
        self.listbox.append(row)
        self._rows.append({
            "row": row,
            "check": check,
            "game_id": game.id,
            "search": f"{game.title}\n{subtitle_text}\n{game.provider}".casefold(),
        })

    def _apply_filter(self) -> None:
        if not hasattr(self, "search"):
            return
        query = self.search.get_text().strip().casefold()
        visible = 0
        for record in self._rows:
            show = not query or query in str(record["search"])
            row = record["row"]
            if not isinstance(row, Gtk.Widget):
                continue
            row.set_visible(show)
            if show:
                visible += 1
        self.scroller.set_visible(bool(visible))
        if visible:
            self.empty_label.set_visible(False)
            return
        if query:
            text = "No games match this search."
        elif self._all_games:
            text = "No games are visible."
        else:
            text = "No games yet. Scan installed games or add one manually."
        self.empty_label.set_text(text)
        self.empty_label.set_visible(True)

    def _checked_changed(self, game_id: str, button: Gtk.CheckButton) -> None:
        self._checked[game_id] = button.get_active()
        self._update_move_warning()

    def _update_move_warning(self) -> None:
        if not self.link_mode:
            self.move_label.set_visible(False)
            return
        moved: list[str] = []
        unlinked: list[str] = []
        titles = {game.id: game.title for game in self._all_games}
        for game_id, checked in self._checked.items():
            original = self.links.get(game_id)
            if checked and original is not None and original != self.target_slot:
                moved.append(
                    f"{titles.get(game_id, game_id)} (from "
                    f"{profile_name(self.names, original)})"
                )
            elif not checked and original == self.target_slot:
                unlinked.append(titles.get(game_id, game_id))
        pieces: list[str] = []
        if moved:
            pieces.append("Move " + ", ".join(moved) + "?")
        if unlinked:
            pieces.append("Unlink " + ", ".join(unlinked) + ".")
        self.move_label.set_text(" ".join(pieces))
        self.move_label.set_visible(bool(pieces))

    # -- actions -----------------------------------------------------------
    def _open_editor(self, game_id: str | None) -> None:
        game = self.service.game(game_id) if game_id is not None else None
        if game_id is not None and game is None:
            self._set_status("That game is no longer in the local library.")
            return
        editor = GameEditorDialog(self, game)
        self._editor = editor
        editor.dialog.present(self.dialog)

    def _editor_added(self, game_id: str) -> None:
        if self.link_mode:
            self._checked[game_id] = True
        self.search.set_text("")
        self._reload_games()
        self.scroller.get_vadjustment().set_value(0)

    def _editor_changed(self, game_id: str, removed: bool = False) -> None:
        if removed:
            self._checked.pop(game_id, None)
        self._reload_games()

    def _scan_games(self) -> None:
        if self._scanning or not self.store.writable:
            return
        if not self._scan_available:
            self._set_status(
                "Installed-game scanning is unavailable inside Flatpak. Add games manually."
            )
            return
        self._scanning = True
        self._set_status("Scanning installed games…")
        self._update_buttons()
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self) -> None:
        result = None
        try:
            result = game_library.scan_installed_games()
        except Exception:
            logger.exception("game library scan failed")
        GLib.idle_add(self._scan_finished, result)

    def _scan_finished(self, result) -> bool:
        if self._closed:
            return False
        self._scanning = False
        mapped = bool(self.dialog.get_mapped())
        if result is None:
            if mapped:
                self._update_buttons()
                self._set_status("The game library scan could not be completed.")
            else:
                self.window.toast("The game library scan could not be completed.")
            return False
        if not result.available:
            message = " ".join(result.warnings) or "Installed-game scanning is unavailable."
            if mapped:
                self._update_buttons()
                self._set_status(message)
            else:
                self.window.toast(message)
            return False
        saved = self.service.merge_scan(result.games, scanned_at=result.scanned_at)
        if not saved:
            message = self.store.error or "Could not save the scanned game library."
            if mapped:
                self._update_buttons()
                self._set_status(message)
            else:
                self.window.toast(message)
            return False
        self._icon_loader.invalidate()
        if mapped:
            self._reload_games()
            message = f"Found {len(result.games)} installed games."
            if result.warnings:
                message += " " + " ".join(result.warnings)
            self._set_status(message)
        else:
            self.window.toast(f"Game library scan finished: {len(result.games)} games.")
        return False

    def _save(self) -> None:
        if not self.link_mode:
            self.close()
            return
        if (
            not self.store.writable
            or self.service.active_id != self.enrollment_id
            or self.target_slot is None
        ):
            self._set_status(
                "The mouse connection changed while this dialog was open. Close it and try again."
            )
            return
        selected = [
            game_id for game_id, checked in self._checked.items() if checked
        ]
        if not self.service.set_game_links(self.target_slot, selected):
            self._set_status(self.store.error or "Could not save the linked games.")
            return
        self.close()
        if selected:
            self.page.offer_detection()


class GameEditorDialog(_SignalHost):
    """Add a manual game or edit one local game record."""

    def __init__(self, games_dialog: GamesDialog, game: GameRecord | None) -> None:
        self.games_dialog = games_dialog
        self.page = games_dialog.page
        self.window = self.page.window
        service = self.page.service
        assert service is not None
        self.service = service
        self.store = self.service.store
        self.game = game
        self.editing = game is not None
        if not self.store.writable:
            raise RuntimeError("the local game library is read-only")
        self._icon: dict[str, str] | None = (
            dict(game.icon) if game is not None and game.icon is not None else None
        )
        self._icon_changed = False
        self._icon_import_source: str | None = None
        self._icon_cleared = False
        self._context_path = game.context_path if game is not None else ""
        self._preview_holder: Gtk.Box | None = None
        self._track_connections()
        self.dialog = Adw.Dialog(
            title=(
                f"Edit {game.title}" if game is not None else "Add game manually"
            )
        )
        self.dialog.set_content_width(560)
        self._mapped_handler = self.dialog.connect(
            "notify::mapped", self._mapped_changed
        )
        self._build()

    # -- construction ------------------------------------------------------
    def _release_mapped_handler(self) -> None:
        if self._mapped_handler:
            try:
                self.dialog.disconnect(self._mapped_handler)
            except (TypeError, ValueError):
                pass
            self._mapped_handler = 0

    def _mapped_changed(self, *_args) -> None:
        if not self.dialog.get_mapped():
            self._disconnect_connections()
            if self.games_dialog._editor is self:
                self.games_dialog._editor = None
            self._release_mapped_handler()

    def close(self) -> None:
        self._disconnect_connections()
        self._release_mapped_handler()
        self.dialog.close()
        if self.games_dialog._editor is self:
            self.games_dialog._editor = None

    def _field(self, label: str, widget: Gtk.Widget) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        box.append(self.window._label(label, "row-title"))
        box.append(widget)
        return box

    def _build(self) -> None:
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.set_margin_top(14)
        content.set_margin_bottom(20)
        content.set_margin_start(20)
        content.set_margin_end(20)
        toolbar.set_content(content)
        self.dialog.set_child(toolbar)

        if self.game is not None:
            content.append(self.window._label(
                f"Source: {self.game.source}", "row-sub", wrap=True
            ))

        self.name_entry = Gtk.Entry()
        self.name_entry.set_placeholder_text("Game name")
        self.name_entry.set_max_length(200)
        self.name_entry.set_text(self.game.title if self.game is not None else "")
        self._connect(self.name_entry, "changed", self._title_changed)
        self._set_entry_a11y(self.name_entry, "Game name")
        content.append(self._field("Name", self.name_entry))

        show_context = self.game is None or self.game.provider != "steam"
        self._context_label: Gtk.Label | None = None
        if show_context:
            context_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self._context_label = self.window._label(
                self._context_display(), "row-sub", wrap=True
            )
            self._context_label.set_hexpand(True)
            choose_context = Gtk.Button(label="Choose file…")
            self._connect(choose_context, "clicked", lambda *_: self._choose_context())
            context_box.append(self._context_label)
            context_box.append(choose_context)
            clear = Gtk.Button.new_from_icon_name("edit-clear-symbolic")
            clear.set_tooltip_text("Clear game file")
            self._connect(clear, "clicked", lambda *_: self._clear_file())
            context_box.append(clear)
            content.append(self._field(
                "Game executable or ROM (optional)", context_box
            ))

        icon_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._preview_holder = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self._preview_holder.set_size_request(52, 52)
        icon_row.append(self._preview_holder)
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        choose_icon = Gtk.Button(label="Choose image…")
        self._connect(choose_icon, "clicked", lambda *_: self._choose_icon())
        self.remove_icon_button = Gtk.Button(label="Remove image")
        self._connect(self.remove_icon_button, "clicked", lambda *_: self._remove_icon())
        self.remove_icon_button.set_sensitive(self._icon is not None)
        actions.append(choose_icon)
        actions.append(self.remove_icon_button)
        icon_row.append(actions)
        content.append(self._field("Icon (optional)", icon_row))
        self._refresh_preview()

        self.error_label = self.window._label("", "row-sub", wrap=True)
        self.error_label.set_visible(False)
        content.append(self.error_label)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if self.game is not None:
            remove = Gtk.Button(label="Remove from library")
            remove.add_css_class("destructive-action")
            self._connect(remove, "clicked", lambda *_: self._confirm_remove())
            footer.append(remove)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        footer.append(spacer)
        cancel = Gtk.Button(label="Cancel")
        self._connect(cancel, "clicked", lambda *_: self.close())
        footer.append(cancel)
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        self._connect(save, "clicked", lambda *_: self._save())
        footer.append(save)
        content.append(footer)

    @staticmethod
    def _set_entry_a11y(entry: Gtk.Entry, label: str) -> None:
        entry.update_property([Gtk.AccessibleProperty.LABEL], [label])

    def _clear_file(self) -> None:
        self._context_path = ""
        if self._context_label is not None:
            self._context_label.set_text(self._context_display())

    def _context_display(self) -> str:
        if not self._context_path:
            return "No file selected."
        return Path(self._context_path).name or self._context_path

    def _title_changed(self, *_args) -> None:
        if self._icon is None:
            self._refresh_preview()

    def _refresh_preview(self) -> None:
        holder = self._preview_holder
        if holder is None:
            return
        for child in list(holder):
            holder.remove(child)
        title = self.name_entry.get_text().strip() or "Game"
        game_id = self.game.id if self.game is not None else "new-game"
        loader = None
        if self._icon and self._icon.get("kind") == "file":
            loader = self.page._icon_loader_if_needed()
        holder.append(GameAvatar(
            title, game_id, self._icon, size=48, loader=loader
        ).widget)

    def _error(self, message: str) -> None:
        self.error_label.set_text(message)
        self.error_label.set_visible(bool(message))

    # -- file selection ----------------------------------------------------
    def _choose_context(self) -> None:
        chooser = Gtk.FileDialog()
        chooser.set_title("Choose a shortcut, executable or ROM")
        chooser.open(self.window, None, self._context_chosen)

    def _context_chosen(self, chooser: Gtk.FileDialog, result) -> None:
        try:
            selected = chooser.open_finish(result)
        except GLib.Error:
            return
        path = selected.get_path() if selected is not None else None
        if not path:
            self._error("Choose a local file on this computer.")
            return
        self._context_path = path
        self._error("")
        if self._context_label is not None:
            self._context_label.set_text(self._context_display())

    def _choose_icon(self) -> None:
        chooser = Gtk.FileDialog()
        chooser.set_title("Choose a game image")
        chooser.open(self.window, None, self._icon_chosen)

    def _icon_chosen(self, chooser: Gtk.FileDialog, result) -> None:
        try:
            selected = chooser.open_finish(result)
        except GLib.Error:
            return
        path = selected.get_path() if selected is not None else None
        if not path:
            self._error("Choose a local image on this computer.")
            return
        if game_icons.load_icon_pixbuf(path, size=32) is None:
            self._error("That image could not be read as a bounded PNG, JPEG or WebP.")
            return
        self.page._icon_loader_if_needed().invalidate(path)
        self._icon = {"kind": "file", "value": path}
        self._icon_changed = True
        self._icon_import_source = path
        self._icon_cleared = False
        self.remove_icon_button.set_sensitive(True)
        self._error("")
        self._refresh_preview()

    def _remove_icon(self) -> None:
        self._icon = None
        self._icon_changed = True
        self._icon_import_source = None
        self._icon_cleared = True
        self.remove_icon_button.set_sensitive(False)
        self._refresh_preview()

    # -- save and remove ---------------------------------------------------
    def _save(self) -> None:
        title = self.name_entry.get_text().strip()
        if not title:
            self._error("Enter a name for the game.")
            return
        if not self.store.writable:
            self._error(self.store.error or "The local game library is read-only.")
            return
        if self.game is not None:
            game = self.game
            title_changed = title != game.title
            context_changed = bool(
                self._context_path != game.context_path
            )
            icon_changed = self._icon_changed
            if not (title_changed or context_changed or icon_changed):
                self.close()
                return
            icon_value = None
            if icon_changed:
                icon_value = self._prepared_icon()
                if icon_changed and self._icon is not None and icon_value is None:
                    self._error("That image could not be saved as a local game icon.")
                    return
            kwargs: dict[str, object] = {}
            if title_changed:
                kwargs["title"] = title
            if context_changed:
                kwargs["context_path"] = self._context_path
            if icon_changed:
                kwargs["icon"] = icon_value
            if not self.service.edit_game(game.id, **kwargs):
                self._error(self.store.error or "Could not save the game.")
                return
            self.close()
            self.games_dialog._editor_changed(game.id)
            return
        icon_value = self._prepared_icon()
        if self._icon is not None and icon_value is None:
            self._error("That image could not be saved as a local game icon.")
            return
        game_id = self.service.add_manual_game(
            title,
            context_path=self._context_path,
            icon=icon_value,
        )
        if game_id is None:
            self._error(self.store.error or "Could not add the game.")
            return
        self.close()
        self.games_dialog._editor_added(game_id)

    def _prepared_icon(self) -> dict[str, str] | None:
        if self._icon is None:
            return None
        if self._icon.get("kind") != "file":
            return dict(self._icon)
        source = self._icon.get("value")
        if not source:
            return None
        imported = game_icons.import_game_icon(source)
        if imported is None:
            return None
        return {"kind": "file", "value": imported}

    def _confirm_remove(self) -> None:
        if self.game is None:
            return
        dialog = Adw.AlertDialog(
            heading=f"Remove {self.game.title}?",
            body=(
                "This removes the local game entry and its profile links. "
                "It does not uninstall the game or change launcher files."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.choose(self.dialog, None, self._remove_confirmed)

    def _remove_confirmed(self, dialog: Adw.AlertDialog, result) -> None:
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            return
        if response != "remove" or self.game is None:
            return
        if not self.service.remove_game(self.game.id):
            self._error(self.store.error or "Could not remove the game.")
            return
        game_id = self.game.id
        self.close()
        self.games_dialog._editor_changed(game_id, removed=True)
