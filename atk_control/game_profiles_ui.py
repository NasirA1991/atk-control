"""GTK page and dialogs for local Game Profiles."""

from __future__ import annotations

import logging
import threading
from collections import Counter
from itertools import islice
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
from .game_files import (  # noqa: E402
    game_file,
    game_path_exists,
    suggestion_only,
    unsupported_launch_form,
)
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
    profile_setup_prompt,
)

logger = logging.getLogger(__name__)

# Plain-copy strings for the Game Profiles page.  Kept module-level so the
# wording can be reviewed and tested independently of the widgets.
LOCAL_ONLY_NOTE = (
    "Names and game links are stored on this computer only. "
    "Choosing a setup does not change the mouse."
)
OFFLINE_LINKS_LABEL = "Game links for"
MANUAL_MODE_SUBTITLE = (
    "You start and end sessions yourself. No game activity is watched."
)
SUGGEST_MODE_SUBTITLE = (
    "A linked game suggests a profile; you confirm each switch."
)
EMPTY_LIBRARY_HINT = "No games yet. Scan your installed games or add one manually."
NO_GAMES_NOTICE = "No games yet. Scan or add one below to link it to a profile."
GAMEMODE_SWITCH_SUBTITLE = (
    "Any app using GameMode can switch to the profile selected above."
)
HERO_ACTIVE_CAPTION = "Your mouse is on"
HERO_TARGET_CAPTION = "Gaming slot"
SLOT_TILE_ONBOARD_SUBTITLE = "Onboard"


def weak_identity_suffix(mode: int, auto_warning: str) -> str:
    """Extra detection-subtitle sentence for a connection without a unique mouse ID.

    When the stored "Switch" mode already shows the full warning (mode 2 with
    ``auto_warning``), repeating it here would print the same reason twice in one
    subtitle and once more as the session banner.
    """
    if mode == 2 and auto_warning:
        return ""
    return (
        "Automatic switching needs a unique mouse ID, "
        "which this connection did not provide."
    )


TARGET_TOOLTIP = (
    "Profile used by sessions, suggestions and GameMode. "
    "Each game below can use a different profile."
)


