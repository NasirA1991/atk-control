"""GTK page and dialogs for local Game Profiles."""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk, Pango  # noqa: E402

from . import game_icons, game_library  # noqa: E402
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
    profile_choice_label,
    profile_name,
)

logger = logging.getLogger(__name__)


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
        self._names_signature: tuple[str | None, tuple[str, ...]] | None = None
        self._link_signature: object | None = None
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
        self._build_footer()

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
        self.window._setting_row("Use profile", "", self.target_dropdown, body)
        note = self.window._label(
            "The selected profile is used for linked games and gaming sessions.",
            "row-sub", wrap=True,
        )
        body.append(note)
        body.append(Gtk.Separator())

        linked = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        linked.set_valign(Gtk.Align.CENTER)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)
        self.linked_title = self.window._label("Linked games", "row-title")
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

        self.details_button = Gtk.Button(label="View settings")
        self.details_button.add_css_class("pill")
        self.details_button.connect("clicked", lambda *_: self._open_preview())
        self.window._setting_row("Mouse settings", "", self.details_button, body)
        self.root.append(card)

    def _build_footer(self) -> None:
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.footer_note = self.window._label(
            "Beta · Linking games and previews stay local. No mouse settings are changed here yet.",
            "row-sub", wrap=True,
        )
        self.footer_note.set_hexpand(True)
        footer.append(self.footer_note)
        self.footer_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.append(self.footer_actions)
        self.root.append(footer)

    # -- helpers -----------------------------------------------------------
    def _icon_loader_if_needed(self) -> GameIconLoader:
        if self._icon_loader is None:
            self._icon_loader = GameIconLoader()
        return self._icon_loader

    def _effective_target(self) -> int | None:
        if self.service is None or self.service.active_id is None:
            return None
        stored = self.service.target_slot()
        if stored in (1, 2, 3, 4):
            return int(stored)
        state = self.window._state
        current = state.profile if state is not None else None
        return 2 if current == 1 else 1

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

    # -- hero and profile selection ---------------------------------------
    def _refresh_hero(
        self,
        state,
        active: str | None,
        names: Sequence[str],
        target: int | None,
    ) -> None:
        connected = bool(self.window._connected and state is not None)
        current = state.profile if connected and state.profile else None
        current_label = profile_name(names, current) if current else "—"
        self.current_name.set_text(current_label)
        self.current_name.set_tooltip_text(
            profile_choice_label(names, current) if current else ""
        )
        if current and not state.telemetry_only:
            self.current_summary.set_text(summary_line(values_from_state(state)))
        else:
            self.current_summary.set_text("—")

        if active is not None and target is not None:
            target_name = profile_name(names, target)
            self.target_name.set_text(target_name)
            self.target_name.set_tooltip_text(profile_choice_label(names, target))
            live = bool(connected and current == target and not state.telemetry_only)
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
                bool(active is not None and self.service.store.writable)
            )
            self.target_dropdown.set_tooltip_text(
                "Profile selected for local links and gaming sessions"
                if active is not None
                else "Open Device to confirm or save this mouse first"
            )
        finally:
            self._target_updating = False

    def _target_changed(self, *_args) -> None:
        if self._target_updating or self.service is None:
            return
        selected = self.target_dropdown.get_selected()
        if selected < 0 or selected >= PROFILE_COUNT:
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
        self.target_dropdown.set_sensitive(
            bool(active is not None and self.service.store.writable)
        )
        self.details_button.set_sensitive(bool(active is not None and target is not None))
        self.linked_button.set_sensitive(True)

    def _refresh_notice(self, active: str | None) -> None:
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
        if self._icon_loader is not None:
            self._icon_loader.close()
            self._icon_loader = None


class ProfilePreviewDialog:
    """Read-only preview of one profile's last observed settings."""

    def __init__(self, page: GameProfilesPage, slot: int) -> None:
        self.page = page
        self.window = page.window
        self.service = page.service
        self.slot = slot
        self.dialog = Adw.Dialog(title=profile_name(self.service.names, slot))
        self.dialog.set_content_width(620)
        self.dialog.connect("notify::mapped", self._mapped_changed)
        self._build()

    def _mapped_changed(self, *_args) -> None:
        if not self.dialog.get_mapped() and self.page._preview_dialog is self:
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


