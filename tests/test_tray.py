"""Tray icon rendering tests (no session bus required)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import cairo
import dbus

from atk_control import devices
from atk_control.config import TRAY_STYLES
from atk_control.state import MouseState
from atk_control.tray import (
    ICON_SIZE,
    ID_DPI,
    ID_DPI_BASE,
    ID_MOTION,
    ID_POLLING,
    ID_PROFILE,
    ID_RIPPLE,
    ID_SESSION,
    ID_STRAIGHT,
    ID_STYLE,
    ID_STYLE_BASE,
    Tray,
    TrayMenu,
    render_tray_icon,
)


class TrayIconTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = MouseState(battery=64, charging=False, model_name="MAD R")

    def test_all_styles_return_argb_pixmap(self) -> None:
        for style, _label in TRAY_STYLES:
            pixmap = render_tray_icon(self.state, True, style)
            self.assertEqual(len(pixmap), 1)
            width, height, data = pixmap[0]
            self.assertEqual((width, height), (ICON_SIZE, ICON_SIZE))
            self.assertEqual(len(data), ICON_SIZE * ICON_SIZE * 4)
            self.assertGreater(sum(data[3::4]), 0)

    def test_argb_pixmap_uses_network_channel_order(self) -> None:
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
        context = cairo.Context(surface)
        context.set_source_rgba(1.0, 0.0, 0.0, 1.0)
        context.paint()
        # Exercise the conversion directly rather than relying on a rendered
        # icon pixel happening to be opaque red.
        from atk_control.tray import _argb_pixmap

        converted = _argb_pixmap(surface)[0][2]
        self.assertEqual(converted, b"\xff\xff\x00\x00")

    def test_styles_are_distinct(self) -> None:
        icons = [
            render_tray_icon(self.state, True, style)[0][2]
            for style, _label in TRAY_STYLES
        ]
        self.assertEqual(len(set(icons)), len(TRAY_STYLES))

    def test_disconnected_icon_is_dim(self) -> None:
        connected = render_tray_icon(self.state, True, "hex")[0][2]
        disconnected = render_tray_icon(None, False, "hex")[0][2]
        self.assertNotEqual(connected, disconnected)

    def test_charging_icon_differs(self) -> None:
        self.state.charging = True
        charging = render_tray_icon(self.state, True, "hex")[0][2]
        self.state.charging = False
        idle = render_tray_icon(self.state, True, "hex")[0][2]
        self.assertNotEqual(charging, idle)

    def test_tray_dpi_menu_includes_current_and_range(self) -> None:
        tray = object.__new__(Tray)
        tray.state = SimpleNamespace(dpi=260)
        options = [10, 50, 100, 200, 260, 400, 800, 1600, 3200, 6400, 30000, 42000]
        tray.caps = SimpleNamespace(
            sensor=SimpleNamespace(min_dpi=10, max_dpi=42000),
            dpi_options=options,
        )
        values = Tray._dpi_menu_values(tray)
        self.assertIn(10, values)
        self.assertIn(260, values)
        self.assertIn(42000, values)
        self.assertEqual(values, sorted(set(values)))

    def test_tray_dpi_event_uses_current_value_map(self) -> None:
        tray = object.__new__(Tray)
        tray._dpi_values = [260, 800]
        tray.polling_rates = []
        calls = []
        tray.on_dpi = calls.append
        Tray.Event(tray, ID_DPI_BASE + 1, "clicked", "", 0)
        self.assertEqual(calls, [800])

    def test_generated_tray_bus_names_are_valid(self) -> None:
        tray = object.__new__(Tray)
        tray._sni_generation = 0
        tray._flatpak_id = None
        for _ in range(3):
            name = Tray._next_sni_name(tray)
            dbus.validate_bus_name(name, allow_well_known=True, allow_unique=False)
        tray._flatpak_id = "io.github.atkcontrol.AtkControl"
        for _ in range(3):
            name = Tray._next_sni_name(tray)
            dbus.validate_bus_name(name, allow_well_known=True, allow_unique=False)

    def test_dbusmenu_children_are_variants(self) -> None:
        tray = object.__new__(Tray)
        tray._revision = 7
        node = Tray._layout_struct(
            tray,
            {"id": 0, "children": [{"id": 1, "label": "One"}]},
            7,
        )
        children = node[2]
        self.assertIsInstance(children, dbus.Array)
        self.assertEqual(children.signature, "v")
        child = children[0]
        self.assertIsInstance(child, dbus.Struct)
        self.assertEqual(child.variant_level, 1)
        self.assertEqual(int(child[0]), 1)
        self.assertEqual(str(child[1]["label"]), "One")

    def test_dbusmenu_get_layout_includes_revision_and_layout(self) -> None:
        tray = object.__new__(Tray)
        tray._revision = 12
        tray._items = lambda: [{"id": 1, "label": "One"}]
        tray._by_id = lambda item_id: None
        revision, layout = Tray.GetLayout(tray, 0, -1, [])
        self.assertEqual(int(revision), 12)
        self.assertEqual(int(layout[0]), 0)
        self.assertIsInstance(layout[2], dbus.Array)
        self.assertEqual(layout[2].signature, "v")

    def test_tray_style_items_are_a_radio_group(self) -> None:
        tray = object.__new__(Tray)
        tray.connected = False
        tray.state = None
        tray._message = "Waiting"
        tray.polling_rates = [1000]
        tray.style = "bars"
        tray.caps = None
        items = Tray._items(tray)
        style = next(item for item in items if item["id"] == 11)
        states = {child["label"]: child for child in style["children"]}
        self.assertEqual(len(states), len(TRAY_STYLES))
        self.assertTrue(all(child["toggle-type"] == "radio" for child in states.values()))
        self.assertEqual(states["Signal bars"]["toggle-state"], 1)
        self.assertEqual(states["Hex gauge"]["toggle-state"], 0)
        self.assertEqual(states["Reticle"]["toggle-state"], 0)
        self.assertEqual(states["Battery"]["toggle-state"], 0)
        self.assertEqual(states["Ring"]["toggle-state"], 0)
        self.assertEqual(states["Number"]["toggle-state"], 0)
        self.assertEqual(states["Stacked"]["toggle-state"], 0)

    def _menu_items(self, **state_overrides):
        tray = object.__new__(Tray)
        tray.connected = True
        tray.state = MouseState(
            battery=80,
            profile=1,
            stage_count=4,
            active_stage=0,
            dpi=800,
            polling_rate=1000,
            motion_sync=True,
            ripple_control=True,
            straight_line=True,
            **state_overrides,
        )
        tray._message = "MAD R — 80%"
        tray.polling_rates = [1000, 8000]
        tray.style = "hex"
        tray.caps = None
        return Tray._items(tray)

    def test_profile_names_and_mnemonics_are_shown_and_escaped(self) -> None:
        tray = object.__new__(Tray)
        tray.connected = True
        tray.state = MouseState(profile=2)
        tray._message = "MAD R"
        tray.polling_rates = [1000]
        tray.style = "hex"
        tray.caps = None
        tray.profile_names = ("Everyday", "Under_score", "Adventure", "Creative")
        items = Tray._items(tray)
        profile = self._item(items, ID_PROFILE)
        labels = {child["id"]: child["label"] for child in profile["children"]}
        self.assertEqual(labels[61], "1 · Everyday")
        self.assertEqual(labels[62], "2 · Under__score")
        self.assertEqual(profile["label"], "2 · Under__score")

    def test_straight_line_menu_label_matches_the_control(self) -> None:
        items = self._menu_items()
        self.assertEqual(
            self._item(items, ID_STRAIGHT)["label"],
            "Straight-line correction",
        )

    def test_set_profile_names_invalidates_the_menu_cache(self) -> None:
        tray = object.__new__(Tray)
        tray.profile_names = ("Profile 1", "Profile 2", "Profile 3", "Profile 4")
        tray.visible = True
        tray.connected = True
        tray.state = MouseState(profile=2)
        tray._menu_key = ("old",)
        tray._revision = 3
        tray.menu = SimpleNamespace(LayoutUpdated=Mock())
        tray._emit_menu_properties = Mock()
        Tray.set_profile_names(
            tray, ("Everyday", "Competitive", "Adventure", "Creative")
        )
        self.assertIsNone(tray._menu_key)
        self.assertEqual(tray._revision, 4)
        tray.menu.LayoutUpdated.assert_called_once_with(4, 0)
        tray._emit_menu_properties.assert_called_once()

        tray._revision = 4
        tray._menu_key = None
        tray.menu.LayoutUpdated.reset_mock()
        tray._emit_menu_properties.reset_mock()
        Tray.set_profile_names(
            tray, ("Everyday", "Competitive", "Adventure", "Creative")
        )
        self.assertEqual(tray._revision, 4)
        tray.menu.LayoutUpdated.assert_not_called()

    @staticmethod
    def _item(items, item_id):
        return next(item for item in items if item.get("id") == item_id)

    def test_individual_capability_locks(self) -> None:
        items = self._menu_items(feature_access={"polling": "read-only", "motion_sync": "writable"})
        self.assertTrue(self._item(items, ID_MOTION)["enabled"])
        for item in (ID_POLLING, ID_DPI, ID_RIPPLE, ID_PROFILE):
            self.assertFalse(self._item(items, item)["enabled"])

    def test_read_only_tray_disables_all_write_items(self) -> None:
        items = self._menu_items(read_only=True)
        for item_id in (ID_POLLING, ID_DPI, ID_PROFILE, ID_MOTION, ID_RIPPLE, ID_STRAIGHT):
            self.assertFalse(self._item(items, item_id)["enabled"], item_id)
        for item_id in (ID_POLLING, ID_DPI, ID_PROFILE):
            item = self._item(items, item_id)
            self.assertTrue(item.get("children"))
            self.assertTrue(all(not child["enabled"] for child in item["children"]))

    def test_telemetry_tray_disables_all_write_items(self) -> None:
        items = self._menu_items(read_only=True, telemetry_only=True)
        for item_id in (ID_POLLING, ID_DPI, ID_PROFILE, ID_MOTION, ID_RIPPLE, ID_STRAIGHT):
            self.assertFalse(self._item(items, item_id)["enabled"], item_id)

    def test_unidentified_sensor_disables_only_dpi_writes(self) -> None:
        items = self._menu_items(dpi_writable=False)
        self.assertFalse(self._item(items, ID_DPI)["enabled"])
        self.assertTrue(self._item(items, ID_POLLING)["enabled"])
        self.assertTrue(self._item(items, ID_PROFILE)["enabled"])
        self.assertTrue(self._item(items, ID_MOTION)["enabled"])

    def test_new_icons_distinguish_known_charging_offline_and_unknown(self) -> None:
        for style, _label in TRAY_STYLES:
            low = render_tray_icon(MouseState(battery=10, charging=False), True, style)[0][2]
            high = render_tray_icon(MouseState(battery=90, charging=False), True, style)[0][2]
            charging = render_tray_icon(MouseState(battery=90, charging=True), True, style)[0][2]
            offline = render_tray_icon(None, False, style)[0][2]
            unknown = render_tray_icon(MouseState(battery=None, charging=False), True, style)[0][2]
            self.assertNotEqual(low, high, style)
            self.assertNotEqual(high, charging, style)
            self.assertNotEqual(offline, unknown, style)

    def test_stack_fill_steps(self) -> None:
        from atk_control.tray import _stack_fill_count

        cases = ((0, 0), (1, 1), (20, 1), (21, 2), (60, 3), (80, 4), (81, 5), (90, 5), (100, 5))
        for level, expected in cases:
            with self.subTest(level=level):
                self.assertEqual(
                    _stack_fill_count(MouseState(battery=level, charging=False), True),
                    expected,
                )

    def test_ring_center_is_transparent(self) -> None:
        data = render_tray_icon(MouseState(battery=90, charging=False), True, "ring")[0][2]
        center = (32 * ICON_SIZE + 32) * 4
        self.assertEqual(data[center], 0)

    def test_bars_and_reticle_have_transparent_background(self) -> None:
        for style in ("bars", "reticle"):
            data = render_tray_icon(self.state, True, style)[0][2]
            # Corner alpha is zero: both styles are transparent panel icons.
            self.assertEqual(data[3], 0, style)
            self.assertEqual(data[(63 * 64 + 63) * 4 + 3], 0, style)
class _FakeMenu:
    def __init__(self) -> None:
        self.layouts: list[tuple[int, int]] = []
        self.property_updates: list[tuple] = []

    def LayoutUpdated(self, revision, parent) -> None:
        self.layouts.append((revision, parent))

    def ItemsPropertiesUpdated(self, updated, removed) -> None:
        self.property_updates.append((updated, removed))


class TrayMenuUpdateTests(unittest.TestCase):
    def _tray(self, style: str = "hex"):
        tray = object.__new__(Tray)
        tray.menu = _FakeMenu()
        tray.style = style
        tray.color_mode = "color"
        tray.status_colors = True
        tray.connected = True
        tray.state = MouseState(
            battery=80,
            profile=1,
            stage_count=4,
            active_stage=0,
            dpi=800,
            polling_rate=1000,
            motion_sync=True,
            ripple_control=False,
            straight_line=False,
        )
        tray.caps = None
        tray.polling_rates = [125, 250, 500, 1000]
        tray._message = "MAD R + — 80%"
        tray._revision = 1
        tray._menu_key = None
        tray._icon_key = None
        tray._status = "Active"
        tray._icon = [
            render_tray_icon(tray.state, True, style, size=size)[0]
            for size in (64, 48, 32, 24, 22, 16)
        ]
        tray._emit = lambda _signal: None
        return tray

    @staticmethod
    def _states(update) -> dict[int, int]:
        updated, _removed = update
        return {
            int(item[0]): int(item[1]["toggle-state"])
            for item in updated
        }

    def test_style_change_reasserts_one_radio_and_refreshes_submenu(self) -> None:
        tray = self._tray("hex")
        tray.set_style("bars")
        self.assertEqual(tray.menu.layouts[-1][1], ID_STYLE)
        states = self._states(tray.menu.property_updates[-1])
        self.assertEqual(
            [states[ID_STYLE_BASE + index] for index in range(3)],
            [0, 1, 0],
        )

    def test_clicking_the_current_style_reasserts_it(self) -> None:
        tray = self._tray("bars")
        tray.set_style("bars")
        self.assertEqual(len(tray.menu.property_updates), 1)
        states = self._states(tray.menu.property_updates[-1])
        self.assertEqual(
            [states[ID_STYLE_BASE + index] for index in range(3)],
            [0, 1, 0],
        )

    def test_appearance_updates_native_pixmaps_without_changing_style(self) -> None:
        tray = self._tray("mouse")
        events = []
        tray._emit = events.append
        tray.set_appearance("dark", False)
        self.assertEqual(tray.style, "mouse")
        self.assertEqual(tray.color_mode, "dark")
        self.assertFalse(tray.status_colors)
        self.assertEqual(
            [width for width, _height, _data in tray._icon],
            [64, 48, 32, 24, 22, 16],
        )
        self.assertEqual(events, ["NewIcon"])
        tray.set_appearance("dark", False)
        self.assertEqual(events, ["NewIcon"])

    def test_charging_keeps_tooltip_and_accessibility_text(self) -> None:
        tray = self._tray("hex")
        tray.caps = devices.default_capabilities()
        tray.update(
            MouseState(battery=76, charging=True, model_name="MAD R +"),
            True,
        )
        self.assertIn("charging", tray._message)

    def test_game_session_action_is_present_only_while_a_session_is_owned(self) -> None:
        tray = self._tray()
        view = SimpleNamespace(
            phase="active",
            source="gamemode",
            baseline=2,
            target=4,
            can_end=True,
            auto_enabled=True,
        )
        tray.on_end_session = Mock()
        tray.set_game_session(view)
        items = tray._items()
        session_item = next(item for item in items if item["id"] == ID_SESSION)
        self.assertIn("End gaming session", session_item["label"])
        self.assertIn("Profile 2", session_item["label"])
        self.assertTrue(session_item["enabled"])

        view.source = "linked"
        view.can_end = False
        tray.set_game_session(view)
        items = tray._items()
        session_item = next(item for item in items if item["id"] == ID_SESSION)
        self.assertFalse(session_item["enabled"])

        tray.set_game_session(None)
        self.assertNotIn(ID_SESSION, [item["id"] for item in tray._items()])

    def test_review_session_action_opens_the_game_profiles_page(self) -> None:
        tray = self._tray()
        tray.on_game_session_review = Mock()
        tray.set_game_session(SimpleNamespace(
            phase="review",
            source=None,
            baseline=None,
            target=None,
            can_end=False,
            auto_enabled=True,
        ))
        session_item = next(
            item for item in tray._items() if item["id"] == ID_SESSION
        )
        self.assertEqual(
            session_item["label"], "Previous gaming session needs review"
        )
        self.assertTrue(session_item["enabled"])
        Tray.Event(tray, ID_SESSION, "clicked", 0, 0)
        tray.on_game_session_review.assert_called_once_with()

    def test_style_and_appearance_changes_do_not_unlock_read_only_actions(self) -> None:
        tray = self._tray("hex")
        tray.state.read_only = True
        tray.set_style("mouse")
        tray.set_appearance("light", False)
        items = tray._items()
        for item_id in (ID_POLLING, ID_DPI, ID_PROFILE, ID_MOTION, ID_RIPPLE, ID_STRAIGHT):
            self.assertFalse(tray._props(tray._by_id(item_id))["enabled"], item_id)
        for item in items:
            if item.get("id") == ID_STYLE:
                self.assertTrue(item["enabled"])

    def test_update_uses_the_live_controller_capabilities(self) -> None:
        tray = self._tray("hex")
        caps = devices.default_capabilities()
        caps.polling_rates = [500, 1000]
        tray.update(tray.state, True, caps=caps)
        self.assertIs(tray.caps, caps)
        self.assertEqual(tray.polling_rates, [500, 1000])

    def test_about_to_show_reports_changed_submenu(self) -> None:
        tray = self._tray()
        shown: list[tuple[int, int]] = []
        tray.LayoutUpdated = lambda revision, parent: shown.append((revision, parent))
        self.assertTrue(tray.AboutToShow(ID_STYLE))
        self.assertEqual(shown, [(1, ID_STYLE)])

    def test_menu_delegate_about_to_show_returns_true(self) -> None:
        menu = object.__new__(TrayMenu)
        menu.tray = SimpleNamespace(_revision=4)
        shown: list[tuple[int, int]] = []
        menu.LayoutUpdated = lambda revision, parent: shown.append((revision, parent))
        self.assertTrue(menu.AboutToShow(ID_STYLE))
        self.assertEqual(shown, [(4, ID_STYLE)])


if __name__ == "__main__":
    unittest.main()
