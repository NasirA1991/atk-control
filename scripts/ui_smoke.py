#!/usr/bin/env python3
"""Headless construction and state smoke test for the GTK window."""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import traceback
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import gi

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Persist nothing into the invoking user's real preferences.
_smoke_config = tempfile.mkdtemp(prefix="atk-control-ui-smoke-")
os.environ["XDG_CONFIG_HOME"] = _smoke_config
atexit.register(shutil.rmtree, _smoke_config, ignore_errors=True)

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from atk_control import config, session_recovery  # noqa: E402
from atk_control.game_detection import (  # noqa: E402
    TITLE_WATCHING,
    TitleDetectionController,
    TitleDetectionRule,
    TitleLink,
    TitleObservation,
)
from atk_control.game_profiles import (  # noqa: E402
    GameCandidate,
    GameProfileService,
    GameProfileStore,
    profile_name,
)
from atk_control.game_session import AutoRule, GameSessionManager  # noqa: E402
from atk_control.ui import MainWindow, TrayStyleChooser  # noqa: E402
from atk_control.worker import DemoWorker  # noqa: E402


def walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from walk(child)
        child = child.get_next_sibling()


def check(window: MainWindow) -> None:
    pages = {page.get_name() for page in window.stack.get_pages()}
    assert {"overview", "device", "preferences", "empty"} <= pages, pages
    assert window.tray_style_name.get_text() == dict(config.TRAY_STYLES)[window._tray_style]
    assert window.tray_style_preview.get_paintable().get_width() == 32
    assert not hasattr(window, "style_buttons")
    assert not hasattr(window, "tray_preview_dropdown")
    assert not hasattr(window, "tray_panel_dropdown")
    labels = [
        widget.get_css_classes()
        for widget in walk(window)
        if isinstance(widget, Gtk.Label)
    ]
    assert any("page-sub" in classes for classes in labels)

    assert window.stack.get_visible_child_name() == "preferences"
    window.on_link(False, "No test mouse")
    assert window.stack.get_visible_child_name() == "preferences"
    assert window.nav_buttons["preferences"].get_sensitive()
    assert window.nav_buttons["overview"].get_sensitive()
    assert not window.nav_buttons["buttons"].get_sensitive()

    window._select_page("overview")
    assert window.stack.get_visible_child_name() == "empty"
    assert window.empty_page.get_icon_name() == "input-mouse"
    window._select_page("preferences")
    assert window.stack.get_visible_child_name() == "preferences"

    state = DemoWorker(lambda *_: None, lambda *_: None)._demo_state()
    window.on_link(True, None)
    window.on_state(state, set(), None)
    assert window.stack.get_visible_child_name() == "preferences"
    assert all(button.get_sensitive() for button in window.nav_buttons.values())

    # Sync follows the profile on first load. Toggling alone never writes.
    sync = window.sync_dpi_check
    row = window.dpi_rows[0]
    assert sync.get_active() and sync.get_sensitive()
    assert not row["y"].get_sensitive()
    with patch.object(window, "_submit_edit") as submit:
        row["x"].set_value(900)
        assert window._dpi_row_values(0) == (900, 900)
        window._send_dpi(0)
        submit.assert_called_once()
        assert submit.call_args.args == ("stage_dpi", 0, 900, 900)
        split = replace(state, profile=3, stages=[(900, 800), *state.stages[1:]])
        window.on_state(split, set(), None)
        assert not sync.get_active() and row["y"].get_sensitive()
        sync.set_active(True)
        assert not row["y"].get_sensitive()
        assert not window._dpi_pending
        submit.assert_called_once()
    window.on_state(state, set(), None)

    extras = replace(state, cid=1, mid=62, model_name="ATK F1 V3 Ultimate+",
                     sensor="PAW3955", wheel_guard_ms=30, dpi_toggle_enabled=False,
                     supports_lighting=False, motion_sync=None, dpi_y=800)
    window.on_state(extras, set(), None)
    assert window.feature_rows["Wheel guard"][1].get_text() == "30 ms"
    assert window.feature_rows["DPI toggle"][1].get_text() == "Off"
    assert window.feature_rows["DPI lighting"][1].get_text() == "Unavailable"
    assert window.device_values["Model"].get_text() == extras.connected_name
    assert window.device_values["Connection"].get_text() == extras.link_label
    assert window.feature_rows["Sensor rotation"][0].get_visible()
    for controller in window.angle_scale.observe_controllers():
        if isinstance(controller, Gtk.EventControllerScroll):
            assert controller.get_propagation_phase() == Gtk.PropagationPhase.NONE
    window.on_state(replace(extras, polling_rate=1000, polling_observed=False), set(), None)
    assert "Not reported" in window.feature_rows["Polling rate"][1].get_text()
    window.on_state(replace(extras, polling_rate=1000, polling_observed=True), set(), None)
    assert "1,000 Hz" in window.feature_rows["Polling rate"][1].get_text()
    assert "8K LINK" != window.header_status.get_text()
    assert window.extras_note.get_visible()
    assert not window.dash_motion_row.get_visible()
    assert window.metric_values["dpi"].get_text() == "1,600 × 800"
    window.on_state(replace(extras, wheel_guard_ms=0), set(), None)
    assert window.feature_rows["Wheel guard"][1].get_text() == "Off"
    window.on_state(state, set(), None)
    assert not window.feature_rows["Wheel guard"][0].get_visible()
    assert not window.extras_note.get_visible()
    assert window.dash_motion_row.get_visible()
    assert window.add_stage_button.get_tooltip_text() == "Copy the last stage"
    window._select_page("performance")
    assert window.range_card.get_visible()
    assert window.range_switch.get_sensitive()
    assert not window.range_switch.get_active()

    limited = replace(state, feature_reasons={"polling": "receiver limit"}, feature_access={"polling": "read-only", "motion_sync": "writable",
                                             "xy_dpi": "read-only", "dpi": "writable"})
    window.on_state(limited, set(), None)
    assert not window.rate_box.get_sensitive()
    assert window.polling_lock.get_visible() and "receiver limit" in window.polling_lock.get_text()
    assert window.dash_motion.get_sensitive()
    assert sync.get_active() and not sync.get_sensitive()
    assert not window.dpi_rows[0]["y"].get_sensitive()
    assert "X and Y move together" in window.dpi_active_note.get_text()
    locked = replace(limited, feature_access={"angle": "read-only", "lighting": "read-only"},
                     feature_reasons={"angle": "firmware minimum", "lighting": "model restriction"})
    window.on_state(locked, set(), None)
    assert window.angle_lock.get_visible() and "firmware minimum" in window.angle_lock.get_text()
    assert window.lighting_lock.get_visible() and not window.lighting_card.get_sensitive()
    window.on_state(state, set(), None)
    assert not window.angle_lock.get_visible() and not window.lighting_lock.get_visible()
    window.on_state(replace(limited, feature_access={"polling": "writable"}), set(), None)
    assert window.rate_box.get_sensitive()
    assert not window.polling_lock.get_visible()
    assert not window.dash_motion.get_sensitive()
    catalog = replace(limited, telemetry_only=True, read_only=True, support="recognised",
                      fast_trigger=(True, False), wheel_guard_ms=100)
    window.on_state(catalog, set(), None)
    assert "Read-only" in window.hero_sub.get_text()
    assert window.feature_rows["Fast trigger"][1].get_text() == "Left on · Right off"
    assert not window.nav_buttons["dpi"].get_sensitive()
    window.on_state(state, set(), None)

    for switch in (window.dpi_notifications, window.profile_notifications):
        assert not switch.get_active()
        switch.set_active(True)
        assert switch.get_active()
        switch.set_active(False)
    selected_style = window._tray_style
    window.set_tray_style("bars")
    assert window.tray_style_name.get_text() == "Signal bars"
    assert window.tray_style_preview.get_paintable().get_width() == 32
    window.set_tray_style(selected_style)

    # Appearance is separate from style selection and reverts on a failed save.
    persisted = config.load()
    before_mode = window.tray_color_dropdown.get_selected()
    with patch("atk_control.ui.config.save", return_value=False):
        window.tray_color_dropdown.set_selected(
            (before_mode + 1) % len(config.TRAY_COLOR_MODES)
        )
    assert window.tray_color_dropdown.get_selected() == before_mode
    assert config.load() == persisted
    light = list(dict(config.TRAY_COLOR_MODES)).index("light")
    window.tray_color_dropdown.set_selected(light)
    assert window._tray_color_mode == "light"
    assert window.tray_style_preview.has_css_class("tray-sample-light")
    window.tray_color_dropdown.set_selected(list(dict(config.TRAY_COLOR_MODES)).index("dark"))
    assert window.tray_style_preview.has_css_class("tray-sample-dark")
    assert not window.tray_style_preview.has_css_class("tray-sample-light")
    assert window.tray_status_row.get_sensitive()
    window.tray_status_switch.set_active(False)
    assert not window._tray_status_colors
    window.tray_status_switch.set_active(True)
    window.tray_color_dropdown.set_selected(
        list(dict(config.TRAY_COLOR_MODES)).index("color")
    )
    assert not window.tray_status_row.get_sensitive()
    assert window.tray_style_preview.has_css_class("tray-sample-light")
    assert not window.tray_style_preview.has_css_class("tray-sample-dark")

    fine = replace(state, protocol="v1", cid=1, mid=3, sensor="PAW3950Ultra",
                   lod_code=6, lod_mm=1.2, feature_access={**state.feature_access, "lift_off": "writable"})
    with patch.object(window.worker, "submit") as submit:
        window.on_state(fine, set(), None)
        dropdown = window._lod_dropdown
        assert dropdown.get_selected() == 5
        assert dropdown.get_model().get_n_items() == 11
        submit.assert_not_called()
        dropdown.set_selected(10)
        submit.assert_called_once_with("lift_off", 11, guard=window._request_guard())
        submit.reset_mock()
        window.on_state(replace(fine, lod_code=12, lod_mm=None), set(), None)
        assert not dropdown.get_visible()
        assert window.lod_note.get_visible()
        window.on_state(fine, set(), None)
        assert dropdown.get_visible() and dropdown.get_selected() == 5
        window.on_state(state, set(), None)
        assert window._lod_dropdown is None
        submit.assert_not_called()

    experimental = replace(state, support="experimental", protocol="v1",
                            read_only=False, telemetry_only=False)
    window.on_state(experimental, set(), None)
    assert window.notice.get_reveal_child()
    assert "Experimental support" in window.notice_label.get_text()
    assert "0xFF05" not in window.notice_label.get_text()
    verified = replace(state, support="verified", protocol="v2")
    window.on_state(verified, set(), None)
    assert not window.notice.get_reveal_child()
    assert window.hero_sub.get_text() == "Verified model"
    assert "0xFF05" not in window.notice_label.get_text()
    telemetry = replace(state, support="experimental", protocol="v2",
                        read_only=True, telemetry_only=True)
    window.on_state(telemetry, set(), None)
    assert not window.quick_card.get_visible()
    assert not window.metrics.get_visible()
    assert not window.profile_card.get_visible()
    assert not any(row.get_visible() for row, _ in window.feature_rows.values())
    assert "Battery-only support" in window.notice_label.get_text()
    assert "settings are not available yet" in window.notice_label.get_text()
    assert "0xFF05" not in window.notice_label.get_text()
    recognised = replace(state, support="recognised", experimental=True,
                         read_only=True, telemetry_only=False, protocol="v1")
    window.on_state(recognised, set(), None)
    assert "recognized, but its settings are not verified yet" in window.notice_label.get_text()
    unknown = replace(state, support="unknown", experimental=False,
                      read_only=True, telemetry_only=False, protocol="v1")
    window.on_state(unknown, set(), None)
    assert "not in the supported model database" in window.notice_label.get_text()
    window.on_state(state, set(), None)

    low_battery = window.low_battery_notifications.get_active()
    with patch("atk_control.ui.config.save", return_value=False):
        window.low_battery_notifications.set_active(not low_battery)
    assert window.low_battery_notifications.get_active() == low_battery

    start_minimized = window.start_minimized.get_active()
    with patch("atk_control.ui.config.save", return_value=False):
        window.start_minimized.set_active(not start_minimized)
    assert window.start_minimized.get_active() == start_minimized

    persisted_threshold = config.load()["low_battery_threshold"]
    window._loading = True
    window.low_battery_threshold.set_value(
        50 if persisted_threshold != 50 else 5
    )
    window._loading = False
    with patch("atk_control.ui.config.save", return_value=False):
        window._low_battery_threshold_changed(window.low_battery_threshold)
    assert window.low_battery_threshold.get_value() == persisted_threshold

    window._select_page("buttons")
    window.on_link(False, "No test mouse")
    assert window.stack.get_visible_child_name() == "empty"
    locked = replace(state, read_only=True)
    window.on_link(True, None)
    window.on_state(locked, set(), None)
    assert window.stack.get_visible_child_name() == "overview"
    assert window._last_page == "buttons"
    assert window.nav_buttons["preferences"].get_sensitive()
    assert not window.metric_buttons["dpi"].get_sensitive()
    assert not window.dash_motion.get_sensitive()
    assert all(not button.get_sensitive() for button in window.profile_buttons)
    window.on_link(False, "No test mouse")
    window.on_link(True, None)
    window.on_state(state, set(), None)
    assert window.stack.get_visible_child_name() == "buttons"

    persisted = config.load()
    window._loading = True
    window.live_refresh.set_value(7)
    window.full_refresh.set_value(70)
    window._loading = False
    with patch("atk_control.ui.config.save", return_value=False):
        window._refresh_intervals_changed(window.live_refresh)
    assert window.live_refresh.get_value() == persisted["live_refresh_seconds"]
    assert window.full_refresh.get_value() == persisted["full_refresh_seconds"]

    assert not window.tray_style_preview.has_css_class("tray-sample-dark")
    window.open_tray_chooser()
    chooser = window._tray_chooser
    assert chooser is not None
    assert len(chooser.choices) == len(config.TRAY_STYLES)
    assert len(chooser.pictures) == len(config.TRAY_STYLES)
    assert all(picture.get_paintable().get_width() == 32 for picture in chooser.pictures)
    assert all(picture.has_css_class("tray-sample-light") for picture in chooser.pictures)
    assert chooser.flow.get_selection_mode() == Gtk.SelectionMode.SINGLE
    assert chooser.flow.get_activate_on_single_click()
    assert all(child.get_focusable() for child in chooser.choices.values())
    assert sum(marker.get_visible() for marker in chooser.markers.values()) == 1

    calls = []
    keyboard = TrayStyleChooser(
        window._tray_style,
        window._tray_color_mode,
        window._tray_status_colors,
        calls.append,
    )
    keyboard.close = lambda: None
    target = "bars" if window._tray_style != "bars" else "hex"
    keyboard.flow.select_child(keyboard.choices[target])
    assert keyboard.markers[target].get_visible()
    assert sum(marker.get_visible() for marker in keyboard.markers.values()) == 1
    assert keyboard._on_key(None, Gdk.KEY_Escape, 0, 0)
    assert calls == []
    keyboard.flow.select_child(keyboard.choices[target])
    with patch.object(keyboard, "get_focus", return_value=window.tray_change_button):
        assert not keyboard._on_key(None, Gdk.KEY_Return, 0, 0)
    with patch.object(keyboard, "get_focus", return_value=keyboard.choices[target]):
        assert keyboard._on_key(None, Gdk.KEY_Return, 0, 0)
    assert calls == [target]
    chooser.close()


