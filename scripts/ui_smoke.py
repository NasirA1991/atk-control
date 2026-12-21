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

from atk_control import capabilities, config, devices  # noqa: E402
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
    assert not any("page-sub" in classes or "card-sub" in classes for classes in labels)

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

    extras = replace(state, cid=1, mid=62, model_name="ATK F1 V3 Ultimate+",
                     sensor="PAW3955", wheel_guard_ms=30, dpi_toggle_enabled=False,
                     supports_lighting=False, motion_sync=None, dpi_y=800)
    window.on_state(extras, set(), None)
    assert window.feature_rows["Wheel guard"][1].get_text() == "30 ms"
    assert window.feature_rows["DPI toggle"][1].get_text() == "Off"
    assert window.feature_rows["DPI lighting"][1].get_text() == "Unavailable"
    assert window.extras_note.get_visible()
    assert not window.dash_motion_row.get_visible()
    assert window.metric_values["dpi"].get_text() == "1,600 × 800"
    window.on_state(replace(extras, wheel_guard_ms=0), set(), None)
    assert window.feature_rows["Wheel guard"][1].get_text() == "Off"
    window.on_state(state, set(), None)
    assert not window.feature_rows["Wheel guard"][0].get_visible()
    assert not window.extras_note.get_visible()
    assert window.dash_motion_row.get_visible()

    limited = replace(state, feature_access={"polling": "read-only", "motion_sync": "writable",
                                             "xy_dpi": "read-only", "dpi": "writable"})
    window.on_state(limited, set(), None)
    assert not window.rate_box.get_sensitive()
    assert window.dash_motion.get_sensitive()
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
    assert not window.dash_motion.get_sensitive()
    catalog = replace(limited, telemetry_only=True, read_only=True, support="recognised",
                      fast_trigger=(True, False), wheel_guard_ms=100)
    window.on_state(catalog, set(), None)
    assert "Read-only" in window.hero_sub.get_text()
    assert window.feature_rows["Fast trigger"][1].get_text() == "Left on · Right off"
    assert not window.nav_buttons["dpi"].get_sensitive()
    window.on_state(state, set(), None)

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

    experimental = replace(state, support="experimental", protocol="v1",
                            read_only=False, telemetry_only=False)
    window.on_state(experimental, set(), None)
    assert window.notice.get_reveal_child()
    assert "Experimental support" in window.notice_label.get_text()
    assert "0xFF05" not in window.notice_label.get_text()
    x1 = replace(experimental, cid=2, mid=77, vendor_id=0x373B, product_id=0x10C9,
                 via_receiver=True, receiver_online=True, firmware="1.26", profile=1,
                 stages=[(850, 850)], active_stage=0, dpi=850, dpi_y=850,
                 stages_observed=True, polling_rate=1000, polling_observed=True)
    model = devices.MODEL_BY_CIDMID[2, 77]
    capabilities.identify(x1, model)
    capabilities.resolve(x1, model, devices.receiver_for(0x10C9, ""))
    window.on_state(x1, set(), None)
    assert all(window.metric_buttons[key].get_sensitive() for key in ("dpi", "polling", "profile"))
    assert not window.debounce_dd.get_sensitive() and not window.lighting_card.get_sensitive()
    assert "Experimental support" in window.notice_label.get_text()
    verified = replace(state, support="verified", protocol="v2")
    window.on_state(verified, set(), None)
    assert "Support verified" in window.notice_label.get_text()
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
            check(window)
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
