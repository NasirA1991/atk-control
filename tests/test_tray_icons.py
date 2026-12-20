"""Pure Cairo coverage for tray artwork, without GTK or D-Bus."""

from __future__ import annotations

import unittest

from atk_control.config import TRAY_COLOR_MODES, TRAY_STYLES
from atk_control.state import MouseState
from atk_control.tray_icons import (
    NATIVE_SIZES,
    render_tray_icon,
    render_tray_pixmaps,
)


def _alpha(data: bytes) -> bytes:
    return data[0::4]


def _has_cyan(data: bytes) -> bool:
    return any(
        alpha >= 180 and red <= 80 and green >= 160 and blue >= 140
        for alpha, red, green, blue in zip(
            data[0::4], data[1::4], data[2::4], data[3::4]
        )
    )


class NativeTrayIconsTests(unittest.TestCase):
    STATES = (
        (MouseState(battery=0), True),
        (MouseState(battery=9), True),
        (MouseState(battery=28), True),
        (MouseState(battery=76), True),
        (MouseState(battery=100), True),
        (MouseState(battery=0, charging=True), True),
        (MouseState(battery=100, charging=True), True),
        (MouseState(battery=None), True),
        (None, False),
    )

    def test_native_sizes_and_all_styles_modes_states(self):
        for style, _ in TRAY_STYLES:
            for mode, _label in TRAY_COLOR_MODES:
                for state, connected in self.STATES:
                    with self.subTest(style=style, mode=mode, state=state):
                        pixmaps = render_tray_pixmaps(
                            state, connected, style, color_mode=mode
                        )
                        self.assertEqual(
                            [width for width, _, _ in pixmaps], list(NATIVE_SIZES)
                        )
                        for width, height, data in pixmaps:
                            self.assertEqual(width, height)
                            self.assertEqual(len(data), width * height * 4)
                            self.assertGreater(sum(_alpha(data)), 0)
                            self.assertEqual(data[0], 0)
                            self.assertEqual(data[-1], 0)

    def test_original_seven_ids_and_summary(self):
        keys = [key for key, _label in TRAY_STYLES]
        self.assertTrue(
            {"hex", "bars", "reticle", "battery", "ring", "number", "stack"}
            <= set(keys)
        )
        self.assertEqual(len(keys), 15)
        self.assertNotIn("quad", keys)

    def test_styles_are_distinct_at_native_64(self):
        state = MouseState(battery=76)
        icons = [
            render_tray_icon(state, True, style, size=64)[0][2]
            for style, _ in TRAY_STYLES
        ]
        self.assertEqual(len(set(icons)), len(TRAY_STYLES))

    def test_strict_monochrome_contains_no_chromatic_pixels(self):
        for style, _ in TRAY_STYLES:
            for mode in ("light", "dark"):
                data = render_tray_icon(
                    MouseState(battery=76, charging=True),
                    True,
                    style,
                    color_mode=mode,
                    status_colors=False,
                )[0][2]
                self.assertTrue(
                    all(
                        max(red, green, blue) - min(red, green, blue) <= 1
                        for red, green, blue in zip(
                            data[1::4], data[2::4], data[3::4]
                        )
                    ),
                    (style, mode),
                )

    def test_explicit_monochrome_opt_out_keeps_charging_geometry_only(self):
        for style, _ in TRAY_STYLES:
            for size in (16, 22, 64):
                idle = render_tray_icon(
                    MouseState(battery=76, charging=False),
                    True,
                    style,
                    size=size,
                    color_mode="light",
                    status_colors=False,
                )[0][2]
                charging = render_tray_icon(
                    MouseState(battery=76, charging=True),
                    True,
                    style,
                    size=size,
                    color_mode="light",
                    status_colors=False,
                )[0][2]
                self.assertEqual(_alpha(idle), _alpha(charging), style)
                self.assertEqual(idle, charging, style)

    def test_charging_changes_colour_but_not_geometry(self):
        for style, _ in TRAY_STYLES:
            for mode, _label in TRAY_COLOR_MODES:
                for size in (16, 22, 64):
                    for battery in (0, 9, 28, 76, 100):
                        idle = render_tray_icon(
                            MouseState(battery=battery, charging=False),
                            True,
                            style,
                            size=size,
                            color_mode=mode,
                        )[0][2]
                        charging = render_tray_icon(
                            MouseState(battery=battery, charging=True),
                            True,
                            style,
                            size=size,
                            color_mode=mode,
                        )[0][2]
                        self.assertEqual(_alpha(idle), _alpha(charging), style)
                        self.assertNotEqual(idle, charging, (style, mode, size, battery))

    def test_charging_uses_cyan_in_colour_and_status_colour_modes(self):
        for style, _ in TRAY_STYLES:
            for mode, _label in TRAY_COLOR_MODES:
                if mode == "color":
                    status_colors = True
                else:
                    status_colors = True
                for battery in (0, 9, 28, 76, 100):
                    data = render_tray_icon(
                        MouseState(battery=battery, charging=True),
                        True,
                        style,
                        size=64,
                        color_mode=mode,
                        status_colors=status_colors,
                    )[0][2]
                    self.assertTrue(
                        _has_cyan(data), (style, mode, battery)
                    )

    def test_charging_at_low_and_unknown_keeps_alpha_stable(self):
        for style, _ in TRAY_STYLES:
            for state in (
                MouseState(battery=0, charging=True),
                MouseState(battery=None, charging=True),
            ):
                idle = render_tray_icon(
                    MouseState(battery=state.battery, charging=False),
                    True,
                    style,
                )[0][2]
                charging = render_tray_icon(state, True, style)[0][2]
                self.assertEqual(_alpha(idle), _alpha(charging), style)

    def test_retired_or_unknown_style_falls_back_to_hex(self):
        state = MouseState(battery=76)
        self.assertEqual(
            render_tray_icon(state, True, "quad"),
            render_tray_icon(state, True, "hex"),
        )
        self.assertEqual(
            render_tray_icon(state, True, "invalid"),
            render_tray_icon(state, True, "hex"),
        )

    def test_numeric_style_fallback(self):
        state = MouseState(battery=76)
        self.assertEqual(
            render_tray_icon(state, True, "invalid"),
            render_tray_icon(state, True, "hex"),
        )


if __name__ == "__main__":
    unittest.main()