def check_game_profiles(application: Adw.Application) -> None:
    """Exercise local names, links, previews and the session controller."""
    flatpak = bool(os.environ.get("FLATPAK_ID"))
    worker = DemoWorker(lambda *_: None, lambda *_: None)
    service = GameProfileService(GameProfileStore.load())
    service.observe(worker.state, worker.device_info, generation=worker.generation)
    assert service.active_id is not None
    assert service.save_names(
        ("Everyday", "Competitive", "Adventure", "Creative")
    )
    first = service.add_manual_game("Amber Summit", context_path="/tmp/amber")
    second = service.add_manual_game("Deep Blue")
    assert first and second
    assert service.set_target_slot(1)
    assert service.set_game_links(1, [first, second])
    assert service.merge_scan(
        [
            GameCandidate(
                id="steam:smoke:730",
                title="Counter-Strike 2",
                source="Steam",
                provider="steam",
                provider_id="730",
                context="smoke",
            )
        ]
    )
    assert service.set_game_links(3, ["steam:smoke:730"])
    if not flatpak:
        assert service.set_detection_enabled(True, consent=True)
    assert service.capture_snapshot(
        replace(worker.state, profile=1, dpi=800, polling_rate=1000)
    )

    window = MainWindow(
        worker,
        initial_page="game_profiles",
        profile_service=service,
    )
    application.add_window(window)
    window.on_link(True, None)
    window.on_state(worker.state, set(), caps=worker.capabilities)
    window.on_profiles_changed()
    window._select_page("device")
    names = [entry.get_text() for entry in window.profile_name_entries]
    offline_page = window.game_profiles_page
    original_active = service.active_id
    assert offline_page is not None and original_active is not None
    with patch.object(worker, "waiting_for_mouse", True, create=True):
        service.disconnect()
        window.on_link(False, "Mouse asleep")
        window.on_profiles_changed()
        assert window.stack.get_visible_child_name() == "device"
        assert window.profile_card.get_visible() and not window.profile_card.is_sensitive()
        assert names == [entry.get_text() for entry in window.profile_name_entries]
        assert window._state is None and window.notice.get_reveal_child()
        assert offline_page.hero.get_visible()
        assert "Move the mouse" in offline_page.active_slot.get_text()
        assert not offline_page.session_card.get_visible()
        assert all(not b.get_sensitive() and not b.has_css_class("game-selected")
                   for b, _, _ in offline_page.slots)
        assert offline_page.offline_actions.get_visible()
        assert offline_page._management_id() == original_active
        assert offline_page.library._rows[first].get_selected() == 1
        window._show_last_settings(False)
        window.on_link(False, "Receiver waiting at startup")
        assert window.header_status.get_text() == "WAITING"
        assert window.sidebar_device.get_text() == "RECEIVER CONNECTED"
        assert offline_page.hero.get_visible()
        window._show_last_settings(True)
    offline_page.library._rows[first].set_selected(2)
    assert service.store.links(original_active) == {first: 2, second: 1, "steam:smoke:730": 3}
    assert offline_page.library._rows[first].get_selected_item().get_string() == "2 · Competitive"
    offline_page.library._rows[first].set_selected(1)
    window.on_link(True, None)
    assert not window.profile_card.is_sensitive()
    service.observe(worker.state, worker.device_info, generation=worker.generation)
    window.on_state(worker.state, set(), caps=worker.capabilities)
    assert window.profile_card.is_sensitive() and window.profile_card.get_visible()
    window.on_profiles_changed()
    assert not offline_page.offline_actions.get_visible()
    window._select_page("game_profiles")
    manager = GameSessionManager(
        worker=worker,
        rule_provider=lambda: AutoRule(
            service.active_id, False, service.target_slot() or 1
        ),
        on_change=window.on_game_session_changed,
        dispatcher=lambda callback: callback(),
        slot_label=lambda slot: profile_name(service.names, slot),
    )
    window.game_session = manager
    manager.on_link(True)
    manager.on_state(worker.state)
    manager.refresh_rule()
    window.on_game_session_changed(manager.view)

    class _DetectionObserver:
        source_label = "steam-log"

        def __init__(self, callback):
            self.callback = callback
            self.running = False

        def start(self):
            self.running = True

        def stop(self):
            self.running = False

        def emit(self, observation):
            self.callback(observation)

    observers = []

    def observer_factory(callback, _wanted):
        observer = _DetectionObserver(callback)
        observers.append(observer)
        return observer

    controller = None
    if not flatpak:
        controller = TitleDetectionController(
            rule_provider=lambda: TitleDetectionRule(
                enabled=service.detection_enabled(),
                enrollment_id=service.active_id,
                links=tuple(
                    TitleLink(provider, provider_id, title, slot)
                    for provider, provider_id, title, slot in service.detection_links()
                ),
            ),
            on_change=window.on_game_detection_changed,
            observer_factories=(observer_factory,),
        )
        window.game_detection = controller
        controller.set_link(True)
        controller.refresh_rule()
        assert observers and observers[0].running
    try:
        page = window.game_profiles_page
        if flatpak:
            assert not service.launch_mode()
            assert not page.launch_mode.get_sensitive()
            assert "unavailable inside Flatpak" in page.detection_subtitle.get_text()
            assert not page.detection_card.get_visible()
        else:
            observers[0].emit(TitleObservation(TITLE_WATCHING, frozenset()))
            assert not page.detection_card.get_visible()
            observers[0].emit(TitleObservation(TITLE_WATCHING, frozenset({"730"})))
        assert page.slots[1][1].get_text() == "2 · Competitive"
        assert page.slots[0][1].get_text() == "1 · Everyday"
        assert page.library._rows[first].get_selected() == 1
        if not flatpak:
            hint, source = page.library._file_hints[second]
            assert "Choose a game file" in hint.get_text()
            page.library._rows[second].set_selected(0)
            assert hint.get_text() == source
            with patch.object(page, "offer_detection"):
                page.library._rows[second].set_selected(1)
            assert "Choose a game file" in hint.get_text()
        assert page.library.launcher.get_visible()
        profile_filter = page.library.profile_filter
        with patch.object(worker, "submit") as submit:
            profile_filter.set_selected(3)
            assert profile_filter.get_selected_item().get_string() == "3 · Adventure"
            assert list(page.library._rows) == ["steam:smoke:730"]
            page.library.launcher.set_selected(1)
            profile_filter.set_selected(1)
            assert not page.library._rows
            assert page.library.empty_label.get_text() == "No matching games."
            page.library.launcher.set_selected(0)
            assert set(page.library._rows) == {first, second}
            page.library.search.set_text("amber")
            page.library._search_changed()
            assert list(page.library._rows) == [first]
            page.library.search.set_text("")
            page.library._search_changed()
            profile_filter.set_selected(0)
            submit.assert_not_called()
        page.library.launcher.set_selected(1)
        assert list(page.library._rows) == ["steam:smoke:730"]
        page.library.search.set_text("amber")
        page.library._search_changed()
        assert not page.library._rows
        page.library.search.set_text("")
        page.library._search_changed()
        page.library.launcher.set_selected(0)
        assert len(page.library._rows) == 3
        assert page.library.launcher.get_selected() == 0
        page.profiles.set_expanded(True)
        assert len(page._profile_rows) == 4
        page.profiles.set_expanded(False)
        with patch.object(worker, "submit") as submit:
            window._pick_profile(worker.state.profile)
            submit.assert_not_called()
            assert page.slots[0][0].get_sensitive()
            page.slots[0][0].emit("clicked")
            submit.assert_called_once_with("profile", 1, guard=window._request_guard())
        previous_names = service.names
        assert service.save_names(("", "", "", ""))
        page.refresh()
        with patch.object(page, "offer_detection"):
            page.library._rows[first].set_selected(3)
            assert service.links()[first] == 3
            assert page.library._rows[first].get_selected_item().get_string() == "Profile 3"
            page._open_preview(3)
            preview = page._preview_dialog
            preview.name_entry.set_text("Strategy")
            preview._save_name()
            assert service.names[2] == "Strategy" and service.links()[first] == 3
            page.library._rows[first].set_selected(1)
        assert service.save_names(previous_names)
        page.refresh()
        with patch.object(page, "offer_detection"):
            page.library._rows[first].set_selected(4)
            assert service.links()[first] == 4 and service.links()[second] == 1
            page.library._rows[first].set_selected(0)
            assert first not in service.links()
            page.library._rows[first].set_selected(1)
        page.library.search.set_text("amber")
        page.library._search_changed()
        assert list(page.library._rows) == [first]
        page.library.search.set_text("")
        page.library._search_changed()
        assert page.session_pill.get_text() == ("OFF" if flatpak else "IDLE")
        assert not page.session_status_row.get_visible()
        assert page.options.get_label() == "Profile options"
        assert page.gamemode_options.get_visible()
        assert page.default_row.get_visible() == (not flatpak)
        assert page.hero.get_visible()
        assert page.active_slot.get_text()
        assert page.gamemode_options.is_ancestor(page.options.get_child())
        assert page.auto_switch.get_active() is False
        assert page.auto_switch.get_sensitive()
        assert page.start_button.get_visible()
        assert page.start_button.get_sensitive()
        assert not page.end_button.get_visible()
        if not flatpak:
            assert service.launch_mode()
            assert page.launch_mode.get_sensitive()
            assert "Steam only" in page.detection_subtitle.get_text()
            assert page.detection_card.get_visible()
            assert page.detected_title.get_text() == "Counter-Strike 2 is running"
            assert page.detected_icon.get_visible()
            assert page.detected_action.get_label() == "Use Adventure"
            assert "Start a temporary session" in page.detected_detail.get_text()
            assert page._detected_target == 3
            # The manual action keeps one stable label; the suggestion card
            # owns the contextual "Use <profile>" wording.
            assert page.start_button.get_label() == "Start gaming session"
            with patch.object(service, "target_slot", return_value=3):
                page.refresh()
                assert not page.start_button.get_visible()
                assert page.session_card.get_visible() and not page.session_actions.get_visible()
                assert page.detected_action.get_visible()
            page.refresh()
            assert page.start_button.get_visible()

            # An earlier consent dialog must not enable a replacement mouse.
            class OldConsent:
                def choose_finish(self, result):
                    return "allow"

            old = OldConsent()
            page._detection_consent_dialog = old
            with patch.object(service, "set_launch_mode") as enable:
                page._detection_consent_response(old, None, "previous-enrollment")
                enable.assert_not_called()

            assert page.include_files.get_visible()
            assert page.gamemode_options.get_visible()
            page._detected_action_clicked()
            assert manager.view.phase == "active"
            assert manager.view.target == 3
            window.on_state(worker.state, set(), caps=worker.capabilities)
            window.on_game_session_changed(manager.view)
            assert manager.end_session()
            window.on_state(worker.state, set(), caps=worker.capabilities)

        if not flatpak:
            page.mode_buttons[0].emit("clicked")
            assert service.launch_mode() == 0
            with patch.object(page, "_ask_detection_consent") as ask:
                page.mode_buttons[1].emit("clicked")
                ask.assert_called_once_with(1)
                assert service.launch_mode() == 0
            assert service.set_launch_mode(1, consent=True)
            controller.refresh_rule()
            with (
                patch.object(page._hints, "_observe"),
                patch.object(page._hints.portal, "start"),
                patch.object(page.scroller, "get_mapped", return_value=True),
            ):
                page.refresh()
                assert page._hints.pending is not None
                page._hints.sources.add("game-performance")
                observers[-1].emit(TitleObservation(TITLE_WATCHING, frozenset()))
                page.refresh()
                assert page.session_pill.get_text() == "SUGGESTION"
                assert "game-performance" not in page.session_detail.get_text()
                assert page.start_button.get_label() == "Start gaming session"
                assert manager.view.phase == "idle"
                observers[-1].emit(TitleObservation(TITLE_WATCHING, frozenset({"730"})))
                assert page.detected_action.get_label() == "Use Adventure"
                assert page.session_pill.get_text() != "SUGGESTION"
                assert manager.view.phase == "idle"
            page.mode_buttons[0].emit("clicked")
            assert not page._hints.sources
        for pending_view in (
            replace(manager.view, auto_start_scheduled=True),
            replace(manager.view, phase="ending", source="recovery", pending="restore",
                    baseline=1, target=2),
        ):
            with patch.object(page, "_session_view", return_value=pending_view):
                page.refresh()
                assert not page.target_dropdown.get_sensitive()
                with patch.object(service, "set_target_slot") as save_target:
                    page.target_dropdown.set_selected(3)
                    save_target.assert_not_called()
        page.refresh()
        assert page.target_dropdown.get_sensitive()
        assert manager.manual_start()
        window.on_state(worker.state, set(), caps=worker.capabilities)
        assert manager.view.phase == "active"
        assert page.end_button.get_visible()
        assert page.end_button.get_sensitive()
        assert not page.start_button.get_visible()
        assert not page.target_dropdown.get_sensitive()
        assert page.keep_button.get_visible()
        assert page.session_pill.get_text() == "ACTIVE"
        assert not page.session_target.get_visible()
        assert not page.gamemode_options.get_visible()
        assert page.end_button.get_label() == "End and restore Slot 2"
        assert page.origin.get_text() == "Started from Slot 2 · Competitive"
        assert page.slots[1][1].get_text() == "2 · Competitive"
        assert page.slots[0][1].get_text() == "1 · Everyday"
        with patch.object(service, "target_slot", return_value=None):
            assert page._effective_target() == manager.view.target

        assert manager.end_session()
        window.on_state(worker.state, set(), caps=worker.capabilities)
        assert manager.view.phase == "idle"
        assert page.start_button.get_visible()
        assert not page.end_button.get_visible()

        for index in range(13):
            assert service.add_manual_game(f"Extra {index}")
        page.refresh()
        assert page.library.model.get_n_items() == 16
        assert page.library.listbox.get_model().get_n_items() == 16
        assert page.library.viewport.get_visible()
        page.library.launcher.set_selected(1)
        assert service.merge_scan([
            GameCandidate("desktop:smoke:hero", "One game", "Heroic", "desktop", "hero",
                          storefront="Epic Games Store")
        ])
        page.library.refresh()
        assert page.library._selected_source() == "Steam"
        # Switching filters that display the same game must preserve the
        # dropdown, its signal connection and the saved selection.
        hero_row = None
        for source in ("Heroic", "Epic Games Store"):
            page.library.launcher.set_selected(page.library._sources.index(source) + 1)
            assert list(page.library._rows) == ["desktop:smoke:hero"]
            if source == "Heroic":
                hero_row = page.library._rows["desktop:smoke:hero"]
                hero_row.set_selected(2)
            else:
                assert page.library._rows["desktop:smoke:hero"] is hero_row
            assert page.library._rows["desktop:smoke:hero"].get_selected() == 2
        page.library.launcher.set_selected(0)

        assert session_recovery.write_record(
            session_id="smoke-recovery",
            enrollment_id=service.active_id,
            source="gamemode",
            baseline=1,
            target=2,
            generation=worker.generation,
        )
        manager.refresh_recovery()
        window.on_game_session_changed(manager.view)
        assert manager.view.phase == "review"
        assert page.recovery_card.get_visible()
        assert not page.start_button.get_sensitive()
        assert manager.dismiss_recovery()
        window.on_game_session_changed(manager.view)
        assert not page.recovery_card.get_visible()
        if controller is not None:
            controller.close()

        window._refresh_profile_controls()
        assert not window.profile_identity_box.get_visible()
        assert window.profile_name_editor.get_visible()
        # A new weak identity can be saved, then confirmed on reconnection,
        # entirely from Game Profiles without naming a single slot.
        weak = replace(worker.state, mid=250, rf_id="", via_receiver=True)
        service.observe(weak, worker.device_info, generation=worker.generation + 1)
        page.refresh()
        window._refresh_profile_controls()
        assert not page.mouse_actions.get_visible() and page.new_mouse.get_visible()
        assert page.new_mouse.get_label() == "Set up profiles"
        assert not page.setup_dialog
        assert not window.profile_name_editor.get_visible()
        with patch.object(worker, "submit") as submit:
            page.new_mouse.emit("clicked")
            saved = service.active_id
            assert saved and not page.mouse_actions.get_visible()
            service.observe(weak, worker.device_info, generation=worker.generation + 2)
            page.refresh()
            assert service.active_id is None and page.mouse_actions.get_visible()
            assert not page.library.widget.get_visible()
            page.choose_setup.emit("clicked")
            window._refresh_profile_controls()
            assert page.setup_dialog and not page.use_mouse.get_sensitive()
            assert page.use_mouse.get_label() == "Use for this connection"
            page.setup_checks[saved].set_active(True)
            page._populate_setups()
            assert page.setup_checks[saved].get_active()
            assert page.use_mouse.get_sensitive()
            page.use_mouse.emit("clicked")
            assert service.active_id == saved
            assert service.names == ("Profile 1", "Profile 2", "Profile 3", "Profile 4")
            assert not page.start_button.get_sensitive()
            assert service.assign_game(first, 3, saved)
            service.observe(weak, worker.device_info, generation=worker.generation + 3)
            window._refresh_profile_controls()
            page.refresh()
            assert page.mouse_actions.get_visible()
            assert service.create_new() != saved
            service.observe(weak, worker.device_info, generation=worker.generation + 4)
            window._refresh_profile_controls()
            window.setup_button.emit("clicked")
            assert window.stack.get_visible_child_name() == "game_profiles"
            page.refresh()
            page.choose_setup.emit("clicked")
            assert page.setup_dialog and not page.use_mouse.get_sensitive()
            page.setup_checks[saved].set_active(True)
            assert service.game(first).title in page.setup_checks[saved].get_child().get_last_child().get_text()
            page.use_mouse.emit("clicked")
            page.refresh()
            window._refresh_profile_controls()
            assert service.active_id == saved and window.profile_name_editor.get_visible()
            assert page.change_setup.get_visible()
            page.change_setup.emit("clicked")
            assert page.setup_dialog and not page.use_mouse.get_sensitive()
            page.setup_dialog.close()
            assert service.active_id == saved
            if not flatpak:
                page.default_choice.set_selected(2)
                assert page._default_dialog and service.store.game_default(saved) is None
                page._default_dialog.emit("response", "cancel")
                assert service.store.game_default(saved) is None
                page.default_choice.set_selected(2)
                page._default_dialog.emit("response", "apply")
                assert service.store.game_default(saved) == 2
                assert service.links() == {first: 3}
                with patch.object(page, "offer_detection"):
                    page.library._rows[second].set_selected(5)
                    assert service.links()[second] == 2
                    profile_filter.set_selected(2)
                    assert list(page.library._rows) == [second]
                    page.library._rows[second].set_selected(0)
                    assert second not in service.links()
                    assert not page.library._rows
                    profile_filter.set_selected(5)
                    assert second in page.library._rows and first not in page.library._rows
            assert not page.mouse_actions.get_visible() and not window.profile_identity_box.get_visible()
            submit.assert_not_called()
    finally:
        manager.close()
        window.destroy()