def setup_labels(choices: Sequence[tuple[str, str]]) -> list[str]:
    """Only add a local ordinal when even the creation time and link count match."""
    labels = [label.split(" · model/receiver match")[0] for _, label in choices]
    counts = Counter(labels)
    return [
        f"Setup {i} · {label}" if counts[label] > 1 else label
        for i, label in enumerate(labels, 1)
    ]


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

    Slot changes use the window’s guarded profile picker. Temporary switches
    and restoration belong to the session manager.
    """

    def __init__(self, window) -> None:
        self.window = window
        self.service = getattr(window, "_profile_service", None)
        self._icon_loader: GameIconLoader | None = None
        self.library: GameList | None = None
        self._preview_dialog: ProfilePreviewDialog | None = None
        self._target_updating = False
        self._auto_updating = False
        self._names_signature: tuple[str | None, tuple[str, ...]] | None = None
        self._recovery_dialog: Adw.AlertDialog | None = None
        self._detection_consent_dialog: Adw.AlertDialog | None = None
        self._detected_action_kind: str | None = None
        self._detected_target: int | None = None
        self._detection_platform_blocked = config.in_flatpak()
        self._hints = GameHints(self.refresh)
        self._icon_signature: tuple | None = None
        self._offline_id: str | None = None
        self._offline_choices: tuple[tuple[str, str], ...] = ()
        self._offline_updating = False
        self._default_dialog: Adw.AlertDialog | None = None
        self.setup_dialog: Adw.Dialog | None = None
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
        self._build_mouse_choice()
        self._build_hero()
        self._build_controls()
        self._build_detection_card()
        self._build_recovery_card()
        self._build_session_card()
        self._build_profiles()
        self.library = GameList(self)
        self.scroller.connect("map", lambda *_: self.refresh())
        self.scroller.connect("unmap", lambda *_: self._hints.stop())

    def _build_mouse_choice(self) -> None:
        self.root.set_spacing(12)
        self.root.set_margin_top(14)
        heading = self.root.get_first_child()
        heading.set_orientation(Gtk.Orientation.HORIZONTAL)
        heading.get_first_child().set_hexpand(True)
        self.setup_name = self.window._label("", "row-sub")
        self.setup_name.set_ellipsize(Pango.EllipsizeMode.END)
        self.setup_name.set_max_width_chars(24)
        heading.append(self.setup_name)
        self.change_setup = Gtk.Button(label="Change…")
        self.change_setup.add_css_class("flat")
        self.change_setup.connect("clicked", self._change_setup)
        heading.append(self.change_setup)
        self._choices: tuple[tuple[str, str], ...] = ()
        self.mouse_actions = Gtk.Box(spacing=10)
        self.mouse_actions.add_css_class("card")
        self.mouse_actions.add_css_class("game-summary")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        text.append(self.window._label("Which game setup goes with this mouse?", "row-title", wrap=True))
        text.append(self.window._label("Choose to see your saved names and game links. Nothing is deleted.",
                                       "row-sub", wrap=True))
        self.mouse_actions.append(text)
        self.choose_setup = Gtk.Button(label="Choose setup…", valign=Gtk.Align.CENTER)
        self.choose_setup.connect("clicked", self._change_setup)
        self.mouse_actions.append(self.choose_setup)
        self.new_mouse = Gtk.Button(label="Set up profiles", halign=Gtk.Align.START)
        self.new_mouse.connect("clicked", self._save_mouse)
        self.root.append(self.mouse_actions)
        self.root.append(self.new_mouse)
        self.offline_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.offline_actions.set_valign(Gtk.Align.CENTER)
        self.offline_label = self.window._label(OFFLINE_LINKS_LABEL, "row-title")
        self.offline_mouse_choice = Gtk.DropDown.new_from_strings([])
        self.offline_mouse_choice.set_hexpand(True)
        self.offline_mouse_choice.connect(
            "notify::selected", self._offline_mouse_changed
        )
        self.window._set_a11y_label(
            self.offline_mouse_choice, "Saved mouse for local link management"
        )
        self.offline_mouse_choice.set_tooltip_text(
            "Local profile names and links belong to this saved mouse."
        )
        self.offline_actions.append(self.offline_label)
        self.offline_actions.append(self.offline_mouse_choice)
        self.offline_actions.set_visible(False)
        self.root.append(self.offline_actions)

    def _offline_mouse_changed(self, *_args) -> None:
        if self._offline_updating or self.service is None:
            return
        selected = self.offline_mouse_choice.get_selected()
        if 0 <= selected < len(self._offline_choices):
            self._offline_id = self._offline_choices[selected][0]
            self.refresh()

    def _change_setup(self, *_args) -> None:
        if not self.service or self.setup_dialog or not self._choices:
            return
        dialog = Adw.Dialog(title="Choose game setup", content_width=560, content_height=440)
        self.setup_dialog = dialog
        self._setup_generation = self.service.connection_generation
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        dialog.set_child(toolbar)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                       margin_start=16, margin_end=16, margin_bottom=16)
        toolbar.set_content(body)
        body.append(self.window._label(LOCAL_ONLY_NOTE, "row-sub", wrap=True))
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        body.append(scroll)
        self.setup_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        scroll.set_child(self.setup_rows)
        actions = Gtk.Box(spacing=8)
        create = Gtk.Button(label="New empty setup", hexpand=True, halign=Gtk.Align.START)
        create.set_visible(self.service.view.can_create)
        create.connect("clicked", self._save_mouse)
        actions.append(create)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda button: button.get_ancestor(Adw.Dialog).close())
        actions.append(cancel)
        self.use_mouse = Gtk.Button(label="Use for this connection", sensitive=False)
        self.use_mouse.add_css_class("suggested-action")
        self.use_mouse.connect("clicked", self._confirm_mouse)
        actions.append(self.use_mouse)
        body.append(actions)
        self.setup_checks: dict[str, Gtk.CheckButton] = {}
        self._populate_setups()
        dialog.connect("closed", self._setup_closed)
        dialog.present(self.window)

    def _setup_closed(self, dialog) -> None:
        if self.setup_dialog is dialog:
            self.setup_dialog = None
            self.setup_checks.clear()
            self.setup_rows = None
            self.use_mouse = None

    def _populate_setups(self) -> None:
        assert self.service
        selected = next((key for key, b in self.setup_checks.items() if b.get_active()), None)
        while child := self.setup_rows.get_first_child():
            self.setup_rows.remove(child)
        self.setup_checks.clear()
        self.use_mouse.set_sensitive(False)
        store = self.service.store
        for (key, _), title in zip(self._choices, setup_labels(self._choices)):
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            row.add_css_class("card")
            row.add_css_class("game-summary")
            check = Gtk.CheckButton()
            if self.setup_checks:
                check.set_group(next(iter(self.setup_checks.values())))
            self.setup_checks[key] = check
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            labels.append(self.window._label(title, "row-title", wrap=True))
            links = store.links(key)
            examples = [f"{game.title} → {slot}" for ident, slot in islice(links.items(), 2)
                        if (game := self.service.game(ident))]
            labels.append(self.window._label("   ·   ".join(examples) or "No linked games",
                                             "row-sub", wrap=True))
            if store.detection(key).get("automatic") or store.automation(key).get("enabled"):
                labels.append(self.window._label("Includes automatic switching when available.",
                                                 "row-sub", wrap=True))
            check.set_child(labels)
            check.connect("toggled", lambda button, use=self.use_mouse: use.set_sensitive(button.get_active()))
            check.set_active(key == selected)
            row.append(check)
            details = Gtk.Expander(label="Details")
            names = store.names(key) or ()
            lines = [profile_choice_label(names, n) for n in range(1, PROFILE_COUNT + 1)]
            lines.extend(f"{g.title} → {slot}" for ident, slot in islice(links.items(), 2, 8)
                         if (g := self.service.game(ident)))
            if len(links) > 8:
                lines.append(f"and {len(links) - 8} more")
            details.set_child(self.window._label("\n".join(lines), "row-sub", wrap=True))
            row.append(details)
            self.setup_rows.append(row)

    def _save_mouse(self, *_args) -> None:
        if not self.service or not self.service.view.can_create:
            return
        if not self._choices:
            self.window._start_new_profile_identity()
            self.refresh()
            return
        if self.setup_dialog:
            self.setup_dialog.close()
        revision = self.service.revision
        generation = self.service.connection_generation
        dialog = Adw.AlertDialog(
            heading="Create an empty setup?",
            body="Your other setups stay on this computer. The mouse will keep its current settings.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("create", "Create setup")
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")

        def create(_dialog, response):
            if (response == "create" and not self._closed and self.service
                    and self.service.connection_generation == generation
                    and self.service.revision == revision and self.service.view.can_create):
                self.window._start_new_profile_identity()
                self.refresh()

        dialog.connect("response", create)
        dialog.present(self.window)

    def _confirm_mouse(self, *_args) -> None:
        if (not self.setup_dialog or not self.service or self._closed
                or self.service.connection_generation != self._setup_generation
                or self._selector_locked(self._session_view())):
            return
        key = next((k for k, check in self.setup_checks.items() if check.get_active()), None)
        if key:
            self.setup_dialog.close()
            if not self.service.confirm(key):
                self.window.toast("Check which mouse is connected and try again.")
            self.refresh()

    def _refresh_mouse_choice(self, active: str | None) -> None:
        assert self.service is not None
        view = self.service.view
        choices = tuple((item.id, item.label) for item in view.candidates)
        changed = choices != self._choices
        self._choices = choices
        allowed = bool(self.window._connected and view.identity_available
                       and self.service.store.writable and not self._selector_locked(self._session_view()))
        if self.setup_dialog:
            if not allowed or not choices or self._setup_generation != self.service.connection_generation:
                self.setup_dialog.close()
            elif changed:
                self._populate_setups()
        self.change_setup.set_visible(bool(allowed and active and len(choices) > 1))
        self.mouse_actions.set_visible(bool(allowed and not active and choices))
        self.new_mouse.set_visible(bool(allowed and not active and not choices and view.can_create))
        label = dict(choices).get(active or "", "")
        self.setup_name.set_visible(bool(active and label and len(choices) > 1))
        self.setup_name.set_text("Setup · " + label.split(" · created")[0])
        self.setup_name.set_tooltip_text(label)
        offline: tuple[tuple[str, str], ...] = ()
        if not self.window._connected:
            offline = tuple(
                (summary.id, summary.label)
                for summary in self.service.store.summaries()
            )
        if offline:
            self.offline_actions.set_visible(True)
            ids = [candidate_id for candidate_id, _label in offline]
            if self._offline_id not in ids:
                self._offline_id = None
            if offline != self._offline_choices:
                self._offline_choices = offline
                self._offline_updating = True
                try:
                    self.offline_mouse_choice.set_model(Gtk.StringList.new(setup_labels(offline)))
                    self.offline_mouse_choice.set_selected(
                        ids.index(self._offline_id) if self._offline_id else Gtk.INVALID_LIST_POSITION
                    )
                finally:
                    self._offline_updating = False
        else:
            self.offline_actions.set_visible(False)
            self._offline_choices = ()

    def _build_profiles(self) -> None:
        self.profiles = Gtk.Expander(label="Onboard profiles")
        self.profiles.connect("notify::expanded", lambda *_: self._refresh_profiles())
        self.profiles.add_css_class("game-options")
        self.option_rows.append(self.profiles)
        self._profile_rows: list[tuple[Gtk.Label, Gtk.Label]] = []

    def _refresh_profiles(self) -> None:
        assert self.service is not None
        self.profiles.set_visible(self.service.active_id is not None)
        if not self.profiles.get_expanded() or not self.service.active_id:
            return
        if not self._profile_rows:
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            for slot in range(1, PROFILE_COUNT + 1):
                row = Gtk.Box(spacing=10)
                text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                text.set_hexpand(True)
                name = self.window._label("", "row-title")
                name.set_ellipsize(Pango.EllipsizeMode.END)
                summary = self.window._label("", "row-sub", wrap=True)
                edit = Gtk.Button(label="View or rename")
                edit.connect("clicked", lambda _, n=slot: self._open_preview(n))
                self.window._set_a11y_label(edit, f"View or rename profile {slot}")
                text.append(name)
                text.append(summary)
                row.append(text)
                row.append(edit)
                body.append(row)
                self._profile_rows.append((name, summary))
            self.profiles.set_child(body)
        state = self.window._state
        for slot, (name, summary) in enumerate(self._profile_rows, 1):
            name.set_text(profile_choice_label(self.service.names, slot))
            if self.window._connected and state and state.profile == slot and not state.telemetry_only:
                summary.set_text("Active · " + summary_line(values_from_state(state)))
            else:
                snapshot = self.service.snapshot(slot)
                summary.set_text("Last seen · " + summary_line(snapshot["values"]) if snapshot else "")

    def _build_hero(self) -> None:
        self.hero, self.hero_body = self.window._card()
        self.hero.add_css_class("game-summary")
        self.active_slot = self.window._label("", "card-title", wrap=True)
        self.hero_body.append(self.active_slot)
        self.origin = self.window._label("", "row-sub", wrap=True)
        self.hero_body.append(self.origin)
        slots = Gtk.Box(spacing=8, homogeneous=True)
        self.slots = []
        for n in range(1, PROFILE_COUNT + 1):
            button = Gtk.Button(hexpand=True)
            button.add_css_class("game-slot")
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
            name = self.window._label("", "row-title")
            name.set_ellipsize(Pango.EllipsizeMode.END)
            count = self.window._label("", "row-sub")
            labels.append(name)
            labels.append(count)
            button.set_child(labels)
            button.connect("clicked", lambda _, slot=n: self.window._pick_profile(slot))
            slots.append(button)
            self.slots.append((button, name, count))
        self.hero_body.append(slots)
        self.root.append(self.hero)

    def _build_controls(self) -> None:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        target_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        target_row.set_valign(Gtk.Align.CENTER)
        target_text = self.window._label(HERO_TARGET_CAPTION, "row-title")
        target_text.set_hexpand(True)
        target_row.append(target_text)
        self.target_dropdown = Gtk.DropDown.new_from_strings(
            [default_profile_name(slot) for slot in range(1, PROFILE_COUNT + 1)]
        )
        self.target_dropdown.connect("notify::selected", self._target_changed)
        self.window._set_a11y_label(
            self.target_dropdown, "Profile for manual sessions and GameMode"
        )
        target_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        target_actions.append(self.target_dropdown)
        self.details_button = Gtk.Button(label="View gaming slot settings")
        self.details_button.add_css_class("pill")
        self.details_button.connect("clicked", lambda *_: self._open_preview())

        target_row.append(target_actions)
        self.session_target = target_row

        self.auto_switch = Gtk.Switch()
        self.auto_switch.set_valign(Gtk.Align.CENTER)
        self.auto_switch.connect("notify::active", self._auto_switch_changed)
        self.gamemode_options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.gamemode_options.append(Gtk.Separator())
        self.gamemode_options.append(self.window._setting_row(
            "Start automatically with GameMode",
            GAMEMODE_SWITCH_SUBTITLE,
            self.auto_switch,
        ))

        detection = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        detection.set_valign(Gtk.Align.CENTER)
        detection_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        detection_text.set_hexpand(True)
        self.detection_title = self.window._label(
            "When a linked game starts", "row-title"
        )
        self.detection_subtitle = self.window._label("", "row-sub", wrap=True)
        detection_text.append(self.detection_title)
        detection_text.append(self.detection_subtitle)
        detection.append(detection_text)
        self.launch_mode = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self.mode_buttons = []
        for mode, label in enumerate(("Do nothing", "Ask me", "Switch")):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _, index=mode: self._launch_mode_changed(index))
            self.launch_mode.append(button)
            self.mode_buttons.append(button)
        self._requested_mode = 1
        self.window._set_a11y_label(self.launch_mode, "When a game starts")
        self.include_files = Gtk.Button(label="Include game files")
        self.include_files.add_css_class("flat")
        self.include_files.connect("clicked", lambda *_: self._ask_detection_consent(
            self.service.launch_mode() if self.service else 1
        ))
        detection.append(self.launch_mode)
        card.append(detection)
        self.options = Gtk.Expander(label="Profile options")
        self.options.add_css_class("game-options")
        card.append(self.options)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.options.set_child(body)
        self.option_rows = body
        body.append(self.include_files)
        self.default_choice = Gtk.DropDown.new_from_strings(["Off"])
        self.default_choice.connect("notify::selected", self._default_changed)
        self.window._set_a11y_label(self.default_choice, "Default gaming profile")
        self.default_row = self.window._setting_row(
            "Default gaming profile", "Individual game assignments take priority.", self.default_choice
        )
        body.append(self.default_row)
        self.controls = card
        body.append(self.gamemode_options)
        body.append(self.details_button)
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
        card.set_vexpand(False)
        card.add_css_class("game-suggestion")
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
        self.session_pill = self.window._label("OFF", "status-pill offline")
        body = self.hero_body
        self.session_status = self.window._label(
            "No gaming session active.", "row-title", wrap=True
        )
        self.session_detail = self.window._label("", "row-sub", wrap=True)
        status = Gtk.Box(spacing=8)
        status.append(self.session_pill)
        status.append(self.session_status)
        status.set_visible(False)
        self.session_status_row = status
        session_row = Gtk.Box(spacing=12)
        session_row.append(self.session_target)
        self.session_target.set_hexpand(True)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        actions.set_hexpand(True)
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
        self.keep_button = Gtk.Button()
        self.keep_button.add_css_class("flat")
        self.keep_button.connect("clicked", lambda *_: self._manager().keep_current())
        actions.append(self.keep_button)
        self.end_button.add_css_class("suggested-action")
        actions.append(self.end_button)
        actions.set_valign(Gtk.Align.CENTER)
        session_row.append(actions)
        body.append(session_row)
        self.session_actions = actions
        self.session_card = session_row
        body.append(status)
        body.append(self.session_detail)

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
        if stored is None and not self.service.automation_enabled():
            return None
        state = self.window._state
        current = state.profile if state is not None else None
        return effective_target_slot(stored, current)

    def _manager(self):
        return getattr(self.window, "game_session", None)

    def _session_view(self):
        manager = self._manager()
        return manager.view if manager is not None else None

    def _automatic_switching_warning(self) -> str:
        """Explain why the stored automatic mode cannot run here, if it cannot."""
        if self.service is None:
            return "Local profile data is unavailable."
        if not self.service.store.writable:
            return "The local game-profile store is read-only."
        identity = self.service.identity
        if identity is None or not identity.has_strong:
            return (
                "Automatic switching needs a unique mouse identity. "
                "Reconnect or confirm this mouse, then use Start if needed."
            )
        if not getattr(self.window.worker, "can_switch_profiles", False):
            return (
                "Profile switching is unavailable on this connection. "
                "Use Start for a manual session."
            )
        detection = self._detection_view()
        if (
            detection is not None
            and detection.state == TITLE_WATCHING
            and "steam-scopes" in (detection.source or "")
        ):
            has_automatic_file = any(
                provider == "file"
                and detectable_title(provider, provider_id)
                and not suggestion_only(provider_id.removeprefix("file:"))
                for provider, provider_id, *_rest in self.service.detection_links()
            )
            if not has_automatic_file:
                return (
                    "Suggestions only: the Steam activity log is unavailable. "
                    "Restart ATK Control to retry automatic switching."
                )
        return ""

    @staticmethod
    def _target_locked(view) -> bool:
        return bool(
            view is not None
            and getattr(view, "phase", None) in ("starting", "active", "ending")
        )

    def _selector_locked(self, view) -> bool:
        # A scheduled switch has no active session to display yet.
        return self._target_locked(view) or bool(view and view.auto_start_scheduled)

    def _offline_enrollment_id(self) -> str | None:
        """Return the saved mouse whose local links are managed offline."""
        if self.service is None or self.window._connected:
            return None
        summaries = self.service.store.summaries()
        if not summaries:
            self._offline_id = None
            return None
        ids = [summary.id for summary in summaries]
        if self._offline_id not in ids:
            self._offline_id = None
        return self._offline_id

    def _management_id(self) -> str | None:
        if self.service is None:
            return None
        if self.service.active_id is not None:
            return self.service.active_id
        return self._offline_enrollment_id()

    def _management_links(self, enrollment_id: str | None) -> dict[str, int]:
        if self.service is None or not enrollment_id:
            return {}
        if enrollment_id == self.service.active_id:
            return self.service.links()
        return self.service.store.links(enrollment_id)

    def _display_names(self) -> Sequence[str]:
        if self.service is not None:
            if self.service.active_id is not None and self.service.names:
                return self.service.names
            if not self.window._connected:
                enrollment_id = self._offline_enrollment_id()
                names = (
                    self.service.store.names(enrollment_id)
                    if enrollment_id is not None else None
                )
                if names:
                    return names
            if self.service.names:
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

    def _record_mouse_status(self, record) -> str:
        enrollment = record.get("enrollment_id") if record else None
        if not isinstance(enrollment, str) or not enrollment.strip():
            return "unidentified"
        if self.service is None:
            return "unavailable"
        if self.service.active_id == enrollment:
            return "same"
        if self.service.active_id is not None:
            return "different"
        if self.service.identity is not None:
            return "unconfirmed"
        return "disconnected"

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
                    f"Returns to {baseline} when GameMode ends.",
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
                    "Waiting for GameMode to turn off.",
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
            "Choose a gaming slot and start a session.",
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
                "Reopen ATK Control to try again."
            )
            self.session_status.set_text("Gaming sessions unavailable")
            self._set_session_pill("OFF", "offline")
            self.session_status.set_visible(True)
            self.session_detail.set_text(
                "Reopen ATK Control to try again."
            )
            self.session_detail.set_visible(True)
            self.start_button.set_visible(False)
            self.end_button.set_visible(False)
            self.session_actions.set_visible(False)
            return

        names = self._display_names()
        pill, css, status, fallback = self._session_texts(view, names)
        linked = self.service.launch_mode() == 2
        auto_warning = self._automatic_switching_warning() if linked else ""
        auto_banner = ""
        if linked and view.auto_enabled and view.phase in ("waiting", "idle"):
            pill, css, status, fallback = "AUTO", "", "Automatic switching", ""
            if view.observer_state in ("unknown", "off", "unavailable"):
                pill, css, status = "PAUSED", "offline", "Waiting for game detection"
        if (
            linked and view.link and view.phase in ("waiting", "idle")
            and auto_warning
        ):
            if not view.auto_enabled:
                pill, css, status = "PAUSED", "offline", "Automatic switching unavailable"
            else:
                pill, css, status = "SUGGEST", "warning", "Suggestions only"
            auto_banner = auto_warning
        if pill == "OFF" and self.service.detection_enabled():
            pill = "IDLE"
        self.session_status.set_text(status)
        self._set_session_pill(pill, css)
        self.session_status.set_visible(bool(status))
        detail = getattr(view, "message", "") or fallback
        if linked and view.auto_enabled and view.phase in ("waiting", "idle", "active"):
            detail = fallback if view.source != "manual" else detail
        if auto_banner:
            detail = auto_banner
        if view.phase == "active" and view.source == "manual" and not view.message:
            detail = ""
        if not view.message and not view.auto_enabled and view.phase in ("idle", "waiting") and not auto_banner:
            current = self._current_profile_slot()
            detail = f"End the session to return to Slot {current}." if current and self._effective_target() else ""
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
        chosen = self._effective_target() is not None
        self.auto_switch.set_sensitive(can_toggle and not linked and (chosen or view.auto_enabled))
        self.gamemode_options.set_visible(not linked and not self._target_locked(view))
        if view.auto_locked:
            toggle_tip = "End the active gaming session before changing automatic switching."
        elif self.service.active_id is None:
            toggle_tip = "Confirm your mouse to enable automatic switching."
        elif not can_identify:
            toggle_tip = "Automatic switching needs a unique mouse identity. Use Start instead."
        elif not self.window.worker.can_switch_profiles:
            toggle_tip = "Profile switching is unavailable on this mouse."
        elif not self.service.store.writable:
            toggle_tip = "The local game-profile store is read-only."
        else:
            toggle_tip = "Opt-in: use the selected profile while GameMode is active."
        self.auto_switch.set_tooltip_text(toggle_tip)

        self.start_button.set_sensitive(bool(view.can_start_manual and chosen))
        self.end_button.set_label(
            f"End and restore Slot {view.baseline}" if view.baseline else "End session"
        )
        self.end_button.set_sensitive(bool(view.can_end))
        show_end = bool(
            view.source in ("manual", "gamemode", "linked")
            and view.phase in ("starting", "active", "ending")
        )
        self.start_button.set_visible(not show_end)
        self.end_button.set_visible(show_end)
        self.keep_button.set_visible(bool(show_end and view.can_end and view.target))
        if view.target:
            self.keep_button.set_label(f"Keep Slot {view.target}")
        self.keep_button.set_tooltip_text("End the session and stay on the current slot.")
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
        self.session_status_row.set_visible(text not in ("OFF", "IDLE", "ACTIVE") or bool(self.session_status.get_text()))
        self.session_pill.set_visible(text not in ("OFF", "IDLE"))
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
        mouse_status = self._record_mouse_status(record)
        if current_slot is not None:
            current = f"Current profile: {profile_name(current_names, current_slot)}."
        elif mouse_status == "different":
            current = "Current profile: unavailable for this saved mouse."
        elif mouse_status == "unconfirmed":
            current = "Current profile: unavailable until this mouse is confirmed."
        else:
            current = "Current profile: unavailable (no mouse connected)."
        if mouse_status == "unidentified":
            current += " This record has no saved mouse identity and cannot be restored."
        elif mouse_status == "different":
            current += " This record belongs to a different saved mouse."
        elif mouse_status == "unconfirmed":
            current += " Confirm this mouse before restoring."
        elif mouse_status == "disconnected" or (
            mouse_status == "same" and current_slot is None
        ):
            current += " Connect the saved mouse to restore."
        elif mouse_status == "unavailable":
            current += " The profile service is unavailable."
        elif mouse_status == "same" and current_slot == record["baseline"]:
            current += " The starting profile is already active."
        elif (
            mouse_status == "same" and current_slot is not None
            and current_slot != record["target"]
        ):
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
        mouse_status = self._record_mouse_status(record)
        if current_slot is not None:
            current_label = profile_name(current_names, current_slot)
        elif mouse_status in ("unconfirmed", "different"):
            current_label = "unavailable for this connected mouse"
        else:
            current_label = "unavailable (no mouse connected)"
        matched = mouse_status == "same"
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
        if mouse_status == "unidentified":
            body += "\n\nThis record has no saved mouse identity, so you can only dismiss it."
        elif mouse_status == "different":
            body += (
                "\n\nThis record belongs to a different saved mouse and cannot "
                "be applied to the connected mouse."
            )
        elif mouse_status == "unconfirmed":
            body += "\n\nConfirm the saved mouse before restoring."
        elif mouse_status == "unavailable":
            body += "\n\nThe local profile data is unavailable."
        elif current_slot is None:
            body += "\n\nConnect the enrolled mouse to restore."
        elif current_slot == record["baseline"]:
            body += "\n\nThe starting profile is already active; no switch is needed."
        elif safe_restore:
            body += (
                f"\n\nRestore switches back to {baseline} only after the mouse "
                f"confirms that it is still on {target}."
            )
        elif current_slot == record["target"]:
            body += (
                "\n\nThe session profile is active, but restoring is unavailable "
                "on this connection. This can happen on a read-only mouse or when "
                "profile switching is not available."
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
            label = "Keep current and clear record" if safe_restore else "Clear record"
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
        target = self._effective_target()
        if target is None or not manager.manual_start(target=target):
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
                "Confirm your mouse to enable automatic switching."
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

    def _launch_mode_changed(self, mode: int) -> None:
        if self.service is None:
            return
        self._refresh_detection()
        if not self.launch_mode.get_sensitive() or mode == self.service.launch_mode():
            return
        if mode == 2:
            identity = self.service.identity
            if self.service.automation_enabled():
                self.window.toast(
                    "End the current session, then turn off GameMode switching."
                    if self._target_locked(self._session_view())
                    else "Turn off automatic GameMode switching under “Profile options”."
                )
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
            if game and (detectable_title("file", "file:" + game.context_path) or (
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
            "Switch when a linked game starts and switch back on exit. "
            "Wine games and ROMs get suggestions only."
            if auto else "You decide whether to switch when a linked game starts."
        )
        dialog = Adw.AlertDialog(
            heading="Switch profiles automatically?" if auto else "Suggest game profiles?",
            body=detail + "\n\nATK Control checks Steam activity, running apps and Wine or emulator "
            "arguments locally. GameMode and similar tools can trigger suggestions. "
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
        auto_warning = self._automatic_switching_warning() if mode == 2 else ""
        for index, button in enumerate(self.mode_buttons):
            label = ("Do nothing", "Ask me", "Switch")[index]
            text = ("✓ " if index == mode else "") + label
            if button.get_label() != text:
                button.set_label(text)
            if index == mode:
                button.add_css_class("game-selected")
            else:
                button.remove_css_class("game-selected")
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
            subtitle = (
                "Game detection is unavailable inside Flatpak. Use manual sessions or GameMode."
            )
        elif not active:
            subtitle = ""
        elif controller is None:
            subtitle = "Game detection is unavailable."
        elif not mode:
            subtitle = MANUAL_MODE_SUBTITLE
        elif view is None or view.state == TITLE_OFF:
            subtitle = "Link a Steam game or choose a game file."
        elif view.state != TITLE_WATCHING:
            subtitle = view.reason or "Checking for linked games…"
        elif view.reason:
            subtitle = view.reason
        elif mode == 2 and auto_warning:
            subtitle = auto_warning
        elif legacy:
            subtitle = "Steam only"
        elif mode == 2:
            subtitle = "Restores your profile on exit. Some games only support suggestions."
        else:
            subtitle = SUGGEST_MODE_SUBTITLE
        if active and not self.service.view.strong_identity and not self._detection_platform_blocked:
            suffix = weak_identity_suffix(mode, auto_warning if subtitle == auto_warning else "")
            if suffix:
                subtitle = (subtitle + " " if subtitle else "") + suffix
        elif self.service.automation_enabled() and not mode:
            subtitle = "GameMode switching is enabled below. Linked games are not monitored."
        self.detection_subtitle.set_text(subtitle)
        self.detection_subtitle.set_visible(bool(subtitle))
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
                f"Different profiles ({labels}). Check the assignments below."
            )
            self.detected_action.set_label("Find games")
            self.detected_action.set_sensitive(True)
            self._detected_action_kind = "conflict"
            self._detected_target = None
        else:
            slot = next(iter(match.slots))
            name = profile_name(names, slot)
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
                    f"{name} is active."
                )
                self.detected_action.set_visible(False)
                self._detected_action_kind = None
            else:
                can_start = bool(session is not None and session.can_start_manual)
                if can_start:
                    self.detected_detail.set_text(
                        "Start a temporary session. End and restore when finished."
                    )
                else:
                    self.detected_detail.set_text(
                        "End the current session or finish the review before switching."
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
            if self.library:
                self.library.profile_filter.set_selected(0)
                self.library.launcher.set_selected(0)
                self.library.search.set_text("")
                self.library.search.grab_focus()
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
        if active is not None:
            self._offline_id = active
        names = self._display_names()
        target = self._effective_target()
        self._refresh_targets(active, names, target)
        self._refresh_notice(active)
        self._refresh_mouse_choice(active)
        self._refresh_profiles()
        view = self._session_view()
        self._refresh_session(view)
        self._refresh_recovery(view)
        self._refresh_detection()
        hint = self._hints.sources
        detection = self._detection_view()
        if (hint and view and view.can_start_manual and target and target != self._current_profile_slot()
                and not self.detection_card.get_visible() and detection and not detection.running
                and not view.auto_start_scheduled and view.phase in ("idle", "waiting")):
            self.session_status.set_text("Gaming activity detected")
            self.session_status.set_visible(True)
            self.session_detail.set_text("Shared gaming activity · Game title unknown")
            self.session_detail.set_visible(True)
            self._set_session_pill("SUGGESTION", "")
            self.start_button.add_css_class("suggested-action")
        elif self._detected_action_kind == "use" and view and view.can_start_manual:
            # Offer a second action only if it selects a different bank.
            if self._detected_target == target:
                self.start_button.set_visible(False)
                self.session_actions.set_visible(False)
                if not view.auto_enabled and not view.message:
                    self.session_detail.set_visible(False)
            elif target is not None:
                self.start_button.remove_css_class("suggested-action")
        else:
            self.start_button.add_css_class("suggested-action")

        busy = self._target_locked(view)
        self.controls.set_visible(bool(active or busy))
        self.default_row.set_visible(bool(active and not busy and not self._detection_platform_blocked))
        self.session_target.set_visible(not busy and active is not None)
        self.session_card.set_visible(bool(active or busy))
        if not (active or busy):
            self.session_detail.set_visible(False)
        self.session_status_row.set_visible(bool((busy or hint) and self.session_status.get_text()))
        if self.library is not None:
            hidden = bool(self.window._connected and not active and self._choices)
            self.library.widget.set_visible(not hidden)
            if not hidden:
                self.library.refresh()

        self._refresh_hero(state, active, names)

    def _refresh_hero(self, state, active, names) -> None:
        assert self.service
        current = self._current_profile_slot()
        waiting = (not self.window._connected
                   and getattr(self.window.worker, "waiting_for_mouse", False) is True)
        self.hero.set_visible(bool(current or waiting))
        if not current and not waiting:
            return
        view = self._session_view()
        busy = self._target_locked(view)

        def caption(slot):
            name = profile_name(names, slot)
            return f"Slot {slot}" if name == default_profile_name(slot) else f"Slot {slot} · {name}"

        prefix = "Gaming session on" if busy and view.phase == "active" else HERO_ACTIVE_CAPTION
        if waiting:
            active = self._offline_enrollment_id()
            self.active_slot.set_text("Receiver connected. Move the mouse to wake it.")
        else:
            self.active_slot.set_text(f"{prefix} {caption(current)}")
        self.origin.set_visible(bool(busy and view.baseline))
        if busy and view.baseline:
            self.origin.set_text(f"Started from {caption(view.baseline)}")
        counts = Counter(self.library.slot_assignments()) if active and self.library else Counter()
        writable = (current is not None and not self._selector_locked(view)
                    and not state.read_only and not state.telemetry_only
                    and self.window.worker.can_switch_profiles and self.window.profile_picker.is_sensitive())
        for n, (button, name, count) in enumerate(self.slots, 1):
            title = caption(n)
            name.set_text(title.removeprefix("Slot ") if " · " in title else title)
            total = counts[n]
            count.set_text(("1 game" if total == 1 else f"{total} games" if total else "No games")
                           if active else "Waiting" if waiting else SLOT_TILE_ONBOARD_SUBTITLE)
            if n == current:
                button.add_css_class("game-selected")
            else:
                button.remove_css_class("game-selected")
            button.set_sensitive(bool(writable))
            tip = f"{title} is active" if n == current else f"Switch immediately to {title}"
            if waiting:
                tip = f"{title} · Waiting for mouse"
            button.set_tooltip_text(tip)
            self.window._set_a11y_label(button, tip)

    def _refresh_targets(
        self, active: str | None, names: Sequence[str], target: int | None
    ) -> None:
        assert self.service is not None
        view = self._session_view()
        locked = self._selector_locked(view)
        signature = (active, tuple(names))
        labels = [
            profile_choice_label(names, slot) for slot in range(1, PROFILE_COUNT + 1)
        ]
        self._target_updating = True
        try:
            if signature != self._names_signature:
                self.default_choice.set_model(Gtk.StringList.new(["Off", *labels]))
                self._names_signature = signature
                self.target_dropdown.set_model(Gtk.StringList.new([*labels, "Choose profile…"]))
            self.default_choice.set_selected(self.service.store.game_default(active) or 0)
            self.default_choice.set_sensitive(bool(active and self.service.store.writable and not locked))
            self.target_dropdown.set_selected(target - 1 if target else PROFILE_COUNT)
            self.target_dropdown.set_sensitive(
                bool(active is not None and self.service.store.writable and not locked)
            )
            self.details_button.set_sensitive(active is not None and target is not None)
            self.target_dropdown.set_tooltip_text(
                "The target is locked while a session is pending or active."
                if locked
                else (
                TARGET_TOOLTIP
                if active is not None
                else "Choose your mouse first"
                )
            )
        finally:
            self._target_updating = False

    def _default_changed(self, dropdown, *_args) -> None:
        if self._target_updating or not self.service or self._default_dialog:
            return
        service = self.service
        key = service.active_id
        slot = dropdown.get_selected()
        old = service.store.game_default(key)
        if not key or slot > PROFILE_COUNT or slot == (old or 0):
            return
        self._target_updating = True
        dropdown.set_selected(old or 0)
        self._target_updating = False
        if not dropdown.get_sensitive() or self._selector_locked(self._session_view()):
            return
        count = service.game_count() - len(service.links())
        revision = service.store.library_revision
        mode = service.launch_mode()
        if slot:
            heading = f"Use {profile_choice_label(service.names, slot)} as the default?"
            detail = ("New games added or scanned into your shared library will use this profile for this setup. "
                      "Specific assignments stay unchanged. ")
            if old:
                detail += "Games already using the default will follow this change. "
            detail += ("Supported games may switch the mouse automatically." if mode == 2 else
                       "You still decide when to switch.")
        else:
            heading = "Turn off the gaming default?"
            detail = "Games using the default will become unlinked. Specific assignments stay unchanged."
        dialog = Adw.AlertDialog(heading=heading, body=detail)
        include = Gtk.CheckButton(label=f"Also include existing unlinked games ({count})")
        if not old and count:
            dialog.set_extra_child(include)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("apply", "Apply")
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        self._default_dialog = dialog

        def apply(_dialog, response):
            self._default_dialog = None
            if response != "apply" or self._closed:
                return
            if (key != service.active_id or revision != service.store.library_revision
                    or mode != service.launch_mode() or service.store.game_default(key) != old
                    or self._selector_locked(self._session_view())
                    or not service.set_game_default(key, slot or None, include_existing=include.get_active())):
                self.window.toast("Setup changed or unavailable. Check the current setup and try again.")
            self.refresh()

        dialog.connect("response", apply)
        dialog.present(self.window)

    def _target_changed(self, *_args) -> None:
        if self._target_updating or self.service is None:
            return
        selected = self.target_dropdown.get_selected()
        if selected < 0 or selected >= PROFILE_COUNT:
            self._refresh_targets(self.service.active_id, self.service.names, self._effective_target())
            return
        if self._selector_locked(self._session_view()):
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

    def _refresh_notice(self, active: str | None) -> None:
        assert self.service is not None
        text = ""
        state = self.window._state
        if self.service.store.error and not self.service.store.writable:
            text = self.service.store.error
        elif not self.window._connected:
            if getattr(self.window.worker, "waiting_for_mouse", False) is True:
                if self.service.store.summaries() and not self._offline_enrollment_id():
                    text = "Choose a saved setup to edit game links offline."
            elif self.service.store.summaries():
                text = (
                    "Mouse disconnected. Choose a setup below to edit "
                    "its local links."
                )
            else:
                text = (
                    "No mouse connected. Add games now; link them after saving "
                    "this mouse."
                )
        elif active is None:
            text = "" if self.service.view.candidates and not self.service.view.error else profile_setup_prompt(self.service.view)
        elif state is not None and (state.read_only or state.telemetry_only):
            text = "This mouse is read-only. Local linking and previews remain available; switching is unavailable."
        elif not self.service.game_count():
            text = NO_GAMES_NOTICE
        elif self.service.store.error:
            text = self.service.store.error
        self.notice_label.set_text(text)
        self.notice_label.set_visible(bool(text))

    # -- actions -----------------------------------------------------------
    def _open_preview(self, slot: int | None = None) -> None:
        if self.service is None or not self.service.active_id:
            return
        target = slot if slot is not None else self._effective_target()
        if target is None:
            return
        self._preview_dialog = ProfilePreviewDialog(self, target)
        self._preview_dialog.dialog.present(self.window)

    def close(self) -> None:
        self._closed = True
        if self.setup_dialog:
            self.setup_dialog.close()
        if self._default_dialog:
            self._default_dialog.close()
        self._hints.stop()
        if self.library is not None:
            self.library.close()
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


class ProfilePreviewDialog(_SignalHost):
    """Local name and read-only settings for a single onboard profile."""

    def __init__(self, page: GameProfilesPage, slot: int) -> None:
        self.page = page
        self.window = page.window
        service = page.service
        assert service is not None
        self.service = service
        self.slot = slot
        self._track_connections()
        self.dialog = Adw.Dialog(title=profile_name(self.service.names, slot))
        self.dialog.set_content_width(620)
        self._mapped_handler = self.dialog.connect(
            "notify::mapped", self._mapped_changed
        )
        self._build()

    def _release_mapped_handler(self) -> None:
        self._disconnect_connections()
        if self._mapped_handler:
            try:
                self.dialog.disconnect(self._mapped_handler)
            except (TypeError, ValueError):
                pass
            self._mapped_handler = 0

    def _mapped_changed(self, *_args) -> None:
        if not self.dialog.get_mapped():
            if self.page._preview_dialog is self:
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
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(content)
        toolbar.set_content(scroll)
        self.dialog.set_content_height(560)
        self.dialog.set_child(toolbar)

        self._mouse = self.service.active_id
        self._original = self.service.names[self.slot - 1]
        rename = Gtk.Box(spacing=8)
        default = default_profile_name(self.slot)
        self.name_entry = Gtk.Entry(placeholder_text=default, hexpand=True)
        self.window._set_a11y_label(self.name_entry, f"Optional name for profile {self.slot}")
        self.name_entry.set_text("" if self._original == default else self._original)
        self._connect(self.name_entry, "activate", self._save_name)
        save = Gtk.Button(label="Save name")
        self._connect(save, "clicked", self._save_name)
        rename.append(self.name_entry)
        rename.append(save)
        rename.set_sensitive(self.service.store.writable)
        content.append(rename)
        self.name_note = self.window._label(f"Clear the name to use {default}.", "row-sub", wrap=True)
        content.append(self.name_note)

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
            state_text = f"Profile {self.slot} · Active"
        elif snapshot is not None:
            values = snapshot.get("values", {})
            state_text = (
                f"Profile {self.slot} · Last seen "
                f"{format_age(snapshot['captured_at'])}"
            )
            if state is not None:
                stale = snapshot_is_stale(snapshot, state)
        else:
            values = {}
            state_text = f"Profile {self.slot}"
        content.append(self.window._label(state_text, "row-sub", wrap=True))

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
                "Use this profile once to see its settings.",
                "row-sub", wrap=True,
            ))

        if rows:
            content.append(self.window._label(PROFILE_SCOPE_NOTE, "row-sub", wrap=True))


    def _save_name(self, *_args) -> None:
        names = list(self.service.names)
        if (not self._mouse or self.service.active_id != self._mouse
                or names[self.slot - 1] != self._original):
            self.name_note.set_text("The mouse or name changed. Reopen this profile to edit it.")
            return
        names[self.slot - 1] = self.name_entry.get_text()
        if not self.service.save_names(names):
            self.name_note.set_text(self.service.view.error or "Could not save this name.")
            return
        self.page.refresh()
        self.dialog.close()


class GameList:
    """One searchable library with bounded row creation and immediate local links."""

    def __init__(self, page: GameProfilesPage) -> None:
        self.page = page
        self.window = page.window
        assert page.service is not None
        self.service = page.service
        self.store = self.service.store
        self._closed = False
        self._scanning = False
        self._scan_available = not config.in_flatpak()
        self._icon_loader = page._icon_loader_if_needed()
        self._editor: GameEditorDialog | None = None
        self._revision = -1
        self._signature: tuple | None = None
        self._rows_signature: tuple | None = None
        self._all_games: tuple[GameRecord, ...] = ()
        self._matches: tuple[GameRecord, ...] = ()
        self._plans: dict[str, tuple[str, bool]] = {}
        self._links: dict[str, int] = {}
        self._followers: set[str] = set()
        self._pending_rows: dict[Gtk.Box, GameRecord] = {}
        self._fill_source = 0
        self._updating = False
        self._rows: dict[str, Gtk.DropDown] = {}
        self._file_hints: dict[str, tuple[Gtk.Label, str]] = {}
        self._build()

    def _build(self) -> None:
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.widget = content
        self.page.root.append(content)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.title = self.window._label("Games", "card-title")
        self.title.set_hexpand(True)
        head.append(self.title)
        self.scan_button = Gtk.Button(label="Scan for games")
        self.scan_button.set_visible(self._scan_available)
        self.scan_button.connect("clicked", lambda *_: self._scan_games())
        head.append(self.scan_button)
        self.add_button = Gtk.Button(label="Add game")
        self.add_button.connect("clicked", lambda *_: self._open_editor(None))
        head.append(self.add_button)
        content.append(head)
        self.search = Gtk.SearchEntry(placeholder_text="Search games")
        self.window._set_a11y_label(self.search, "Search games")
        self.search.connect("search-changed", self._search_changed)
        filters = Gtk.Box(spacing=8)
        self.search.set_hexpand(True)
        filters.append(self.search)
        self._sources: tuple[str, ...] = ()
        self.launcher = Gtk.DropDown.new_from_strings(["All sources"])
        self.window._set_a11y_label(self.launcher, "Filter by launcher or store")
        self.launcher.set_visible(False)
        self.launcher.connect("notify::selected", self._filter_changed)
        filters.append(self.launcher)
        self._filter_setup: str | None = None
        self._filter_names: tuple[str, ...] = ()
        self.profile_filter = Gtk.DropDown.new_from_strings(["All profiles"])
        self.profile_filter.set_tooltip_text("Show games assigned to a profile, including default links")
        self.window._set_a11y_label(self.profile_filter, "Filter games by profile")
        self.profile_filter.connect("notify::selected", self._filter_changed)
        filters.append(self.profile_filter)
        content.append(filters)
        self.status_label = self.window._label("", "row-sub", wrap=True)
        self.status_label.set_visible(False)
        content.append(self.status_label)
        self.empty_label = self.window._label("", "row-sub", wrap=True)
        content.append(self.empty_label)
        # Only the rows near the viewport need widgets, icons and file checks.
        self.model = Gtk.StringList.new([])
        factory = Gtk.SignalListItemFactory()
        factory.connect("bind", self._bind_row)
        factory.connect("unbind", self._unbind_row)
        self.listbox = Gtk.ListView(model=Gtk.NoSelection.new(self.model), factory=factory)
        self.listbox.add_css_class("boxed-list")
        self.listbox.set_show_separators(True)
        self.window._set_a11y_label(self.listbox, "Game library")
        self.viewport = Gtk.ScrolledWindow()
        self.viewport.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.viewport.set_max_content_height(420)
        self.viewport.set_propagate_natural_height(True)
        self.viewport.set_vexpand(False)
        self.viewport.set_child(self.listbox)
        content.append(self.viewport)

    def _selected_source(self) -> str | None:
        index = self.launcher.get_selected()
        return self._sources[index - 1] if 1 <= index <= len(self._sources) else None

    def _filter_changed(self, *_args) -> None:
        if not self._updating:
            self._search_changed()

    def _profile_filter_slot(self, active: str | None, names: Sequence[str]) -> int | None:
        """None shows all games, zero shows unlinked games, 1–4 select an effective slot."""
        visible = bool(active and self._all_games)
        self.profile_filter.set_visible(visible)
        if active != self._filter_setup or tuple(names) != self._filter_names:
            selected = self.profile_filter.get_selected() if active == self._filter_setup else 0
            self._filter_setup = active
            self._filter_names = tuple(names)
            labels = [profile_choice_label(names, n) for n in range(1, PROFILE_COUNT + 1)]
            self._updating = True
            try:
                self.profile_filter.set_model(Gtk.StringList.new(["All profiles", *labels, "Not linked"]))
                self.profile_filter.set_selected(selected)
            finally:
                self._updating = False
        index = self.profile_filter.get_selected() if visible else 0
        if index == PROFILE_COUNT + 1:
            return 0
        return index or None

    def _refresh_sources(self) -> None:
        labels = {label for game in self._all_games for label in game.categories}
        sources = tuple(sorted(labels, key=lambda label: (label != "Steam", label.casefold())))
        if sources == self._sources:
            return
        previous = self._selected_source()
        self._sources = sources
        self._updating = True
        try:
            self.launcher.set_model(Gtk.StringList.new(["All sources", *sources]))
            self.launcher.set_visible(len(sources) > 1)
            if previous in sources and len(sources) > 1:
                self.launcher.set_selected(sources.index(previous) + 1)
            else:
                self.launcher.set_selected(0)
        finally:
            self._updating = False

    def slot_assignments(self):
        return self._links.values()

    def _search_changed(self, *_args) -> None:
        self.refresh()
        self.viewport.get_vadjustment().set_value(0)

    def _locked(self) -> bool:
        view = self.page._session_view()
        return bool(view and (view.auto_locked or view.auto_start_scheduled))

    def refresh(self) -> None:
        if self._closed:
            return
        if self._revision != self.store.library_revision:
            self._revision = self.store.library_revision
            self._all_games = self.service.games()
            self._refresh_sources()
        self._update_buttons()
        active = self.page._management_id()
        names = self.page._display_names()
        slot = self._profile_filter_slot(active, names)
        previous_links = self._links
        self._links = self.page._management_links(active)
        default = self.store.game_default(active)
        self._followers = self.store.followers(active) if default else set()
        query = self.search.get_text().strip().casefold()
        source = self._selected_source()
        locked = self._locked()
        signature = (self._revision, active, default, names, query, source, slot, locked,
                     self.store.writable, self._scan_available)
        if signature != self._signature or (slot is not None and previous_links != self._links):
            self._signature = signature
            games = [g for g in self._all_games
                     if (slot is None or self._links.get(g.id, 0) == slot)
                     and (not source or source in g.categories)
                     and (not query or query in g.title.casefold() or any(query in label.casefold() for label in g.categories))]
            total = len(games)
            self.title.set_text(f"Games · {total}" if self._all_games else "Games")
            self.search.set_visible(bool(self._all_games or query))
            self.empty_label.set_visible(not total)
            self.viewport.set_min_content_height(min(6, total) * 60)
            self.viewport.set_visible(bool(total))
            self.empty_label.set_text(
                "No matching games." if query or source or slot is not None else
                EMPTY_LIBRARY_HINT if self._scan_available else
                "Add a game to get started. This installation cannot scan host games."
            )
            matches = tuple(games)
            rows_signature = (matches, tuple(names), active, default, self.store.writable, locked)
            # A rescan can change file availability without changing stored paths.
            if rows_signature != self._rows_signature or any(
                self._row_plan(game) != self._plans[game.id]
                for game in matches if game.id in self._plans and game.context_path
            ):
                self._rows_signature = rows_signature
                self._matches = matches
                self.model.splice(0, self.model.get_n_items(), [game.id for game in matches])
        detecting = bool(self.service.launch_mode()) and self._scan_available
        for key, (label, source) in self._file_hints.items():
            hint = " · Choose a game file" if detecting and key in self._links else ""
            if label.get_text() != source + hint:
                label.set_text(source + hint)
                label.set_tooltip_text(source + hint)
        self._updating = True
        try:
            for key, dropdown in self._rows.items():
                selected = self._selection(key)
                if dropdown.get_selected() != selected:
                    dropdown.set_selected(selected)
        finally:
            self._updating = False

    def _row_plan(self, game) -> tuple[str, bool]:
        """Subtitle text and file-hint flag for one row.

        File checks run when GTK binds a game to a row.
        """
        source = " · ".join(game.categories)
        needs_file = False
        if not self._scan_available and game.source != "Manual":
            source += " · Manual"
        elif game.context_path and not game_path_exists(game.context_path):
            source += " · File not found"
        elif (game.provider != "steam" and game.context_path
              and unsupported_launch_form(game.context_path)):
            source += " · Manual switching only"
        elif not (detectable_title(game.provider, game.provider_id) or game_file(game.context_path)):
            needs_file = True
        elif game.provider != "steam" and suggestion_only(game.context_path):
            source += " · Suggestions only"
        if game.missing:
            source += " · Not found in last scan"
        return source, needs_file

    def _selection(self, key: str) -> int:
        return PROFILE_COUNT + 1 if key in self._followers else self._links.get(key, 0)

    def _unbind_row(self, _factory, item):
        line = item.get_child()
        if line is None:
            return
        if line.pending_map:
            line.disconnect(line.pending_map)
            self._pending_rows.pop(line, None)
            item.set_child(None)
            return
        key, dropdown, edit, select_id, edit_id = line.binding
        dropdown.disconnect(select_id)
        edit.disconnect(edit_id)
        if self._rows.get(key) is dropdown:
            self._rows.pop(key)
            self._file_hints.pop(key, None)
            self._plans.pop(key, None)
        item.set_child(None)

    def _bind_row(self, _factory, item):
        game = self._matches[item.get_position()]
        item.set_activatable(False)
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        line.set_margin_top(9)
        line.set_margin_bottom(9)
        line.set_margin_start(14)
        line.set_margin_end(10)
        line.pending_map = 0
        # GTK prepares about 200 items ahead of scrolling. Keep those as
        # empty boxes until shown, avoiding offscreen dropdowns and file I/O.
        if len(self._matches) > 24:
            line.set_size_request(-1, 36)
            line.pending_map = line.connect("map", self._queue_row, game)
        else:
            self._populate_row(line, game)
        item.set_child(line)

    def _queue_row(self, line, game):
        # The initial map precedes allocation and includes offscreen items.
        self._pending_rows[line] = game
        if not self._fill_source:
            self._fill_source = GLib.idle_add(self._fill_visible)

    def _fill_visible(self) -> bool:
        self._fill_source = 0
        pending, self._pending_rows = self._pending_rows, {}
        for line, game in pending.items():
            if line.get_mapped():
                self._populate_row(line, game)
        return False

    def _populate_row(self, line, game):
        if line.pending_map:
            line.disconnect(line.pending_map)
            line.pending_map = 0
        active = self.page._management_id()
        names = self.page._display_names()
        line.append(GameAvatar(game.title, game.id, game.icon, size=36, loader=self._icon_loader).widget)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)
        title = self.window._label(game.title, "row-title")
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_tooltip_text(game.title)
        text.append(title)
        source, needs_file = self._plans[game.id] = self._row_plan(game)
        hint = (" · Choose a game file" if needs_file and not game.missing and self._scan_available
                and game.id in self._links and self.service.launch_mode() else "")
        subtitle = self.window._label(source + hint, "row-sub")
        if needs_file and not game.missing:
            self._file_hints[game.id] = (subtitle, source)
        subtitle.set_ellipsize(Pango.EllipsizeMode.END)
        subtitle.set_tooltip_text(source + hint)
        text.append(subtitle)
        line.append(text)
        labels = [
            profile_choice_label(names, slot) for slot in range(1, PROFILE_COUNT + 1)
        ]
        default = self.store.game_default(active)
        if default:
            labels.append(f"Default · {profile_name(names, default)}")
        unlinked = ("Keep current" if default else "Not linked") if active else "Choose setup"
        dropdown = Gtk.DropDown.new_from_strings([unlinked, *labels])
        dropdown.set_valign(Gtk.Align.CENTER)
        dropdown.set_sensitive(bool(active and self.store.writable and not self._locked()))
        self.window._set_a11y_label(dropdown, f"Profile for {game.title}")
        self._rows[game.id] = dropdown
        dropdown.set_selected(self._selection(game.id))
        select_id = dropdown.connect("notify::selected",
                                     lambda button, *_: self._assign(button, game.id, active))
        line.append(dropdown)
        edit = Gtk.Button.new_from_icon_name("document-edit-symbolic")
        edit.set_valign(Gtk.Align.CENTER)
        edit.add_css_class("flat")
        edit.set_sensitive(self.store.writable and not self._locked())
        edit.set_tooltip_text(f"Edit {game.title}")
        self.window._set_a11y_label(edit, f"Edit {game.title}")
        edit_id = edit.connect("clicked", lambda *_: self._open_editor(game.id))
        line.append(edit)
        line.binding = game.id, dropdown, edit, select_id, edit_id

    def _assign(self, dropdown, key, active):
        if self._updating or self._closed or self._rows.get(key) is not dropdown:
            return
        slot = dropdown.get_selected()
        inherit = slot == PROFILE_COUNT + 1
        if (self._locked() or active != self.page._management_id()
                or not self.service.assign_game_for(active, key, 0 if inherit else slot, inherit=inherit)):
            self.refresh()
            self.window.toast(self.store.error or "Could not save the profile link.")
            return
        self._set_status("")
        self.page.refresh()
        if slot:
            self.page.offer_detection()

    def _set_status(self, text: str) -> None:
        self.status_label.set_text(text)
        self.status_label.set_visible(bool(text))

    def _update_buttons(self) -> None:
        writable = self.store.writable and not self._locked()
        self.scan_button.set_label("Scanning…" if self._scanning else "Scan for games")
        self.scan_button.set_sensitive(writable and self._scan_available and not self._scanning)
        self.add_button.set_sensitive(writable)

    def _open_editor(self, game_id: str | None) -> None:
        game = self.service.game(game_id) if game_id else None
        if self._closed or self._locked() or self._editor or (game_id and game is None):
            return
        self._editor = GameEditorDialog(self, game)
        self._editor.dialog.present(self.window)

    def _editor_added(self, game_id: str) -> None:
        game = self.service.game(game_id)
        self.profile_filter.set_selected(0)
        self.launcher.set_selected(0)
        self.search.set_text(game.title if game else "")
        self._search_changed()
        if self.service.active_id is not None:
            self._set_status("Choose a profile.")
        else:
            self._set_status("Connect and confirm your mouse to assign a profile.")

    def _editor_changed(self, game_id: str, removed: bool = False) -> None:
        self.search.set_text("")
        self._search_changed()
        self._set_status("")
        if not removed and game_id in self.service.links():
            self.page.offer_detection()

    def _scan_games(self) -> None:
        if self._scanning or not self._scan_available or not self.store.writable or self._locked():
            return
        self._scanning = True
        self._set_status("Checking installed games…")
        self._update_buttons()
        threading.Thread(target=self._scan_worker, daemon=True, name="atk-game-scan").start()

    def _scan_worker(self) -> None:
        try:
            result = game_library.scan_installed_games()
        except Exception:
            logger.exception("game library scan failed")
            result = None
        GLib.idle_add(self._scan_finished, result)

    def _scan_finished(self, result) -> bool:
        if self._closed:
            return False
        self._scanning = False
        self._update_buttons()
        if result is None or not result.available:
            self._set_status("Could not scan games. You can still add a game manually.")
        elif self._locked():
            self._set_status("Scan again after the gaming session.")
        elif not self.service.merge_scan(
            result.games, scanned_at=result.scanned_at,
            complete=not result.warnings,
        ):
            self._set_status(self.store.error or "Could not save the game library.")
        else:
            self._icon_loader.invalidate()
            self.search.set_text("")
            self._search_changed()
            self._set_status(" ".join(result.warnings) or (
                "No games found. Add a game manually." if not result.games else ""
            ))
        return False

    def close(self) -> None:
        self._closed = True
        if self._fill_source:
            GLib.source_remove(self._fill_source)
            self._fill_source = 0
        self._pending_rows.clear()
        self.listbox.set_model(None)
        self.listbox.set_factory(None)
        if self._editor:
            self._editor.close()



class GameEditorDialog(_SignalHost):
    """Add a manual game or edit one local game record."""

    def __init__(self, games_dialog: GameList, game: GameRecord | None) -> None:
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
            self.window._set_a11y_label(clear, "Clear game file")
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
        chooser.set_title("Choose a game executable or ROM")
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
        if not self.page._detection_platform_blocked and not game_file(path):
            self._error("Choose the game itself, such as an .exe or ROM.")
            return
        self._context_path = path
        if self.game is None and not self.name_entry.get_text().strip():
            self.name_entry.set_text(Path(path).stem.replace("_", " ")[:200])
        if self.game is None and not self._icon_changed and not config.in_flatpak():
            for extension in (".png", ".jpg", ".webp"):
                image = str(Path(path).with_suffix(extension))
                if game_icons.load_icon_pixbuf(image, size=32) is not None:
                    self._use_image(image)
                    break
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
        self._use_image(path)

    def _use_image(self, path: str) -> None:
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
        if self.games_dialog._locked():
            self._error("End the session before editing games.")
            return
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
        if response != "remove" or self.game is None or self.games_dialog._locked():
            return
        if not self.service.remove_game(self.game.id):
            self._error(self.store.error or "Could not remove the game.")
            return
        game_id = self.game.id
        self.close()
        self.games_dialog._editor_changed(game_id, removed=True)