class GamesDialog:
    """Searchable local game library and link editor for one profile."""

    def __init__(self, page: GameProfilesPage) -> None:
        self.page = page
        self.window = page.window
        self.service = page.service
        self.store = self.service.store
        self.enrollment_id = self.service.active_id
        self.names = self.service.names
        self.link_mode = bool(self.enrollment_id is not None and self.store.writable)
        self.target_slot = page._effective_target() if self.link_mode else None
        self.links = self.service.links() if self.link_mode else {}
        self._checked: dict[str, bool] = {}
        self._rows: list[dict[str, object]] = []
        self._all_games: tuple[GameRecord, ...] = ()
        self._scanning = False
        self._editor: GameEditorDialog | None = None
        self._scan_available = not (
            os.environ.get("FLATPAK_ID") or Path("/.flatpak-info").is_file()
        )
        self._icon_loader = page._icon_loader_if_needed()
        title = (
            f"Games for {profile_name(self.names, self.target_slot)}"
            if self.link_mode and self.target_slot is not None
            else "Game library"
        )
        self.dialog = Adw.Dialog(title=title)
        self.dialog.set_content_width(600)
        self.dialog.set_content_height(660)
        self.dialog.connect("notify::mapped", self._mapped_changed)
        self._build()
        self._reload_games()
        if not self._scan_available:
            self._set_status(
                "Installed-game scanning is unavailable inside Flatpak. Add games manually."
            )

    # -- construction ------------------------------------------------------
    def _mapped_changed(self, *_args) -> None:
        if not self.dialog.get_mapped() and self.page._games_dialog is self:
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
        self.search.connect("search-changed", lambda *_: self._apply_filter())
        top.append(self.search)
        self.scan_button = Gtk.Button(label="Scan games")
        self.scan_button.add_css_class("pill")
        self.scan_button.connect("clicked", lambda *_: self._scan_games())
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
        self.scroller.set_child(self.listbox)
        content.append(self.scroller)

        self.move_label = self.window._label("", "row-sub", wrap=True)
        self.move_label.set_visible(False)
        content.append(self.move_label)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.add_button = Gtk.Button(label="Add game manually")
        self.add_button.add_css_class("pill")
        self.add_button.connect("clicked", lambda *_: self._open_editor(None))
        footer.append(self.add_button)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        footer.append(spacer)
        self.done_button = Gtk.Button(label="Save" if self.link_mode else "Done")
        self.done_button.add_css_class("suggested-action")
        self.done_button.connect("clicked", lambda *_: self._save())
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
            check = Gtk.CheckButton()
            check.set_active(bool(self._checked.get(game.id)))
            check.set_valign(Gtk.Align.CENTER)
            self.window._set_a11y_label(
                check,
                f"Link {game.title} ({game.source}) to "
                f"{profile_name(self.names, self.target_slot)}",
            )
            if self.store.writable:
                check.connect(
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
            edit.connect("clicked", lambda _button, game_id=game.id: self._open_editor(game_id))
            line.append(edit)
        row.set_child(line)
        self.listbox.append(row)
        self._rows.append({
            "row": row,
            "check": check,
            "game_id": game.id,
            "search": f"{game.title}\n{game.source}".casefold(),
        })

    def _apply_filter(self) -> None:
        if not hasattr(self, "search"):
            return
        query = self.search.get_text().strip().casefold()
        visible = 0
        for record in self._rows:
            show = not query or query in str(record["search"])
            row = record["row"]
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
            self.dialog.close()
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
        self.dialog.close()


class GameEditorDialog:
    """Add a manual game or edit one local game record."""

    def __init__(self, games_dialog: GamesDialog, game: GameRecord | None) -> None:
        self.games_dialog = games_dialog
        self.page = games_dialog.page
        self.window = self.page.window
        self.service = self.page.service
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
        self.dialog = Adw.Dialog(
            title=(
                f"Edit {game.title}" if game is not None else "Add game manually"
            )
        )
        self.dialog.set_content_width(560)
        self.dialog.connect("notify::mapped", self._mapped_changed)
        self._build()

    # -- construction ------------------------------------------------------
    def _mapped_changed(self, *_args) -> None:
        if not self.dialog.get_mapped() and self.games_dialog._editor is self:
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
        self.name_entry.connect("changed", self._title_changed)
        self._set_entry_a11y(self.name_entry, "Game name")
        content.append(self._field("Name", self.name_entry))

        show_context = self.game is None or self.game.manual
        self._context_label: Gtk.Label | None = None
        if show_context:
            context_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self._context_label = self.window._label(
                self._context_display(), "row-sub", wrap=True
            )
            self._context_label.set_hexpand(True)
            choose_context = Gtk.Button(label="Choose file…")
            choose_context.connect("clicked", lambda *_: self._choose_context())
            context_box.append(self._context_label)
            context_box.append(choose_context)
            content.append(self._field(
                "Shortcut, executable or ROM (optional)", context_box
            ))

        icon_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._preview_holder = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self._preview_holder.set_size_request(52, 52)
        icon_row.append(self._preview_holder)
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        choose_icon = Gtk.Button(label="Choose image…")
        choose_icon.connect("clicked", lambda *_: self._choose_icon())
        self.remove_icon_button = Gtk.Button(label="Remove image")
        self.remove_icon_button.connect("clicked", lambda *_: self._remove_icon())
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
            remove.connect("clicked", lambda *_: self._confirm_remove())
            footer.append(remove)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        footer.append(spacer)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.dialog.close())
        footer.append(cancel)
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_: self._save())
        footer.append(save)
        content.append(footer)

    @staticmethod
    def _set_entry_a11y(entry: Gtk.Entry, label: str) -> None:
        entry.update_property([Gtk.AccessibleProperty.LABEL], [label])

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
                self.game.manual and self._context_path != game.context_path
            )
            icon_changed = self._icon_changed
            if not (title_changed or context_changed or icon_changed):
                self.dialog.close()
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
            self.dialog.close()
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
        self.dialog.close()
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
        self.dialog.close()
        self.games_dialog._editor_changed(game_id, removed=True)