def main() -> int:
    worker = DemoWorker(lambda *_: None, lambda *_: None)
    # The sandbox permits the packaged app ID only. A test window needs no
    # well-known bus name and must never activate an existing app instance.
    app = Adw.Application(
        application_id="io.github.atkcontrol.UiSmoke",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )
    failures: list[BaseException] = []
    completed = False

    def activate(application: Adw.Application) -> None:
        nonlocal completed
        window = None
        try:
            window = MainWindow(worker, initial_page="preferences")
            application.add_window(window)
            window.realize()
            style = Adw.StyleManager.get_for_display(window.get_display())
            original = style.get_color_scheme()
            try:
                style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
                assert window.has_css_class("soft-light") == (not style.get_high_contrast())
                style.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
                assert not window.has_css_class("soft-light")
            finally:
                style.set_color_scheme(original)
            check(window)
            check_game_profiles(application)
            if os.environ.get("FLATPAK_ID"):
                assert not window.autostart.get_sensitive()
                assert Path(config.__file__).is_relative_to("/app/share/atk-control")
                completed = True
                return
            action = Gio.SimpleAction.new_stateful(
                "autostart", None, GLib.Variant.new_boolean(False)
            )
            application.add_action(action)
            with patch("atk_control.ui.config.set_autostart", return_value=True):
                window.autostart.set_active(not window.autostart.get_active())
            assert action.get_state().get_boolean() == window.autostart.get_active()
            persisted = window.autostart.get_active()
            with patch("atk_control.ui.config.set_autostart", return_value=False):
                window.autostart.set_active(not persisted)
            assert window.autostart.get_active() == persisted
            completed = True
        except Exception as exc:
            failures.append(exc)
            traceback.print_exc()
        finally:
            if window is not None:
                window.destroy()
            GLib.idle_add(application.quit)

    app.connect("activate", activate)
    result = app.run([])
    if failures:
        raise failures[0]
    if not completed:
        raise RuntimeError("GTK activation did not run both the construction and state checks")
    return result


if __name__ == "__main__":
    sys.exit(main())
