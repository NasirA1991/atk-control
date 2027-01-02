"""GTK4 and libadwaita interface for ATK Control."""

from __future__ import annotations

import math
import os
import shlex
import shutil
import subprocess
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import capabilities, config, devices, diagnostics  # noqa: E402
from .controller import (  # noqa: E402
    BUTTON_ACTION_ORDER,
    BUTTON_ACTIONS,
    removes_last_left_click,
)
from .game_profiles import (  # noqa: E402
    PROFILE_COUNT,
    default_profile_name,
    normalize_profile_names,
    profile_choice_label,
    profile_name,
)
from .privileges import udev_install_script  # noqa: E402
from .protocol import clamp_dpi, snap_dpi  # noqa: E402
from .state import MouseState, read_only_reason  # noqa: E402
from .view_state import state_needs_redraw, state_signature  # noqa: E402
from .worker import RequestGuard  # noqa: E402

if TYPE_CHECKING:
    from .game_profiles_ui import GameProfilesPage

CSS = """
@define-color accent_bg_color #ff6b3d;
@define-color accent_color #ff8a62;
@define-color accent_fg_color #200b05;
window {
    background-color: @window_bg_color;
}
window.soft-light, window.soft-light headerbar {
    background-color: #e9ebef;
}
.soft-light .sidebar {
    background-color: #e1e4e9;
}
.soft-light .card:not(.game-suggestion), .soft-light .metric-button,
.soft-light menubutton.profile-picker > button, .soft-light .hero-card {
    background-color: #f7f8fa;
}
.soft-light .hero-card {
    background-image: linear-gradient(128deg, alpha(#ff6b3d, 0.22), transparent 58%);
}
.soft-light .metric-button:hover, .soft-light menubutton.profile-picker > button:hover {
    background-color: #ffffff;
}
.brand-sub {
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.4px;
    opacity: 0.5;
}
.sidebar {
    background-color: alpha(currentColor, 0.035);
    border-right: 1px solid alpha(currentColor, 0.08);
}
.nav-button {
    border-radius: 10px;
    padding: 9px 11px;
    background: transparent;
    color: alpha(currentColor, 0.72);
    font-weight: 600;
}
.nav-button:hover {
    background-color: alpha(currentColor, 0.07);
}
.nav-button.active {
    background-color: alpha(#ff6b3d, 0.16);
    box-shadow: inset 3px 0 0 #ff6b3d;
}
.beta-tag {
    border-radius: 999px;
    padding: 2px 7px;
    font-size: 9px;
    font-weight: 800;
    letter-spacing: 0.4px;
    background-color: alpha(#ff6b3d, 0.18);
}
.card.game-summary {
    padding: 14px;
    border-radius: 14px;
}
button.game-slot {
    padding: 8px 10px;
    min-height: 46px;
    border-radius: 10px;
}
button.game-selected {
    background-color: alpha(#ff6b3d, 0.15);
    box-shadow: inset 0 0 0 2px #e65c32;
}
button.game-selected:hover {
    background-color: alpha(#ff6b3d, 0.23);
}
.game-options > box > title {
    padding: 6px 0;
    font-weight: 600;
}
.game-options > box > title > arrow {
    margin-right: 7px;
}
.game-options > box > title:hover {
    color: @accent_color;
}
.card.game-suggestion {
    background-color: alpha(#ff6b3d, 0.085);
    border-color: alpha(#ff6b3d, 0.26);
    padding: 15px 20px;
}
.game-avatar {
    border-radius: 8px;
    color: white;
}
.game-avatar-label {
    font-size: 11px;
    font-weight: 800;
}
.game-avatar-label-small {
    font-size: 9px;
}
.game-avatar-0 { background-color: #c47a2c; }
.game-avatar-1 { background-color: #a94442; }
.game-avatar-2 { background-color: #4d8f68; }
.game-avatar-3 { background-color: #3c78a8; }
.game-avatar-4 { background-color: #8360a8; }
.game-avatar-5 { background-color: #b0642f; }
.sidebar-card {
    background-color: alpha(currentColor, 0.055);
    border: 1px solid alpha(currentColor, 0.08);
    border-radius: 14px;
    padding: 13px;
}
.sidebar-device {
    font-size: 13px;
    font-weight: 800;
}
.sidebar-link {
    font-size: 10px;
    opacity: 0.58;
}
.page-title {
    font-size: 30px;
    font-weight: 900;
    letter-spacing: -0.8px;
}
.page-sub {
    font-size: 13px;
    opacity: 0.58;
}
.card {
    background-color: alpha(currentColor, 0.052);
    border: 1px solid alpha(currentColor, 0.075);
    border-radius: 18px;
    padding: 20px;
}
.hero-card {
    background-image: linear-gradient(128deg, alpha(#ff6b3d, 0.22), alpha(currentColor, 0.045) 58%);
    border: 1px solid alpha(#ff6b3d, 0.26);
    border-radius: 22px;
    padding: 22px;
}
.eyebrow {
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 2.0px;
    opacity: 0.72;
}
.battery-number {
    font-size: 76px;
    font-weight: 900;
    letter-spacing: -4px;
    font-feature-settings: "tnum";
}
.battery-suffix {
    font-size: 26px;
    font-weight: 800;
    opacity: 0.65;
}
.hero-model {
    font-size: 19px;
    font-weight: 800;
}
.hero-sub {
    font-size: 12px;
    opacity: 0.6;
}
.metric-value {
    font-size: 28px;
    font-weight: 900;
    font-feature-settings: "tnum";
    letter-spacing: -0.8px;
}
.metric-label {
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 1.6px;
    opacity: 0.68;
}
.metric-button, menubutton.profile-picker > button {
    border-radius: 16px;
    padding: 16px;
    background-color: alpha(currentColor, 0.045);
    border: 1px solid alpha(currentColor, 0.07);
}
.metric-button:hover, menubutton.profile-picker > button:hover {
    background-color: alpha(currentColor, 0.075);
    border-color: alpha(#ff6b3d, 0.35);
}
.card-title {
    font-size: 15px;
    font-weight: 800;
}
.card-sub {
    font-size: 12px;
    opacity: 0.55;
}
.row-title {
    font-size: 13px;
    font-weight: 650;
}
.row-sub {
    font-size: 12px;
    opacity: 0.68;
}
.pill {
    border-radius: 8px;
    padding: 7px 13px;
    background-color: alpha(currentColor, 0.06);
    border: 1px solid alpha(currentColor, 0.09);
    font-weight: 700;
    font-size: 12px;
}
.pill:hover {
    background-color: alpha(currentColor, 0.10);
}
.pill.active {
    background-color: #ff6b3d;
    border-color: #ff6b3d;
    color: #1b0d08;
}
.tray-sample-light, .tray-sample-dark {
    border-radius: 6px;
    padding: 3px;
}
.tray-sample-light { background-color: #262629; }
.tray-sample-dark { background-color: #f2f2f4; }
.tray-choice {
    border-radius: 14px;
    padding: 9px 7px;
    background-color: alpha(currentColor, 0.035);
    border: 1px solid alpha(currentColor, 0.07);
}
.tray-choice:hover {
    background-color: alpha(currentColor, 0.075);
}
.tray-choice.selected {
    background-color: alpha(#ff6b3d, 0.12);
    border-color: #ff6b3d;
}
.tray-choice-label {
    font-size: 12px;
    font-weight: 650;
    opacity: 0.82;
}
.tray-choice-check {
    color: currentColor;
}
.header-device {
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.8px;
    opacity: 0.65;
    margin-left: 6px;
}
.status-pill {
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 1.2px;
    background-color: alpha(#49dbb1, 0.15);
}
.status-pill.offline {
    background-color: alpha(currentColor, 0.07);
    color: alpha(currentColor, 0.5);
}
.status-pill.warning {
    background-color: alpha(#ffb224, 0.16);
}
.status-pill.charging {
    background-color: alpha(#3dc6ff, 0.15);
}
.notice {
    background-color: alpha(#ffb224, 0.10);
    border: 1px solid alpha(#ffb224, 0.25);
    border-radius: 12px;
    padding: 10px 14px;
}
.hero-badge {
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 1px;
    background-color: alpha(currentColor, 0.09);
}
.hero-badge.power-status { letter-spacing: 0.4px; padding: 4px 7px; }
.hero-badge.offline {
    color: alpha(currentColor, 0.5);
}
.stage-row {
    border-radius: 12px;
    padding: 8px 10px;
}
.stage-row.stage-active {
    background-color: alpha(#ff6b3d, 0.12);
    border: 1px solid alpha(#ff6b3d, 0.28);
}
.stage-index {
    font-size: 12px;
    font-weight: 900;
    color: alpha(currentColor, 0.42);
    font-feature-settings: "tnum";
}
.stage-active .stage-index {
    color: alpha(currentColor, 0.9);
}
.mini-label {
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 1px;
    opacity: 0.65;
}
.mono {
    font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
}
.footer-note {
    font-size: 12px;
    opacity: 0.65;
}
.device-value {
    font-size: 12px;
    font-weight: 600;
    opacity: 0.82;
}
.soft-light .brand-sub,
.soft-light .sidebar-link,
.soft-light .page-sub,
.soft-light .eyebrow,
.soft-light .hero-sub,
.soft-light .metric-label,
.soft-light .card-sub,
.soft-light .row-sub,
.soft-light .mini-label,
.soft-light .footer-note,
.soft-light .header-device {
    opacity: 0.78;
}
.soft-light .nav-button {
    color: alpha(currentColor, 0.85);
}
.soft-light .stage-index {
    color: alpha(currentColor, 0.75);
}
.soft-light .status-pill.offline,
.soft-light .hero-badge.offline {
    color: alpha(currentColor, 0.78);
}
.high-contrast .brand-sub,
.high-contrast .sidebar-link,
.high-contrast .page-sub,
.high-contrast .eyebrow,
.high-contrast .hero-sub,
.high-contrast .metric-label,
.high-contrast .card-sub,
.high-contrast .row-sub,
.high-contrast .mini-label,
.high-contrast .footer-note,
.high-contrast .header-device {
    opacity: 0.92;
}
.high-contrast .nav-button,
.high-contrast .status-pill.offline,
.high-contrast .hero-badge.offline,
.high-contrast .stage-index {
    color: currentColor;
}
.danger {
    color: @error_color;
}
"""


def _rgb_from_hex(value: str) -> tuple[float, float, float]:
    text = (value or "#ff6b3d").strip().lstrip("#")
    if len(text) != 6:
        text = "ff6b3d"
    try:
        return tuple(int(text[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (1.0, 0.42, 0.24)


def _gdk_rgba(value: str) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    rgba.parse(value if value and value.startswith("#") else "#ff6b3d")
    rgba.alpha = 1.0
    return rgba


def _theme_fg(widget, alpha: float = 1.0) -> tuple[float, float, float, float]:
    """Return the widget's current theme foreground with the given alpha."""
    try:
        color = widget.get_color()
        return (color.red, color.green, color.blue, alpha)
    except Exception:
        return (1.0, 1.0, 1.0, alpha)


TRAY_PREVIEW_BATTERY = 76
_TRAY_PREVIEW_STATE = MouseState(battery=TRAY_PREVIEW_BATTERY, charging=False)


def _tray_sample_background(picture: Gtk.Picture, mode: str) -> None:
    """Show each tray style against the panel colour it targets."""
    target = {"color": "light", "light": "light", "dark": "dark"}.get(mode)
    for name in ("light", "dark"):
        css = f"tray-sample-{name}"
        if name == target:
            picture.add_css_class(css)
        else:
            picture.remove_css_class(css)


def _tray_texture(
    style: str,
    size: int,
    color_mode: str,
    status_colors: bool,
) -> Gdk.Texture | None:
    """Render one fixed 76% sample of a tray style for GTK previews."""
    try:
        from .tray_icons import render_tray_icon

        pixmap = render_tray_icon(
            _TRAY_PREVIEW_STATE,
            True,
            style,
            size=size,
            color_mode=color_mode,
            status_colors=status_colors,
        )
    except ImportError:
        return None
    width, height, data = pixmap[0]
    rgba = bytearray(len(data))
    rgba[0::4] = data[1::4]
    rgba[1::4] = data[2::4]
    rgba[2::4] = data[3::4]
    rgba[3::4] = data[0::4]
    return Gdk.MemoryTexture.new(
        width,
        height,
        Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED,
        GLib.Bytes.new(bytes(rgba)),
        width * 4,
    )


class MouseIllustration(Gtk.DrawingArea):
    """A decorative, model-neutral mouse drawn at the display scale."""

    def __init__(self) -> None:
        super().__init__()
        self.set_content_width(124)
        self.set_content_height(186)
        self.set_can_target(False)
        self.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
        self.set_draw_func(self._draw)

    def _draw(self, _area, ctx, width, height):
        ctx.translate(width / 2, height / 2)
        scale = min(width / 146, height / 196)
        ctx.scale(scale, scale)
        ctx.rotate(-0.28)
        ctx.set_line_width(1)
        ctx.set_source_rgba(*_theme_fg(self, 0.12))
        for radius in (58, 72):
            ctx.arc(0, 0, radius, 0, math.tau)
            ctx.stroke()

        # Mirror the two sides of the mouse around the scroll wheel.
        def shell_edge(sign: int) -> None:
            ctx.move_to(0, -83)
            ctx.curve_to(sign * 45, -83, sign * 48, -74, sign * 43, -24)
            ctx.curve_to(sign * 40, 3, sign * 50, 15, sign * 48, 44)
            ctx.curve_to(sign * 46, 70, sign * 29, 83, 0, 83)

        shell_edge(1)
        shell_edge(-1)
        shell = cairo.LinearGradient(-46, -25, 48, 25)
        for stop, shade in ((0, .16), (.12, .30), (.44, .23), (.88, .15), (1, .09)):
            shell.add_color_stop_rgb(stop, shade, shade + .005, shade + .025)
        ctx.set_source(shell)
        ctx.fill()
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        for sign in (1, -1):
            ctx.save()
            shell_edge(sign)
            ctx.scale(sign, 1)
            ctx.set_source_rgba(1, 1, 1, .4 if sign < 0 else .18)
            ctx.stroke()
            ctx.move_to(0, -16)
            ctx.curve_to(14, -16, 24, -4, 43, -3)
            ctx.set_source_rgb(.06, .06, .075)
            ctx.set_line_width(2)
            ctx.stroke()
            ctx.restore()

        ctx.set_source_rgb(.06, .06, .075)
        ctx.set_line_width(2)
        ctx.move_to(0, -83)
        ctx.line_to(0, -16)
        ctx.stroke()
        ctx.set_line_width(17)
        ctx.move_to(0, -58)
        ctx.line_to(0, -39)
        ctx.stroke()
        ctx.set_source_rgb(1, .42, .24)
        ctx.set_line_width(11)
        ctx.move_to(0, -58)
        ctx.line_to(0, -39)
        ctx.stroke()
        ctx.set_line_width(1.5)
        ctx.set_source_rgba(0, 0, 0, .55)
        for y in range(-60, -35, 3):
            ctx.move_to(-4, y)
            ctx.line_to(4, y)
            ctx.stroke()
        ctx.set_line_width(4)
        ctx.set_source_rgb(.075, .075, .09)
        for y in (-19, 0):
            ctx.move_to(-43, y)
            ctx.line_to(-43, y + 12)
            ctx.stroke()


class BatteryRail(Gtk.DrawingArea):
    """Angled battery cells rather than a generic progress bar."""

    def __init__(self) -> None:
        super().__init__()
        self._percent = 0
        self._charging = False
        self._known = False
        self.set_content_height(30)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)

    def set_state(self, percent: int | None, charging: bool | None) -> None:
        self._known = percent is not None
        self._percent = max(0, min(100, percent or 0))
        self._charging = bool(charging)
        self.queue_draw()

    def _draw(self, _area, ctx, width, height):
        if width <= 2:
            return
        cells = min(28, max(8, width // 11))
        gap = 3.0
        skew = 4.0
        usable = width - gap * (cells - 1) - skew
        cell_w = max(1.0, usable / cells)
        filled = int(round(self._percent / 100 * cells)) if self._known else 0
        if self._charging:
            color = (0.24, 0.78, 1.0)
        elif self._percent <= 15:
            color = (1.0, 0.32, 0.28)
        elif self._percent <= 35:
            color = (1.0, 0.72, 0.22)
        else:
            color = (0.29, 0.86, 0.72)
        for index in range(cells):
            x = index * (cell_w + gap)
            y = 6.0
            h = height - 12.0
            ctx.move_to(x + skew, y)
            ctx.line_to(x + cell_w + skew, y)
            ctx.line_to(x + cell_w, y + h)
            ctx.line_to(x, y + h)
            ctx.close_path()
            if index < filled:
                ctx.set_source_rgba(*color, 0.95)
            else:
                ctx.set_source_rgba(*_theme_fg(self, 0.10 if not self._charging else 0.08))
            ctx.fill()
        if self._charging:
            ctx.set_source_rgba(0.24, 0.78, 1.0, 0.8)
            ctx.rectangle(0, height - 2, width * self._percent / 100, 2)
            ctx.fill()


class BrandMark(Gtk.DrawingArea):
    def __init__(self, size: int = 44) -> None:
        super().__init__()
        self.set_content_width(size)
        self.set_content_height(size)
        self.set_draw_func(self._draw)

    def _draw(self, _area, ctx, width, height):
        cx, cy = width / 2, height / 2
        radius = min(width, height) / 2 - 2
        for index in range(6):
            angle = -math.pi / 2 + index * math.pi / 3
            x = cx + radius * math.cos(angle)
            y = cy + radius * math.sin(angle)
            ctx.line_to(x, y) if index else ctx.move_to(x, y)
        ctx.close_path()
        ctx.set_source_rgba(1.0, 0.42, 0.24, 0.18)
        ctx.fill_preserve()
        ctx.set_line_width(2.0)
        ctx.set_source_rgba(1.0, 0.51, 0.33, 0.95)
        ctx.stroke()
        ctx.set_line_width(max(2.4, min(width, height) * 0.095))
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.set_source_rgba(*_theme_fg(self, 0.95))
        ctx.move_to(cx, cy - radius * 0.43)
        ctx.line_to(cx - radius * 0.40, cy + radius * 0.46)
        ctx.move_to(cx, cy - radius * 0.43)
        ctx.line_to(cx + radius * 0.40, cy + radius * 0.46)
        ctx.move_to(cx - radius * 0.21, cy + radius * 0.13)
        ctx.line_to(cx + radius * 0.21, cy + radius * 0.13)
        ctx.stroke()


class LightingPreview(Gtk.DrawingArea):
    def __init__(self) -> None:
        super().__init__()
        self._color = "#ff6b3d"
        self._mode = 1
        self._brightness = 1
        self.set_content_height(112)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)

    def set_state(self, color: str, mode: int | None, brightness: int | None) -> None:
        self._color = color or "#ff6b3d"
        self._mode = mode if mode is not None else 1
        self._brightness = brightness if brightness is not None else 1
        self.queue_draw()

    def _draw(self, _area, ctx, width, height):
        r, g, b = _rgb_from_hex(self._color)
        intensity = (0.35, 0.62, 0.92)[max(0, min(2, self._brightness))]
        if self._mode == 0:
            intensity = 0.06
        cx, cy = width / 2, height / 2
        glow = cairo.RadialGradient(cx, cy, 4, cx, cy, min(width, height) * 0.46)
        glow.add_color_stop_rgba(0, r * intensity, g * intensity, b * intensity, 0.42 if self._mode else 0.03)
        glow.add_color_stop_rgba(1, r * intensity, g * intensity, b * intensity, 0.0)
        ctx.set_source(glow)
        ctx.rectangle(0, 0, width, height)
        ctx.fill()

        ctx.set_line_width(2.0)
        ctx.set_source_rgba(*_theme_fg(self, 0.10))
        ctx.arc(cx, cy, min(width, height) * 0.31, 0, 2 * math.pi)
        ctx.stroke()

        ctx.set_line_width(5.0)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.arc(cx, cy, min(width, height) * 0.31, -math.pi * 0.82, math.pi * 0.82)
        ctx.set_source_rgba(r, g, b, 0.95 if self._mode else 0.10)
        ctx.stroke()

        ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(11)
        text = "OFF" if self._mode == 0 else ("BREATHING" if self._mode == 2 else "STEADY")
        ext = ctx.text_extents(text)
        ctx.move_to(cx - ext.width / 2, cy + 5)
        ctx.set_source_rgba(*_theme_fg(self, 0.7))
        ctx.show_text(text)


class TrayStyleChooser(Adw.Dialog):
    """Keyboard-friendly tray icon picker with one preview per style."""

    def __init__(
        self,
        current_style: str,
        color_mode: str,
        status_colors: bool,
        on_choose,
    ) -> None:
        super().__init__()
        self.set_title("Tray icon")
        self.set_content_width(620)
        self.set_content_height(470)
        self._on_choose = on_choose
        self._labels = dict(config.TRAY_STYLES)
        self.choices: dict[str, Gtk.FlowBoxChild] = {}
        self.markers: dict[str, Gtk.Image] = {}
        self.pictures: list[Gtk.Picture] = []

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        content.set_margin_top(18)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)
        content.append(self._label(
            f"Preview at {TRAY_PREVIEW_BATTERY}% battery. "
            "Use arrow keys to move, Enter to choose and Esc to cancel.",
            "row-sub", wrap=True,
        ))

        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.flow.set_activate_on_single_click(True)
        self.flow.set_homogeneous(True)
        self.flow.set_max_children_per_line(4)
        self.flow.set_min_children_per_line(2)
        self.flow.set_row_spacing(8)
        self.flow.set_column_spacing(8)
        self.flow.set_valign(Gtk.Align.START)
        self.flow.set_focusable(True)
        self.flow.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Tray icon styles"],
        )

        for key, label in config.TRAY_STYLES:
            texture = _tray_texture(key, 32, color_mode, status_colors)
            picture = Gtk.Picture()
            picture.set_size_request(32, 32)
            picture.set_can_shrink(False)
            picture.set_content_fit(Gtk.ContentFit.CONTAIN)
            picture.set_halign(Gtk.Align.CENTER)
            _tray_sample_background(picture, color_mode)
            picture.set_can_target(False)
            if texture is not None:
                picture.set_paintable(texture)
            picture.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
            self.pictures.append(picture)

            name = Gtk.Label(
                label=label,
                xalign=0.5,
                justify=Gtk.Justification.CENTER,
                wrap=True,
            )
            name.add_css_class("tray-choice-label")
            name.set_can_target(False)
            name.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            tile.set_valign(Gtk.Align.CENTER)
            tile.append(picture)
            tile.append(name)

            marker = Gtk.Image(icon_name="object-select-symbolic")
            marker.add_css_class("tray-choice-check")
            marker.set_halign(Gtk.Align.END)
            marker.set_valign(Gtk.Align.START)
            marker.set_margin_top(4)
            marker.set_margin_end(4)
            marker.set_visible(False)
            marker.set_can_target(False)
            marker.set_accessible_role(Gtk.AccessibleRole.PRESENTATION)

            overlay = Gtk.Overlay()
            overlay.set_child(tile)
            overlay.add_overlay(marker)

            child = Gtk.FlowBoxChild()
            child.add_css_class("tray-choice")
            child.set_focusable(True)
            child.set_child(overlay)
            child.update_property([Gtk.AccessibleProperty.LABEL], [label])
            self.choices[key] = child
            self.markers[key] = marker
            self.flow.append(child)

        self._handlers = [
            (self.flow, self.flow.connect("selected-children-changed", self._on_selection_changed)),
            (self.flow, self.flow.connect("child-activated", self._on_child_activated)),
            (self, self.connect("map", self._on_map)),
        ]

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.set_child(self.flow)
        content.append(scroller)
        toolbar.set_content(content)
        self.set_child(toolbar)

        initial = self.choices.get(current_style)
        if initial is None:
            initial = next(iter(self.choices.values()))
        self.flow.select_child(initial)
        self._on_selection_changed(self.flow)

        escape = Gtk.EventControllerKey.new()
        escape.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._handlers.append((escape, escape.connect("key-pressed", self._on_key)))
        self.add_controller(escape)

    def release_handlers(self) -> None:
        """Break GObject references to this one-use dialog after close."""
        for widget, handler in self._handlers:
            widget.disconnect(handler)
        self._handlers.clear()

    @staticmethod
    def _label(text: str, css: str | None = None, wrap: bool = False) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0.0)
        label.set_wrap(wrap)
        if css:
            label.add_css_class(css)
        return label

    def _on_selection_changed(self, _flow) -> None:
        selected = self.flow.get_selected_children()
        selected_child = selected[0] if selected else None
        for key, child in self.choices.items():
            active = child is selected_child
            self.markers[key].set_visible(active)
            if active:
                child.add_css_class("selected")
            else:
                child.remove_css_class("selected")
            label = self._labels[key]
            child.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [f"{label}, selected" if active else label],
            )

    def _on_child_activated(self, _flow, child) -> None:
        for key, candidate in self.choices.items():
            if candidate is child:
                self._on_choose(key)
                break
        self.close()

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            focus = self.get_focus()
            if focus is not None and not (
                focus is self.flow or focus.is_ancestor(self.flow)
            ):
                return False
            selected = self.flow.get_selected_children()
            if selected:
                self._on_child_activated(self.flow, selected[0])
            return True
        return False

    def _on_map(self, *_args) -> None:
        GLib.idle_add(self._focus_selected)

    def _focus_selected(self) -> bool:
        selected = self.flow.get_selected_children()
        if selected and selected[0].get_mapped():
            selected[0].grab_focus()
        elif self.flow.get_mapped():
            self.flow.grab_focus()
        return False


class MainWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        worker,
        initial_page: str | None = None,
        profile_service=None,
    ) -> None:
        super().__init__(title="ATK Control")
        self.worker = worker
        self._profile_service = profile_service
        self._profile_names_key: tuple[str | None, tuple[str, ...]] | None = None
        self._profile_entries_loading = False
        # These widgets are created when the app supplies a profile service.
        # Older embedders and tests can still build the window without it.
        self.profile_local_box: Gtk.Box | None = None
        self.profile_name_entries: list[Gtk.Entry] = []
        self.profile_name_active_labels: list[Gtk.Label] = []
        self.profile_identity_box: Gtk.Box | None = None
        self.profile_identity_label: Gtk.Label | None = None
        self.profile_names_note: Gtk.Label | None = None
        self.profile_save_names: Gtk.Button | None = None
        self._state: MouseState | None = None
        self._caps_snapshot: devices.Capabilities | None = None
        self._connected = False
        self._showing_last = False
        self._link_known = False
        self._loading = False
        self._range_probe_key: tuple[object, ...] | None = None
        self._reverting_switch: Gtk.Switch | None = None
        self._angle_timer = 0
        self._angle_pending: tuple[int, bool, RequestGuard | None] | None = None
        self._dpi_timers: dict[tuple[int, str], int] = {}
        self._dpi_last: dict[tuple[int, str], int] = {}
        self._dpi_pending: dict[int, tuple[int, int]] = {}
        self._dpi_sync_target: tuple[int | None, int | None, int | None, int | None] | None = None
        self._dpi_guards: dict[int, RequestGuard | None] = {}
        self._color_timers: dict[int, int] = {}
        self._color_guards: dict[int, RequestGuard | None] = {}
        self._state_generation: int | None = None
        preferences = config.load()
        self._tray_style = preferences["tray_icon_style"]
        self._tray_color_mode = preferences["tray_color_mode"]
        self._tray_status_colors = preferences["tray_status_colors"]
        self._updating_tray_appearance = False
        self._tray_chooser: TrayStyleChooser | None = None
        self._last_page = initial_page or "overview"
        self.metric_buttons: dict[str, Gtk.Button | Gtk.MenuButton] = {}
        self.metric_labels: dict[str, str] = {}
        self._button_action_keys = BUTTON_ACTION_ORDER + ("custom",)
        self._last_state_signature: tuple[object, ...] | None = None
        self._last_device_signature: tuple[object, ...] | None = None
        self._permission_dialog: Adw.AlertDialog | None = None
        self.game_profiles_page: GameProfilesPage | None = None
        self.game_session: Any = None
        self.game_detection: Any = None

        self.set_default_size(1080, 820)
        self.set_size_request(860, 620)
        self.set_title("ATK Control")
        self._install_css()
        self.connect("realize", self._watch_palette)
        self.connect("unrealize", self._unwatch_palette)
        self._build_actions()
        self._build_ui()
        self._select_page(initial_page or "overview")

    # ------------------------------------------------------------------ css
    def _install_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _watch_palette(self, *_args) -> None:
        style = Adw.StyleManager.get_for_display(self.get_display())
        self._palette_handlers = (
            style.connect("notify::dark", self._update_palette),
            style.connect("notify::high-contrast", self._update_palette),
        )
        self._update_palette(style)

    def _unwatch_palette(self, *_args) -> None:
        style = Adw.StyleManager.get_for_display(self.get_display())
        for handler in self._palette_handlers:
            style.disconnect(handler)

    def _update_palette(self, style: Adw.StyleManager, *_args) -> None:
        if style.get_high_contrast():
            self.add_css_class("high-contrast")
        else:
            self.remove_css_class("high-contrast")
        if style.get_dark() or style.get_high_contrast():
            self.remove_css_class("soft-light")
        else:
            self.add_css_class("soft-light")

    def _build_actions(self) -> None:
        action = Gio.SimpleAction.new("save-report", None)
        action.connect("activate", lambda *_: self._save_report())
        self.add_action(action)
        support = Gio.SimpleAction.new("open-support", None)
        support.connect("activate", lambda *_: self._open_support())
        self.add_action(support)

    # ------------------------------------------------------------- permissions
    RULE_NAME = "71-atk-control.rules"

    @staticmethod
    def _permission_rule_path() -> Path:
        return config.data_dir() / "udev" / MainWindow.RULE_NAME

    def _permission_manual_text(self, flatpak: bool) -> str:
        rule = self._permission_rule_path()
        portable = flatpak or bool(os.environ.get("APPIMAGE"))
        if portable:
            source = self.RULE_NAME
            prefix = (
                "# Save the rule file, open a terminal in the folder where "
                "you saved it, then run:\n"
            )
        elif rule.is_file():
            source = str(rule)
            prefix = ""
        else:
            source = self.RULE_NAME
            prefix = (
                "# Save or download the rule file, open a terminal in that "
                "folder, then run:\n"
            )
        commands = (
            f"sudo install -Dm644 {shlex.quote(source)} "
            f"/etc/udev/rules.d/{self.RULE_NAME}\n"
            "sudo udevadm control --reload-rules && "
            "sudo udevadm trigger --subsystem-match=hidraw"
        )
        return prefix + commands

    def _permission_content(self, flatpak: bool, include_fix: bool,
                            detail: str = "") -> Gtk.Widget:
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        content.set_size_request(520, -1)
        why = (
            "ATK Control found an ATK/VXE receiver, but Linux will not let this "
            "user open its hidraw device. The node is normally owned by root; "
            "the udev rule grants access to the active local user."
        )
        content.append(self._label(why, "row-sub", wrap=True))
        if detail:
            content.append(self._label(detail, "row-sub", wrap=True))
        rule_exists = self._permission_rule_path().is_file()
        portable = flatpak or bool(os.environ.get("APPIMAGE"))
        if flatpak:
            content.append(self._label(
                "Flatpak cannot install host udev rules. Save the rule file below, "
                "then run these commands from the folder where you saved it:",
                "row-sub", wrap=True,
            ))
        elif portable:
            if include_fix and shutil.which("pkexec"):
                portable_text = (
                    "Use Fix permissions below for automatic installation. "
                    "Otherwise save the rule file below and run these commands "
                    "from that folder:"
                )
            else:
                portable_text = (
                    "This AppImage cannot keep its bundled rule path once it "
                    "closes. Save the rule file below, then run these commands "
                    "from that folder:"
                )
            content.append(self._label(portable_text, "row-sub", wrap=True))
        elif rule_exists and include_fix and shutil.which("pkexec"):
            content.append(self._label(
                "Use Fix permissions below, or run these commands in a terminal:",
                "row-sub", wrap=True,
            ))
        elif rule_exists:
            content.append(self._label(
                "Automatic installation is unavailable. Run these commands "
                "in a terminal:",
                "row-sub", wrap=True,
            ))
        else:
            content.append(self._label(
                "The bundled rule file was not found. Save or download it, then "
                "run these commands from that folder:",
                "row-sub", wrap=True,
            ))

        commands = Gtk.TextView()
        commands.set_editable(False)
        commands.set_cursor_visible(False)
        commands.set_monospace(True)
        commands.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        commands.get_buffer().set_text(self._permission_manual_text(flatpak))
        commands.add_css_class("permission-commands")
        content.append(commands)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        copy = Gtk.Button(label="Copy commands")
        copy.add_css_class("pill")
        copy.connect("clicked", lambda *_: self._copy_permission_commands(flatpak))
        actions.append(copy)

        if rule_exists:
            save = Gtk.Button(label="Save rule file")
            save.add_css_class("pill")
            save.connect("clicked", lambda *_: self._save_permission_rule())
            actions.append(save)
        if flatpak or not rule_exists:
            link = Gtk.LinkButton(
                uri=f"{config.REPO_URL}/raw/main/data/udev/{self.RULE_NAME}",
                label="Open the rule on GitHub",
            )
            actions.append(link)
        if (
            not flatpak and not portable and rule_exists
            and include_fix and shutil.which("pkexec")
        ):
            content.append(self._label(
                "The Fix permissions button asks for one administrator password "
                "and installs only the udev rule; it never starts the GUI as root.",
                "row-sub", wrap=True,
            ))

        rescan = Gtk.Button(label="Rescan")
        rescan.add_css_class("pill")
        rescan.connect("clicked", lambda *_: self._rescan_permissions())
        actions.append(rescan)
        content.append(actions)
        return content

    def show_permission_dialog(self) -> None:
        if self._permission_dialog is not None:
            if self._permission_dialog.get_visible():
                return
            self._permission_dialog = None
        flatpak = config.in_flatpak()
        path = getattr(self.worker, "permission_path", None) or "the mouse's hidraw device"
        dialog = Adw.AlertDialog(
            heading="Mouse found, but Linux is blocking access",
            body=f"ATK Control found an ATK/VXE receiver at {path}.",
        )
        dialog.set_extra_child(self._permission_content(flatpak, include_fix=True))
        dialog.add_response("close", "Close")
        dialog.set_close_response("close")
        if not flatpak and shutil.which("pkexec"):
            dialog.add_response("fix", "Fix permissions")
            dialog.set_response_appearance("fix", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("closed", self._permission_dialog_closed)
        self._permission_dialog = dialog
        dialog.choose(self, None, self._permission_dialog_done)

    def _permission_dialog_closed(self, *_args) -> None:
        self._permission_dialog = None

    def _permission_dialog_done(self, dialog, result) -> None:
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            return
        if response == "fix":
            self._start_permission_fix()

    def _show_manual_permissions(self, detail: str) -> None:
        dialog = Adw.AlertDialog(
            heading="Install the udev rule manually",
            body="The automatic permission fix did not complete.",
        )
        dialog.set_extra_child(self._permission_content(
            config.in_flatpak(), include_fix=False, detail=detail,
        ))
        dialog.add_response("close", "Close")
        dialog.set_close_response("close")
        dialog.present(self)

    def _copy_permission_commands(self, flatpak: bool) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            self.toast("The clipboard is not available.")
            return
        display.get_clipboard().set(self._permission_manual_text(flatpak))
        self.toast("Commands copied.")

    def _save_permission_rule(self) -> None:
        source = self._permission_rule_path()
        if not source.is_file():
            self.toast(f"Could not save the udev rule: {source} is missing")
            return
        dialog = Gtk.FileDialog()
        dialog.set_title("Save ATK Control udev rule")
        dialog.set_initial_name(self.RULE_NAME)
        dialog.save(self, None, self._permission_rule_saved, source)

    def _permission_rule_saved(self, dialog, result, source: Path) -> None:
        try:
            gfile = dialog.save_finish(result)
        except GLib.Error:
            return
        if gfile is None or not gfile.get_path():
            return
        target = Path(gfile.get_path())
        try:
            target.write_bytes(source.read_bytes())
        except OSError as exc:
            self.toast(f"Could not save the udev rule: {exc}")
            return
        self.toast(f"Saved {target.name}")

    def _rescan_permissions(self) -> None:
        if self._permission_dialog is not None:
            self._permission_dialog.close()
        self.worker.retry()

    def _start_permission_fix(self) -> None:
        if config.in_flatpak():
            self._show_manual_permissions("Flatpak cannot modify host udev rules.")
            return
        if shutil.which("pkexec") is None:
            self._show_manual_permissions("pkexec is not installed.")
            return
        source = self._permission_rule_path()
        if not source.is_file():
            self._show_manual_permissions(f"The bundled rule was not found at {source}.")
            return
        self.toast("Waiting for the permission prompt…")
        threading.Thread(
            target=self._run_permission_fix,
            args=(source,),
            name="atk-udev-fix",
            daemon=True,
        ).start()

    def _run_permission_fix(self, source: Path) -> None:
        # Read the rule before pkexec prompts.  The text is embedded in the
        # root command; do not hand root a user-writable file path.  That
        # closes the window where another process could replace a /tmp copy
        # while the password prompt is open.
        try:
            rule_text = source.read_text(encoding="utf-8")
            result = subprocess.run(
                ["pkexec", "sh", "-c", udev_install_script(rule_text), "sh"],
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            GLib.idle_add(self._permission_fix_done, 1, str(exc))
            return
        detail = (result.stderr or "").strip()
        GLib.idle_add(self._permission_fix_done, result.returncode, detail)

    def _permission_fix_done(self, returncode: int, detail: str) -> bool:
        if returncode == 0:
            self.toast("Permission rule installed. Replug the receiver, then press Rescan.")
            self.worker.retry()
        else:
            message = detail or "The permission prompt was cancelled or failed."
            self._show_manual_permissions(message)
        return False

    # ------------------------------------------------------------------- ui
    @staticmethod
    def _label(text: str, css: str | None = None, xalign: float = 0.0,
               wrap: bool = False) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=xalign)
        label.set_wrap(wrap)
        if css:
            label.add_css_class(css)
        return label

    @staticmethod
    def _set_a11y_label(widget: Gtk.Widget, label: str) -> None:
        """Give a control a name that does not depend on visual adjacency."""
        widget.update_property([Gtk.AccessibleProperty.LABEL], [label])

    def _card(self, title: str | None = None, subtitle: str | None = None):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13)
        card.add_css_class("card")
        if title:
            head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head.append(self._label(title, "card-title"))
            if subtitle:
                head.append(self._label(subtitle, "row-sub", wrap=True))
            card.append(head)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        card.append(body)
        return card, body

    def _setting_row(self, title: str, subtitle: str, suffix: Gtk.Widget,
                     row: Gtk.Widget | None = None) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        box.set_valign(Gtk.Align.CENTER)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)
        text.append(self._label(title, "row-title"))
        if subtitle:
            text.append(self._label(subtitle, "row-sub", wrap=True))
        box.append(text)
        suffix.set_valign(Gtk.Align.CENTER)
        self._set_a11y_label(suffix, title)
        box.append(suffix)
        if row is not None:
            row.append(box)
        return box

    def _page(self, title: str, subtitle: str = ""):
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(920)
        clamp.set_tightening_threshold(680)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        root.set_margin_top(26)
        root.set_margin_bottom(34)
        root.set_margin_start(28)
        root.set_margin_end(28)
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        heading.append(self._label(title, "page-title"))
        if subtitle:
            heading.append(self._label(subtitle, "page-sub", wrap=True))
        root.append(heading)
        clamp.set_child(root)
        scroller.set_child(clamp)
        return scroller, root

    def _build_ui(self) -> None:
        self.toast_overlay = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header_title = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header_title.append(BrandMark(24))
        header_title.append(self._label("ATK CONTROL", "brand-sub"))
        header.set_title_widget(header_title)

        self.header_model = self._label("NO MOUSE", "header-device")
        self.header_model.set_valign(Gtk.Align.CENTER)
        header.pack_start(self.header_model)

        self.header_status = self._label("OFFLINE", "status-pill offline")
        self.header_status.set_valign(Gtk.Align.CENTER)
        self.header_status.set_margin_start(6)
        self.header_status.set_margin_end(6)

        refresh = Gtk.Button(icon_name="view-refresh-symbolic")
        refresh.set_tooltip_text("Refresh device state")
        self._set_a11y_label(refresh, "Refresh device state")
        refresh.connect("clicked", lambda *_: self.worker.refresh())

        menu_button = Gtk.MenuButton()
        menu_button.set_icon_name("open-menu-symbolic")
        menu_button.set_tooltip_text("Main menu")
        self._set_a11y_label(menu_button, "Main menu")
        menu_button.set_menu_model(self._build_menu())
        header.pack_end(menu_button)
        header.pack_end(refresh)
        header.pack_end(self.header_status)

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        root.append(self._build_sidebar())

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content.set_hexpand(True)
        self.notice = Gtk.Revealer()
        notice_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        notice_box.add_css_class("notice")
        notice_box.set_margin_top(10)
        notice_box.set_margin_start(22)
        notice_box.set_margin_end(22)
        self.notice_label = self._label("Waiting for an ATK/VXE mouse…", None, wrap=True)
        self.notice_label.set_hexpand(True)
        notice_box.append(self.notice_label)
        self.notice.set_child(notice_box)
        self.notice.set_reveal_child(False)
        content.append(self.notice)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(170)
        self.stack.set_vexpand(True)
        self.stack.add_named(self._build_overview(), "overview")
        self.stack.add_named(self._build_buttons(), "buttons")
        self.stack.add_named(self._build_performance(), "performance")
        self.stack.add_named(self._build_dpi(), "dpi")
        self.stack.add_named(self._build_lighting(), "lighting")
        self.stack.add_named(self._build_device(), "device")
        self.stack.add_named(self._build_preferences(), "preferences")
        self.stack.add_named(self._build_empty(), "empty")
        content.append(self.stack)
        root.append(content)
        self.toast_overlay.set_child(root)
        toolbar.add_top_bar(header)
        toolbar.set_content(self.toast_overlay)
        self.set_content(toolbar)

    def _build_menu(self):
        menu = Gio.Menu()
        menu.append("Refresh", "app.refresh")
        style_menu = Gio.Menu()
        for key, label in config.TRAY_STYLES:
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value("app.tray-style", GLib.Variant.new_string(key))
            style_menu.append_item(item)
        menu.append_submenu("Tray icon", style_menu)
        menu.append("Autostart at login", "app.autostart")
        menu.append("Save support report", "win.save-report")
        menu.append("Request support", "win.open-support")
        menu.append("Open ATK HUB", "app.web-driver")
        menu.append("About ATK Control", "app.about")
        menu.append("Quit", "app.quit")
        return menu

    def _build_empty(self) -> Gtk.Widget:
        page = Adw.StatusPage()
        page.set_title("Connect your ATK/VXE mouse")
        # The symbolic variant is a 16 px asset and becomes blurry at the
        # status-page size.  Use the 128 px full-colour mouse icon instead.
        page.set_icon_name("input-mouse")
        self.empty_description = (
            "Plug in a receiver or USB cable, then retry detection."
        )
        page.set_description(self.empty_description)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.CENTER)
        fix = Gtk.Button(label="Fix permissions")
        fix.add_css_class("suggested-action")
        fix.set_tooltip_text(
            "Install the udev rule so this user can open the mouse's hidraw device."
        )
        fix.connect("clicked", lambda *_: self.show_permission_dialog())
        fix.set_visible(False)
        self.empty_permission_button = fix
        retry = Gtk.Button(label="Retry detection")
        retry.add_css_class("pill")
        retry.connect("clicked", lambda *_: self.worker.retry())
        save = Gtk.Button(label="Save support report")
        save.add_css_class("pill")
        save.connect("clicked", lambda *_: self._save_report())
        support = Gtk.Button(label="Request support")
        support.add_css_class("pill")
        support.connect("clicked", lambda *_: self._open_support())
        actions.append(fix)
        actions.append(retry)
        actions.append(save)
        actions.append(support)
        page.set_child(actions)
        self.empty_page = page
        return page

    def _build_sidebar(self) -> Gtk.Widget:
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        sidebar.add_css_class("sidebar")
        sidebar.set_size_request(224, -1)
        sidebar.set_hexpand(False)

        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        nav.set_margin_top(16)
        nav.set_margin_start(10)
        nav.set_margin_end(10)
        self.nav_buttons: dict[str, Gtk.Button] = {}
        self._nav_labels: dict[str, str] = {}
        for key, title, icon in (
            ("overview", "Overview", "go-home-symbolic"),
            ("buttons", "Buttons", "input-mouse-symbolic"),
            ("performance", "Performance", "speedometer-symbolic"),
            ("dpi", "DPI", "zoom-in-symbolic"),
            ("lighting", "Lighting", "display-brightness-symbolic"),
            ("device", "Device", "preferences-system-symbolic"),
            ("game_profiles", "Game Profiles", "applications-games-symbolic"),
            ("preferences", "Preferences", "emblem-system-symbolic"),
        ):
            if key in ("buttons", "game_profiles"):
                divider = Gtk.Separator()
                divider.set_margin_top(8)
                divider.set_margin_bottom(8)
                divider.set_margin_start(10)
                divider.set_margin_end(10)
                nav.append(divider)
            button = Gtk.Button()
            button.add_css_class("nav-button")
            child = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            if key == "performance":
                theme = Gtk.IconTheme.get_for_display(self.get_display())
                if not theme.has_icon(icon):
                    icon = "utilities-system-monitor-symbolic"
            child.append(Gtk.Image.new_from_icon_name(icon))
            child.append(self._label(title, None))
            if key == "game_profiles":
                child.append(self._label("Beta", "beta-tag"))
            button.set_child(child)
            self._set_a11y_label(
                button, f"{title}, Beta" if key == "game_profiles" else title
            )
            button.connect("clicked", lambda _b, page=key: self._select_page(page))
            self.nav_buttons[key] = button
            self._nav_labels[key] = title
            nav.append(button)
        sidebar.append(nav)

        spacer = Gtk.Box()
        spacer.set_vexpand(True)
        sidebar.append(spacer)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("sidebar-card")
        card.set_margin_start(12)
        card.set_margin_end(12)
        card.set_margin_bottom(14)
        self.sidebar_device = self._label("NO DEVICE", "sidebar-device", wrap=True)
        self.sidebar_link = self._label("Plug in a receiver", "sidebar-link", wrap=True)
        self.sidebar_link.set_ellipsize(Pango.EllipsizeMode.END)
        self.sidebar_link.set_max_width_chars(20)
        self.sidebar_battery = self._label("—", "metric-value")
        self.sidebar_battery.set_halign(Gtk.Align.START)
        card.append(self.sidebar_device)
        card.append(self.sidebar_battery)
        card.append(self.sidebar_link)
        sidebar.append(card)
        version = self._label(f"v{config.VERSION}", "footer-note")
        version.set_margin_start(18)
        version.set_margin_bottom(14)
        sidebar.append(version)
        return sidebar

    def _select_page(self, page: str, remember: bool = True) -> None:
        if page not in self.nav_buttons:
            return
        if not self.nav_buttons[page].get_sensitive():
            return
        if page == "game_profiles":
            self._ensure_game_profiles_page()
        previous = self.stack.get_visible_child_name()
        raw_reports = getattr(self, "include_raw_report", None)
        if previous == "device" and page != "device" and raw_reports is not None:
            raw_reports.set_active(False)
        if remember:
            self._last_page = page
        if page == "overview" and not self._connected and self._link_known and not self._showing_last:
            self.stack.set_visible_child_name("empty")
        else:
            self.stack.set_visible_child_name(page)
        for key, button in self.nav_buttons.items():
            if key == page:
                button.add_css_class("active")
            else:
                button.remove_css_class("active")
            title = self._nav_labels.get(key, key)
            label = f"{title}, Beta" if key == "game_profiles" else title
            if key == page:
                label += ", current page"
            self._set_a11y_label(button, label)
        if page == "performance" and previous != "performance" and not self._loading:
            self._request_range_probe(force=True)

    def _ensure_game_profiles_page(self) -> "GameProfilesPage":
        """Build Game Profiles only when it is first opened."""
        if self.game_profiles_page is not None:
            return self.game_profiles_page
        from .game_profiles_ui import GameProfilesPage

        page = GameProfilesPage(self)
        self.stack.add_named(page.widget, "game_profiles")
        self.game_profiles_page = page
        return page

    def _request_range_probe(self, *, force: bool = False) -> None:
        """Read the V1 range switch only when its page is actually on screen."""
        state = self._state
        if (
            state is None
            or not self._connected
            or self._loading
            or self.stack.get_visible_child_name() != "performance"
            or state.read_only
            or state.telemetry_only
        ):
            return
        access = state.feature_access.get("ultra_long_range")
        reason = state.feature_reasons.get("ultra_long_range")
        if access in ("read-only", "writable"):
            eligible = True
        elif access == "unavailable" and reason in ("not probed yet", "no valid response"):
            eligible = True
        else:
            eligible = False
        if not eligible:
            return
        if not force and state.ultra_long_range_checked:
            return
        generation = self._worker_generation()
        if generation is None or not hasattr(self.worker, "submit"):
            return
        key = (generation, state.cid, state.mid, state.profile, state.firmware)
        if not force and key == self._range_probe_key:
            return
        self._range_probe_key = key
        self.worker.submit("probe_ultra_long_range", key="ultra_long_range_probe")

    # -------------------------------------------------------------- overview
    def _build_overview(self) -> Gtk.Widget:
        page, root = self._page("Overview")
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        hero.add_css_class("hero-card")
        hero.append(MouseIllustration())
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        left.set_hexpand(True)
        self.hero_model = self._label("No mouse connected", "hero-model", wrap=True)
        self.hero_sub = self._label("Waiting for a receiver", "hero-sub", wrap=True)
        left.append(self.hero_model)
        left.append(self.hero_sub)
        value_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.battery_big = self._label("—", "battery-number")
        self.battery_big.set_valign(Gtk.Align.END)
        self.battery_suffix = self._label("%", "battery-suffix")
        self.battery_suffix.set_valign(Gtk.Align.END)
        self.battery_suffix.set_margin_bottom(16)
        value_row.append(self.battery_big)
        value_row.append(self.battery_suffix)
        left.append(value_row)
        self.hero_charging = self._label("BATTERY", "hero-badge")
        self.hero_charging.add_css_class("power-status")
        self.hero_charging.set_valign(Gtk.Align.END)
        self.hero_charging.set_margin_bottom(21)
        self.hero_charging.set_margin_start(8)
        value_row.append(self.hero_charging)
        self.battery_rail = BatteryRail()
        left.append(self.battery_rail)
        left.set_valign(Gtk.Align.CENTER)
        hero.append(left)
        hero.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right.set_valign(Gtk.Align.CENTER)
        right.set_size_request(112, -1)
        self.hero_link = self._label("OFFLINE", "hero-badge")
        self.hero_link.set_halign(Gtk.Align.START)
        right.append(self.hero_link)
        right.append(self._label("LINK", "eyebrow"))
        self.hero_receiver = self._label("—", "mono")
        self.hero_receiver.set_max_width_chars(20)
        self.hero_receiver.set_wrap(True)
        self.hero_receiver.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        right.append(self.hero_receiver)
        right.append(self._label("FIRMWARE", "eyebrow"))
        self.hero_firmware = self._label("—", "mono")
        right.append(self.hero_firmware)
        right.append(self._label("SENSOR", "eyebrow"))
        self.hero_sensor = self._label("—", "mono")
        right.append(self.hero_sensor)
        hero.append(right)
        root.append(hero)

        metrics = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        metrics.set_homogeneous(True)
        self.metric_values: dict[str, Gtk.Label] = {}
        self.metric_dpi = self._metric("DPI", "dpi", "dpi")
        self.metric_polling = self._metric("POLLING RATE", "polling", "performance")
        self.metric_profile = self._metric("ONBOARD PROFILE", "profile")
        self.metric_values["profile"].set_ellipsize(Pango.EllipsizeMode.END)
        self.metric_values["profile"].set_max_width_chars(18)
        for widget in (self.metric_dpi, self.metric_polling, self.metric_profile):
            metrics.append(widget)
        self.metrics = metrics
        root.append(metrics)

        quick, body = self._card()
        head = Gtk.Box(spacing=8)
        title = self._label("Quick settings", "card-title")
        title.set_hexpand(True)
        head.append(title)
        more = Gtk.Button(label="Performance ›")
        more.add_css_class("flat")
        more.connect("clicked", lambda *_: self._select_page("performance"))
        self.overview_more = more
        head.append(more)
        body.set_spacing(12)
        body.append(head)
        self.dash_motion = Gtk.Switch()
        self.dash_motion.connect("notify::active", lambda w, _p: self._toggle("motion_sync", w, "dash"))
        self.dash_motion_row = self._setting_row(
            "Motion Sync", "Syncs sensor readings with USB reports.", self.dash_motion, body
        )
        self.motion_divider = Gtk.Separator()
        body.append(self.motion_divider)
        self.dash_ripple = Gtk.Switch()
        self.dash_ripple.connect("notify::active", lambda w, _p: self._toggle("ripple", w, "dash"))
        self.dash_ripple_row = self._setting_row(
            "Ripple control", "Reduces cursor jitter.", self.dash_ripple, body
        )
        self.tracking_divider = Gtk.Separator()
        body.append(self.tracking_divider)
        self.dash_line = Gtk.Switch()
        self.dash_line.connect("notify::active", lambda w, _p: self._toggle("straight_line", w, "dash"))
        self.dash_line_row = self._setting_row(
            "Straight-line correction", "Helps you draw straight lines.", self.dash_line, body
        )
        self.quick_card = quick
        root.append(quick)
        return page

    def _metric(self, title: str, key: str, page: str | None = None) -> Gtk.Button | Gtk.MenuButton:
        button: Gtk.Button | Gtk.MenuButton
        if page is None:
            button = Gtk.MenuButton()
            button.add_css_class("profile-picker")
            self.profile_picker = button
            popover = Gtk.Popover()
            options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            self.profile_options = []
            for slot in range(1, PROFILE_COUNT + 1):
                choice = Gtk.Button(label=default_profile_name(slot))
                choice.add_css_class("flat")
                choice.connect("clicked", lambda _, n=slot: self._pick_profile(n))
                options.append(choice)
                self.profile_options.append(choice)
            popover.set_child(options)
            button.set_popover(popover)
        else:
            button = Gtk.Button()
            button.add_css_class("metric-button")
            button.connect("clicked", lambda *_: self._select_page(page))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        head = Gtk.Box(spacing=4)
        label = self._label(title, "metric-label")
        label.set_hexpand(True)
        head.append(label)
        arrow = "pan-down-symbolic" if key == "profile" else "go-next-symbolic"
        head.append(Gtk.Image.new_from_icon_name(arrow))
        box.append(head)
        value_label = self._label("—", "metric-value")
        self.metric_values[key] = value_label
        box.append(value_label)
        button.set_child(box)
        self.metric_buttons[key] = button
        self.metric_labels[key] = title
        self._update_metric_a11y(key)
        return button

    def _update_metric_a11y(self, key: str) -> None:
        title = self.metric_labels[key]
        value = self.metric_values[key].get_text()
        action = ", switch profile" if key == "profile" else ""
        self._set_a11y_label(self.metric_buttons[key], f"{title}: {value}{action}")

    # ---------------------------------------------------------------- buttons
    def _build_buttons(self) -> Gtk.Widget:
        page, root = self._page(
            "Buttons",
            "Changes apply immediately to the active profile.",
        )
        card, body = self._card()
        self.button_rows: list[dict] = []
        labels = [BUTTON_ACTIONS[key][3] for key in BUTTON_ACTION_ORDER] + ["Custom / unsupported"]
        for index, name in enumerate(("Left button", "Right button", "Middle button",
                                      "Back button", "Forward button", "Bottom button")):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            title = self._label(name, "row-title")
            title.set_hexpand(True)
            row.append(title)
            dropdown = Gtk.DropDown.new_from_strings(labels)
            dropdown.set_size_request(210, -1)
            self._set_a11y_label(dropdown, f"{name} assignment")
            dropdown.connect(
                "notify::selected",
                lambda widget, _param, i=index: self._button_selected(i, widget),
            )
            row.append(dropdown)
            body.append(row)
            self.button_rows.append({"row": row, "dropdown": dropdown, "title": title})
        self.button_readonly_note = self._label(
            "Button assignments are read-only on this mouse. Use ATK HUB to change them.",
            "row-sub", wrap=True,
        )
        self.button_readonly_note.set_visible(False)
        body.append(self.button_readonly_note)
        reset = Gtk.Button(label="Restore default assignments")
        reset.add_css_class("pill")
        reset.set_halign(Gtk.Align.START)
        reset.connect("clicked", lambda *_: self._confirm_button_reset())
        self.reset_buttons_button = reset
        body.append(reset)
        root.append(card)

        macros, macros_body = self._card(
            "Macros and shortcuts",
            "Custom assignments stay in place until you replace or reset them.",
        )
        hub = Gtk.Button(label="Open ATK HUB for macros")
        hub.add_css_class("pill")
        hub.set_halign(Gtk.Align.START)
        hub.connect("clicked", lambda *_: self.get_application().activate_action("web-driver", None))
        macros_body.append(hub)
        root.append(macros)
        return page

    def _button_selected(self, index: int, dropdown: Gtk.DropDown) -> None:
        if self._loading:
            return
        selected = dropdown.get_selected()
        if selected < 0 or selected >= len(self._button_action_keys):
            return
        action = self._button_action_keys[selected]
        if action == "custom":
            state = self._state
            if state is not None:
                self._loading = True
                try:
                    self._update_buttons(state)
                finally:
                    self._loading = False
            return
        state = self._state
        if state is not None and removes_last_left_click(state.buttons, index, action):
            self._confirm_left_click_removal(index, action)
            return
        self._submit_edit(
            "button", index, action, key=f"button:{index}", guard=self._request_guard(),
        )

    def _confirm_left_click_removal(self, index: int, action: str) -> None:
        label = BUTTON_ACTIONS[action][3] if action in BUTTON_ACTIONS else action
        dialog = Adw.AlertDialog(
            heading="Remove the only Left click?",
            body=f"No other button is mapped to Left click. After this change to "
                 f"\u201c{label}\u201d you may not be able to click with this mouse. "
                 "To undo it, use the keyboard or run `atkctl button 1 left`.",
        )
        dialog.add_response("cancel", "Keep Left click")
        dialog.add_response("apply", "Change anyway")
        dialog.set_response_appearance("apply", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        guard = self._request_guard()
        dialog.choose(
            self, None,
            lambda dlg, result: self._left_click_removal_done(dlg, result, index, action, guard),
        )

    def _left_click_removal_done(self, dialog, result, index: int, action: str, guard) -> None:
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            response = "cancel"
        if response == "apply":
            self._submit_edit("button", index, action, True, key=f"button:{index}", guard=guard)
            return
        # Put the dropdown back without re-triggering _button_selected.
        if self._state is not None:
            self._loading = True
            try:
                self._update_buttons(self._state)
            finally:
                self._loading = False

    def _confirm_button_reset(self) -> None:
        dialog = Adw.AlertDialog(
            heading="Restore default button assignments?",
            body="This resets all button assignments on the current profile, including "
                 "custom shortcuts and macros. ATK Control cannot restore those assignments.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("reset", "Restore defaults")
        dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        guard = self._request_guard()
        dialog.choose(self, None, lambda dlg, result: self._button_reset_done(dlg, result, guard))

    def _button_reset_done(self, dialog, result, guard) -> None:
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            return
        if response == "reset":
            self._submit_edit("buttons_reset", key="buttons_reset", guard=guard)

    def _update_buttons(self, state: MouseState) -> None:
        editable = bool(state.supports_button_remap and not state.read_only)
        self.button_readonly_note.set_visible(not editable)
        self.reset_buttons_button.set_sensitive(
            editable and (not state.feature_access or state.can_write("buttons_reset")))
        self.reset_buttons_button.set_tooltip_text(state.feature_reasons.get("buttons_reset"))
        for index, widgets in enumerate(self.button_rows):
            if index >= len(state.buttons):
                widgets["row"].set_visible(False)
                continue
            widgets["row"].set_visible(True)
            button = state.buttons[index]
            widgets["dropdown"].set_sensitive(editable and button.readable)
            if button.readable:
                widgets["title"].set_text(button.name)
                widgets["title"].set_tooltip_text("")
            else:
                widgets["title"].set_text(f"{button.name} (unreadable)")
                widgets["title"].set_tooltip_text(
                    "This button record failed its checksum. Restore defaults to repair it."
                )
            action_id = button.action_id
            try:
                selected = self._button_action_keys.index(action_id)
            except ValueError:
                selected = len(self._button_action_keys) - 1
            if widgets["dropdown"].get_selected() != selected:
                widgets["dropdown"].set_selected(selected)

    # ----------------------------------------------------------- performance
    def _build_performance(self) -> Gtk.Widget:
        page, root = self._page("Performance")
        rate_card, rate_body = self._card("Polling rate (Hz)")
        self.rate_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.poll_buttons: dict[int, Gtk.Button] = {}
        rate_body.append(self.rate_box)
        self.rate_hint = self._label("Waiting for a mouse…", "row-sub")
        rate_body.append(self.rate_hint)
        self.polling_lock = self._label("", "row-sub", wrap=True)
        rate_body.append(self.polling_lock)
        root.append(rate_card)

        self.range_card, range_body = self._card(
            "Wireless",
        )
        self.range_switch = Gtk.Switch()
        self.range_switch.connect(
            "notify::active",
            lambda w, _p: self._toggle("ultra_long_range", w, "perf"),
        )
        self.range_row = self._setting_row(
            "Ultra Long Range Mode",
            "Extends wireless range. Uses more battery.",
            self.range_switch,
            range_body,
        )
        root.append(self.range_card)

        self.sensor_mode_card, sensor_body = self._card(
            "Sensor mode",
        )
        self.sensor_mode_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.sensor_mode_buttons: dict[int, Gtk.Button] = {}
        self.sensor_mode_descriptions = {
            0: "Lower sampling rate for longer battery life.",
            1: "Faster sensor response.",
            2: "Fastest response. Uses more battery.",
        }
        for mode, label in ((0, "Basic"), (1, "Competitive"), (2, "Competitive MAX")):
            button = Gtk.Button(label=label)
            button.add_css_class("pill")
            button.connect("clicked", lambda _b, value=mode: self._set_sensor_mode(value))
            self._set_a11y_label(button, f"Sensor mode: {label}")
            self.sensor_mode_buttons[mode] = button
            self.sensor_mode_box.append(button)
        sensor_body.append(self.sensor_mode_box)
        self.sensor_mode_readonly = self._label("", "row-sub", wrap=True)
        self.sensor_mode_readonly.set_visible(False)
        sensor_body.append(self.sensor_mode_readonly)
        self.sensor_mode_desc = self._label("", "row-sub", wrap=True)
        sensor_body.append(self.sensor_mode_desc)
        root.append(self.sensor_mode_card)

        motion, body = self._card("Tracking")
        self.perf_sync = Gtk.Switch()
        self.perf_sync.connect("notify::active", lambda w, _p: self._toggle("motion_sync", w, "perf"))
        self.perf_sync_row = self._setting_row(
            "Motion Sync", "Syncs sensor readings with each USB report.", self.perf_sync, body
        )
        self.perf_ripple = Gtk.Switch()
        self.perf_ripple.connect("notify::active", lambda w, _p: self._toggle("ripple", w, "perf"))
        self.perf_ripple_row = self._setting_row(
            "Ripple control", "Reduces cursor jitter.", self.perf_ripple, body
        )
        self.perf_line = Gtk.Switch()
        self.perf_line.connect("notify::active", lambda w, _p: self._toggle("straight_line", w, "perf"))
        self.perf_line_row = self._setting_row(
            "Straight-line correction", "Helps you draw straight lines.", self.perf_line, body
        )
        root.append(motion)

        self.angle_card, angle_body = self._card(
            "Sensor rotation",
            "Adjusts for an angled grip.",
        )
        self.angle_switch = Gtk.Switch()
        self.angle_switch.connect("notify::active", lambda *_: self._angle_changed())
        self.angle_switch_row = self._setting_row(
            "Enable rotation", "", self.angle_switch, angle_body
        )
        angle_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.angle_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -30, 30, 1)
        # GtkScale normally consumes wheel events and changes the angle.
        # Let the enclosing scroller handle them, including while focused.
        for controller in self.angle_scale.observe_controllers():
            if isinstance(controller, Gtk.EventControllerScroll):
                controller.set_propagation_phase(Gtk.PropagationPhase.NONE)
        self.angle_scale.set_hexpand(True)
        self.angle_scale.set_draw_value(False)
        self._set_a11y_label(self.angle_scale, "Sensor rotation in degrees")
        self.angle_scale.connect("value-changed", lambda *_: self._angle_changed())
        self.angle_value = self._label("0°", "mono")
        self.angle_value.set_size_request(44, -1)
        angle_box.append(self.angle_scale)
        angle_box.append(self.angle_value)
        angle_body.append(angle_box)
        root.append(self.angle_card)
        self.angle_lock = self._label("", "row-sub", wrap=True)
        root.append(self.angle_lock)

        self.lod_card, lod_body = self._card(
            "Lift-off distance",
            "How far the mouse can be raised before tracking stops.",
        )
        self.lod_buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lod_body.append(self.lod_buttons_box)
        self.lod_note = self._label("", "row-sub", wrap=True)
        self.lod_note.set_visible(False)
        lod_body.append(self.lod_note)
        root.append(self.lod_card)

        timing, timing_body = self._card("Timing & power")
        self.debounce_dd = Gtk.DropDown.new_from_strings(["—"])
        self.debounce_dd.connect("notify::selected", lambda *_: self._debounce_selected())
        self.debounce_row = self._setting_row(
            "Button debounce", "Higher values reduce accidental double-clicks but add delay.", self.debounce_dd, timing_body
        )
        self.sleep_dd = Gtk.DropDown.new_from_strings(["—"])
        self.sleep_dd.connect("notify::selected", lambda *_: self._sleep_selected())
        self.sleep_row = self._setting_row(
            "Sleep timer", "", self.sleep_dd, timing_body
        )
        root.append(timing)
        return page

    # ------------------------------------------------------------------- dpi
    def _build_dpi(self) -> Gtk.Widget:
        page, root = self._page("DPI", "Changes apply immediately.")
        active, active_body = self._card("Current DPI")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.dpi_active_number = self._label("—", "battery-number")
        self.dpi_active_number.set_size_request(180, -1)
        row.append(self.dpi_active_number)
        active_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.dpi_active_meta = self._label("Waiting for a mouse", "row-title")
        self.dpi_active_note = self._label("", "row-sub", wrap=True)
        active_text.append(self.dpi_active_meta)
        active_text.append(self.dpi_active_note)
        row.append(active_text)
        active_body.append(row)
        stage_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.add_stage_button = Gtk.Button(label="Add DPI stage")
        self.add_stage_button.set_tooltip_text("Copy the last stage")
        self.add_stage_button.add_css_class("pill")
        self.add_stage_button.connect("clicked", lambda *_: self._stage_count_action("add_stage"))
        self.remove_stage_button = Gtk.Button(label="Remove last stage")
        self.remove_stage_button.add_css_class("pill")
        self.remove_stage_button.connect("clicked", lambda *_: self._stage_count_action("remove_stage"))
        stage_actions.append(self.add_stage_button)
        stage_actions.append(self.remove_stage_button)
        stage_spacer = Gtk.Box()
        stage_spacer.set_hexpand(True)
        stage_actions.append(stage_spacer)
        self.sync_dpi_check = Gtk.CheckButton(label="Sync DPI (X = Y)")
        self.sync_dpi_check.set_active(True)
        self.sync_dpi_check.set_tooltip_text("Keep X and Y DPI equal when editing")
        self.sync_dpi_check.set_valign(Gtk.Align.CENTER)
        self.sync_dpi_check.connect("toggled", self._dpi_sync_toggled)
        stage_actions.append(self.sync_dpi_check)
        active_body.append(stage_actions)
        root.append(active)

        stages, body = self._card(
            "Stages",
            "The DPI button cycles through these stages.",
        )
        self.dpi_rows = []
        for index in range(8):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("stage-row")
            index_label = self._label(f"{index + 1:02d}", "stage-index")
            index_label.set_size_request(24, -1)
            row.append(index_label)
            dialog = Gtk.ColorDialog()
            dialog.set_with_alpha(False)
            color = Gtk.ColorDialogButton.new(dialog)
            color.set_tooltip_text("DPI indicator colour")
            self._set_a11y_label(color, f"DPI stage {index + 1} colour")
            color.set_valign(Gtk.Align.CENTER)
            color.connect("notify::rgba", lambda w, _p, i=index: self._color_changed(i, w))
            if not devices.default_capabilities().stage_colors:
                color.set_visible(False)
            row.append(color)
            x_label = self._label("X", "mini-label")
            row.append(x_label)
            x_spin = Gtk.SpinButton.new_with_range(10, 42000, 10)
            x_spin.set_numeric(True)
            x_spin.set_width_chars(5)
            self._set_a11y_label(x_spin, f"DPI stage {index + 1} X resolution")
            x_spin.connect("value-changed", lambda w, i=index, axis="x": self._dpi_spin_changed(i, axis, w))
            row.append(x_spin)
            y_label = self._label("Y", "mini-label")
            row.append(y_label)
            y_spin = Gtk.SpinButton.new_with_range(10, 42000, 10)
            y_spin.set_numeric(True)
            y_spin.set_width_chars(5)
            self._set_a11y_label(y_spin, f"DPI stage {index + 1} Y resolution")
            y_spin.connect("value-changed", lambda w, i=index, axis="y": self._dpi_spin_changed(i, axis, w))
            row.append(y_spin)
            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            row.append(spacer)
            activate = Gtk.Button(label="Use")
            activate.add_css_class("pill")
            self._set_a11y_label(activate, f"Activate DPI stage {index + 1}")
            activate.connect("clicked", lambda _b, i=index: self._activate_stage(i))
            row.append(activate)
            body.append(row)
            self.dpi_rows.append({
                "row": row, "index": index_label, "color": color,
                "x": x_spin, "y": y_spin, "activate": activate,
            })
        root.append(stages)
        return page

    # -------------------------------------------------------------- lighting
    def _build_lighting(self) -> Gtk.Widget:
        page, root = self._page("Lighting")
        self.lighting_card, body = self._card(
            "DPI indicator",
        )
        self.lighting_preview = LightingPreview()
        body.append(self.lighting_preview)
        body.append(self._label("EFFECT", "eyebrow"))
        self.light_mode_buttons: list[Gtk.Button] = []
        self.light_mode_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for index, label in enumerate(("Off", "Steady", "Breathing")):
            button = Gtk.Button(label=label)
            button.add_css_class("pill")
            button.connect("clicked", lambda _b, i=index: self._light_changed(i))
            self._set_a11y_label(button, f"DPI lighting effect: {label}")
            self.light_mode_buttons.append(button)
            self.light_mode_box.append(button)
        body.append(self.light_mode_box)
        body.append(self._label("BRIGHTNESS", "eyebrow"))
        self.light_brightness_buttons: list[Gtk.Button] = []
        self.light_brightness_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for index, label in enumerate(("Low", "Medium", "High")):
            button = Gtk.Button(label=label)
            button.add_css_class("pill")
            button.connect("clicked", lambda _b, i=index: self._light_changed(self._light_mode(), i))
            self._set_a11y_label(button, f"DPI lighting brightness: {label}")
            self.light_brightness_buttons.append(button)
            self.light_brightness_box.append(button)
        body.append(self.light_brightness_box)
        body.append(self._label("SPEED (BREATHING)", "eyebrow"))
        self.light_speed_buttons: list[Gtk.Button] = []
        self.light_speed_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for index, label in enumerate(("Slow", "Medium", "Fast")):
            button = Gtk.Button(label=label)
            button.add_css_class("pill")
            button.connect("clicked", lambda _b, i=index: self._light_changed(self._light_mode(), self._light_brightness(), i))
            self._set_a11y_label(button, f"DPI breathing speed: {label}")
            self.light_speed_buttons.append(button)
            self.light_speed_box.append(button)
        body.append(self.light_speed_box)
        root.append(self.lighting_card)
        self.lighting_lock = self._label("", "row-sub", wrap=True)
        root.append(self.lighting_lock)

        colours, colours_body = self._card(
            "Stage colours",
        )
        self.light_colour_dots = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        colours_body.append(self.light_colour_dots)
        go = Gtk.Button(label="Edit stage colours")
        go.add_css_class("pill")
        go.set_halign(Gtk.Align.START)
        go.connect("clicked", lambda *_: self._select_page("dpi"))
        colours_body.append(go)
        root.append(colours)
        self.lighting_unavailable, unavailable_body = self._card()
        self.lighting_unavailable_label = self._label(
            "DPI lighting is unavailable on this connection.",
            "row-sub", wrap=True,
        )
        unavailable_body.append(self.lighting_unavailable_label)
        root.append(self.lighting_unavailable)
        return page

    # ---------------------------------------------------------------- device
    def _build_device(self) -> Gtk.Widget:
        page, root = self._page("Device")
        self.devices_card, devices_body = self._card(
            "Configuration devices",
            "Choose which receiver or cable to control when more than one is connected.",
        )
        self.devices_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        devices_body.append(self.devices_list)
        root.append(self.devices_card)

        features, feature_body = self._card()
        self.feature_title = self._label("", "hero-model", wrap=True)
        self.feature_summary = self._label("", "row-sub", wrap=True)
        feature_body.append(self.feature_title)
        feature_body.append(self.feature_summary)
        self.feature_separator = Gtk.Separator()
        feature_body.append(self.feature_separator)
        self.feature_rows: dict[str, tuple[Gtk.Box, Gtk.Label]] = {}
        for title in ("Polling rate", "DPI stages", "Button mapping", "Sensor rotation",
                      "DPI lighting", "Wheel guard", "DPI toggle", "Fast trigger"):
            row = Gtk.Box(spacing=12)
            name = self._label(title, "row-title")
            name.set_hexpand(True)
            row.append(name)
            value = self._label("", "device-value", xalign=1, wrap=True)
            row.append(value)
            self.feature_rows[title] = row, value
            feature_body.append(row)
        self.extras_note = self._label(
            "Wheel guard, DPI toggle and fast trigger are read-only.",
            "row-sub", wrap=True,
        )
        feature_body.append(self.extras_note)
        root.append(features)

        support, support_body = self._card(
            "Support", "Save a report for this connection. Review it before attaching it to a GitHub issue."
        )
        support_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.include_raw_report = Gtk.CheckButton(
            label="Include raw register data (optional)"
        )
        self.include_raw_report.set_active(False)
        support_body.append(self.include_raw_report)
        save_support = Gtk.Button(label="Save support report")
        save_support.add_css_class("pill")
        save_support.connect("clicked", lambda *_: self._save_report())
        open_support = Gtk.Button(label="Request support")
        open_support.add_css_class("pill")
        open_support.connect("clicked", lambda *_: self._open_support())
        support_actions.append(save_support)
        support_actions.append(open_support)
        support_body.append(support_actions)
        details, body = self._card("Hardware")
        self.device_values: dict[str, Gtk.Label] = {}
        for label in ("Model", "Sensor", "Connection", "USB", "CID / MID", "Receiver", "Device revision"):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.append(self._label(label, "row-title"))
            value = self._label("—", "device-value")
            value.set_hexpand(True)
            value.set_halign(Gtk.Align.END)
            row.append(value)
            value.set_selectable(True)
            body.append(row)
            self.device_values[label] = value
        root.append(details)

        firmware_card, firmware_body = self._card(
            "Firmware",
        )
        self.firmware_value = self._label("—", "metric-value")
        firmware_body.append(self.firmware_value)
        self.dongle_firmware_value = self._label("", "row-sub", wrap=True)
        self.dongle_firmware_value.set_visible(False)
        firmware_body.append(self.dongle_firmware_value)
        firmware_body.append(self._label(
            "Record your settings before updating.",
            "row-sub", wrap=True,
        ))
        firmware_button = Gtk.Button(label="Firmware updates in ATK HUB")
        firmware_button.add_css_class("pill")
        firmware_button.set_halign(Gtk.Align.START)
        firmware_button.connect(
            "clicked", lambda *_: self.get_application().activate_action("web-driver", None)
        )
        firmware_body.append(firmware_button)
        root.append(firmware_card)

        self.profile_card, profile_body = self._card("Onboard profiles", "Selecting a profile switches the mouse immediately.")
        self.profile_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.profile_buttons: list[Gtk.Button] = []
        for number in range(1, 5):
            button = Gtk.Button(label=str(number))
            button.add_css_class("pill")
            button.set_size_request(48, -1)
            button.connect("clicked", lambda _b, n=number: self._profile_selected(n))
            self.profile_buttons.append(button)
            self.profile_box.append(button)
        profile_body.append(self.profile_box)
        if self._profile_service is not None:
            self._build_local_profile_section(profile_body)
        root.insert_child_after(self.profile_card, features)
        root.insert_child_after(support, self.profile_card)

        about, about_body = self._card(f"ATK Control {config.VERSION}")
        about_body.append(self._label(
            "No telemetry. Not affiliated with ATK or VXE.",
            "row-sub", wrap=True,
        ))
        root.append(about)
        return page

    def _build_local_profile_section(self, body: Gtk.Box) -> None:
        """Build the local enrollment and name controls on Device."""
        local = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        local.append(Gtk.Separator())
        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        identity_label = self._label("", "row-sub", wrap=True)
        identity.append(identity_label)
        self.setup_button = Gtk.Button(label="Choose game setup")
        self.setup_button.set_halign(Gtk.Align.START)
        self.setup_button.connect("clicked", lambda *_: self._select_page("game_profiles"))
        identity.append(self.setup_button)
        local.append(identity)
        self.profile_identity_box = identity
        self.profile_identity_label = identity_label

        self.profile_name_editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        local.append(self.profile_name_editor)
        for slot in range(1, PROFILE_COUNT + 1):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.set_valign(Gtk.Align.CENTER)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            text.set_hexpand(True)
            text.append(self._label(f"Profile {slot}", "row-title"))
            active = self._label("", "row-sub")
            text.append(active)
            row.append(text)
            entry = Gtk.Entry(
                placeholder_text=default_profile_name(slot),
                width_chars=24,
            )
            entry.connect("changed", self._profile_name_changed)
            entry.connect("activate", lambda *_: self._save_profile_names())
            self._set_a11y_label(entry, f"Local name for profile {slot}")
            self.profile_name_entries.append(entry)
            self.profile_name_active_labels.append(active)
            row.append(entry)
            self.profile_name_editor.append(row)

        save_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        save_row.set_valign(Gtk.Align.CENTER)
        note = self._label(
            "These names also appear in Game Profiles on this computer. Leave blank to reset.",
            "row-sub", wrap=True,
        )
        note.set_hexpand(True)
        save_row.append(note)
        save = Gtk.Button(label="Save names")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_: self._save_profile_names())
        save_row.append(save)
        self.profile_name_editor.append(save_row)

        self.profile_local_box = local
        self.profile_names_note = note
        self.profile_save_names = save
        body.append(local)

    def _build_preferences(self) -> Gtk.Widget:
        preferences = config.load()
        page, root = self._page("Preferences", "")

        tray, body = self._card("Tray icon")
        selected_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.tray_style_preview = Gtk.Picture()
        self.tray_style_preview.set_size_request(32, 32)
        self.tray_style_preview.set_can_shrink(False)
        self.tray_style_preview.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.tray_style_preview.set_valign(Gtk.Align.CENTER)
        self.tray_style_preview.set_tooltip_text(
            f"Tray icon preview at {TRAY_PREVIEW_BATTERY}% battery"
        )
        selected_row.append(self.tray_style_preview)
        self.tray_style_name = self._label("", "row-title")
        self.tray_style_name.set_hexpand(True)
        self.tray_style_name.set_valign(Gtk.Align.CENTER)
        selected_row.append(self.tray_style_name)
        self.tray_change_button = Gtk.Button(label="Change…")
        self.tray_change_button.add_css_class("pill")
        self.tray_change_button.set_valign(Gtk.Align.CENTER)
        self._set_a11y_label(self.tray_change_button, "Change tray icon style")
        self.tray_change_button.connect("clicked", lambda *_: self.open_tray_chooser())
        selected_row.append(self.tray_change_button)
        body.append(selected_row)
        root.append(tray)

        appearance, body = self._card("Tray appearance")
        self.tray_color_dropdown = Gtk.DropDown.new_from_strings(
            [label for _key, label in config.TRAY_COLOR_MODES]
        )
        self.tray_color_dropdown.set_selected(
            list(dict(config.TRAY_COLOR_MODES)).index(self._tray_color_mode)
        )
        self._setting_row(
            "Colour mode",
            "",
            self.tray_color_dropdown,
            body,
        )
        self.tray_status_switch = Gtk.Switch()
        self.tray_status_switch.set_active(self._tray_status_colors)
        self.tray_status_row = self._setting_row(
            "Status colours",
            "Show charging and low battery in colour on monochrome icons.",
            self.tray_status_switch,
            body,
        )
        self.tray_status_row.set_sensitive(self._tray_color_mode != "color")
        self.tray_color_dropdown.connect("notify::selected", self._tray_appearance_changed)
        self.tray_status_switch.connect("notify::active", self._tray_appearance_changed)
        root.append(appearance)

        startup, body = self._card("Startup")
        self.autostart = Gtk.Switch()
        self.autostart.set_active(config.is_autostart_enabled())
        self.autostart.connect("notify::active", self._autostart_toggled)
        autostart_ok = config.autostart_supported()
        autostart_row = self._setting_row(
            "Start at login",
            "Starts in the tray."
            if autostart_ok else
            "Unavailable in Flatpak. Use your desktop's autostart settings.",
            self.autostart,
            body,
        )
        if not autostart_ok:
            self.autostart.set_sensitive(False)
            self.autostart.set_tooltip_text(
                "Flatpak applications cannot edit host autostart entries. "
                "Add ATK Control to your desktop's autostart settings manually."
            )
            autostart_row.set_tooltip_text(self.autostart.get_tooltip_text())

        self.start_minimized = Gtk.Switch()
        self.start_minimized.set_active(
            bool(preferences.get("start_hidden", False))
        )
        self.start_minimized.connect(
            "notify::active", self._start_minimized_toggled
        )
        self._setting_row(
            "Start minimized",
            "Open in the tray when launched manually.",
            self.start_minimized,
            body,
        )
        root.append(startup)

        alerts, body = self._card("Notifications")
        self.low_battery_notifications = Gtk.Switch()
        self.low_battery_notifications.set_active(
            bool(preferences.get("low_battery_notifications", True))
        )
        self.low_battery_notifications.connect(
            "notify::active", self._notification_toggled, "low_battery_notifications"
        )
        self._setting_row(
            "Low battery notifications",
            "",
            self.low_battery_notifications,
            body,
        )

        self.low_battery_threshold = Gtk.SpinButton.new_with_range(5, 50, 5)
        self.low_battery_threshold.set_numeric(True)
        self.low_battery_threshold.set_width_chars(3)
        self.low_battery_threshold.set_value(
            float(preferences.get("low_battery_threshold", 15))
        )
        self.low_battery_threshold.connect(
            "value-changed", self._low_battery_threshold_changed
        )
        self.low_battery_threshold_row = self._setting_row(
            "Alert threshold (%)",
            "Notify once, unless charging.",
            self.low_battery_threshold,
            body,
        )
        self.low_battery_threshold_row.set_sensitive(
            self.low_battery_notifications.get_active()
        )
        for key, label in (("dpi_notifications", "DPI changes"),
                           ("profile_notifications", "Profile changes")):
            switch = Gtk.Switch(active=preferences[key])
            switch.connect("notify::active", self._notification_toggled, key)
            setattr(self, key, switch)
            self._setting_row(label, "", switch, body)
        root.append(alerts)

        refresh_card, body = self._card("Refresh")
        self.live_refresh = Gtk.SpinButton.new_with_range(2, 120, 1)
        self.live_refresh.set_numeric(True)
        self.live_refresh.set_width_chars(4)
        self.live_refresh.set_value(
            float(preferences.get("live_refresh_seconds", 3.0))
        )
        self.live_refresh.connect("value-changed", self._refresh_intervals_changed)
        self._setting_row(
            "Battery and status (seconds)",
            "While the window is open.",
            self.live_refresh,
            body,
        )

        self.full_refresh = Gtk.SpinButton.new_with_range(10, 1800, 1)
        self.full_refresh.set_numeric(True)
        self.full_refresh.set_width_chars(5)
        self.full_refresh.set_value(
            float(preferences.get("full_refresh_seconds", 30.0))
        )
        self.full_refresh.connect("value-changed", self._refresh_intervals_changed)
        self._setting_row(
            "All settings (seconds)",
            "At least as long as the battery interval.",
            self.full_refresh,
            body,
        )
        root.append(refresh_card)

        links, body = self._card("Links")
        hub_button = Gtk.Button(label="Open ATK HUB")
        hub_button.add_css_class("pill")
        hub_button.set_halign(Gtk.Align.START)
        hub_button.connect(
            "clicked",
            lambda *_: self.get_application().activate_action("web-driver", None),
        )
        body.append(hub_button)
        root.append(links)

        self._update_tray_style_display()
        return page

    # -------------------------------------------------------------- handlers
    def _worker_generation(self) -> int | None:
        return getattr(self.worker, "generation", None)

    def _submit_edit(self, method: str, *args, guard: RequestGuard | None, **kwargs) -> None:
        # A callback without a displayed target must never become an
        # unguarded edit, even if the mouse has since reconnected.
        if guard is not None:
            self.worker.submit(method, *args, guard=guard, **kwargs)

    def _request_guard(self) -> RequestGuard | None:
        if self._state is None:
            return None
        generation = self._state_generation
        if generation is None:
            return None
        return RequestGuard(
            generation,
            self._state.profile,
            self._state.stage_count,
        )

    def _dpi_row_values(self, index: int) -> tuple[int, int]:
        row = self.dpi_rows[index]
        caps = self._caps()
        return (
            clamp_dpi(int(round(row["x"].get_value())), caps.dpi_options),
            clamp_dpi(int(round(row["y"].get_value())), caps.dpi_options),
        )

    def _cancel_deferred_edits(self) -> int:
        dropped = 0
        if self._angle_timer:
            GLib.source_remove(self._angle_timer)
            self._angle_timer = 0
            dropped += 1
        self._angle_pending = None
        for timer in self._dpi_timers.values():
            GLib.source_remove(timer)
            dropped += 1
        self._dpi_timers.clear()
        self._dpi_pending.clear()
        self._dpi_guards.clear()
        for timer in self._color_timers.values():
            GLib.source_remove(timer)
            dropped += 1
        self._color_timers.clear()
        self._color_guards.clear()
        if dropped:
            self.toast(
                "Discarded unsaved edits after the mouse, profile or stage "
                "layout changed."
            )
        return dropped

    def _target_changed(
        self,
        previous: MouseState | None,
        state: MouseState,
        generation: int | None,
    ) -> bool:
        if previous is None:
            return False
        if (
            self._state_generation is not None
            and generation is not None
            and generation != self._state_generation
        ):
            return True
        return (
            previous.profile != state.profile
            or previous.stage_count != state.stage_count
            or previous.vendor_id != state.vendor_id
            or previous.product_id != state.product_id
            or previous.cid != state.cid
            or previous.mid != state.mid
            or bool(previous.rf_id and state.rf_id and previous.rf_id != state.rf_id)
        )

    def _toggle(self, method: str, switch: Gtk.Switch, scope: str) -> None:
        if self._loading:
            return
        state = self._state
        if state is not None and (state.read_only or state.telemetry_only):
            return
        self._submit_edit(
            method, bool(switch.get_active()), key=f"{method}:{scope}", guard=self._request_guard(),
        )

    def _angle_changed(self) -> None:
        if self._loading:
            return
        degrees = round(self.angle_scale.get_value())
        enabled = bool(self.angle_switch.get_active())
        self.angle_value.set_text(f"{degrees}°")
        if self._angle_timer:
            GLib.source_remove(self._angle_timer)
        self._angle_pending = (degrees, enabled, self._request_guard())
        self._angle_timer = GLib.timeout_add(350, self._send_angle)

    def _send_angle(self) -> bool:
        self._angle_timer = 0
        pending = self._angle_pending
        self._angle_pending = None
        if not self._loading and pending is not None:
            degrees, enabled, guard = pending
            self._submit_edit(
                "angle",
                degrees,
                enabled,
                key="angle",
                guard=guard,
            )
        return False

    def _dpi_spin_changed(self, index: int, axis: str, spin: Gtk.SpinButton) -> None:
        if self._loading:
            return
        key = (index, axis)
        # Keep the spin on the sensor's grid.  Above 10,000 DPI the selectable
        # values are 50 or 100 apart, so a raw arrow step could show a value
        # that _send_dpi() would then round to something else.
        value = int(round(spin.get_value()))
        step = int(spin.get_adjustment().get_step_increment()) or 1
        snapped = snap_dpi(value, self._dpi_last.get(key), self._caps().dpi_options, step)
        if snapped != value:
            self._loading = True
            try:
                spin.set_value(snapped)
            finally:
                self._loading = False
        if self._dpi_sync_enabled():
            other_axis = "y" if axis == "x" else "x"
            self._loading = True
            try:
                self.dpi_rows[index][other_axis].set_value(snapped)
            finally:
                self._loading = False
            self._dpi_last[(index, other_axis)] = snapped
        self._dpi_last[key] = snapped
        self._dpi_pending[index] = self._dpi_row_values(index)
        self._dpi_guards[index] = self._request_guard()
        timer = self._dpi_timers.get(key)
        if timer:
            GLib.source_remove(timer)
        self._dpi_timers[key] = GLib.timeout_add(650, self._send_dpi, index)

    def _send_dpi(self, index: int) -> bool:
        for axis in ("x", "y"):
            timer = self._dpi_timers.pop((index, axis), 0)
            if timer:
                GLib.source_remove(timer)
        guard = self._dpi_guards.pop(index, None)
        pending = self._dpi_pending.pop(index, None)
        if self._loading or self._state is None:
            return False
        x, y = pending if pending is not None else self._dpi_row_values(index)
        self._submit_edit(
            "stage_dpi",
            index,
            x,
            y,
            key=f"stage:{index}",
            guard=guard,
        )
        return False

    def _activate_stage(self, index: int) -> None:
        if not self._loading:
            self._submit_edit("active_stage", index, guard=self._request_guard())

    def _stage_count_action(self, method: str) -> None:
        if not self._loading:
            self._submit_edit(method, key=method, guard=self._request_guard())

    def _color_changed(self, index: int, button: Gtk.ColorDialogButton) -> None:
        if self._loading:
            return
        rgba = button.get_rgba()
        color = "#{:02x}{:02x}{:02x}".format(
            round(rgba.red * 255), round(rgba.green * 255), round(rgba.blue * 255)
        )
        key = f"color:{index}"
        existing = self._color_timers.pop(index, None)
        if existing:
            GLib.source_remove(existing)
        guard = self._request_guard()
        self._color_guards[index] = guard

        def submit() -> bool:
            self._color_timers.pop(index, None)
            self._color_guards.pop(index, None)
            self._submit_edit(
                "stage_color",
                index,
                color,
                key=key,
                guard=guard,
            )
            return False

        self._color_timers[index] = GLib.timeout_add(250, submit)

    def _set_lod(self, code: int) -> None:
        if not self._loading:
            self._submit_edit("lift_off", code, guard=self._request_guard())

    def _lod_selected(self, dropdown: Gtk.DropDown, _param) -> None:
        if self._loading or self._lod_dropdown is None or self._state is None:
            return
        if dropdown is not self._lod_dropdown:
            return
        index = dropdown.get_selected()
        choices = self._caps().lift_off_choices
        if self._state.can_write("lift_off") and 0 <= index < len(choices):
            self._set_lod(choices[index][0])

    def _debounce_selected(self) -> None:
        if self._loading or self._state is None:
            return
        options = self._caps().debounce_options
        index = self.debounce_dd.get_selected()
        if 0 <= index < len(options):
            self._submit_edit(
                "debounce", options[index], key="debounce", guard=self._request_guard(),
            )

    def _sleep_selected(self) -> None:
        if self._loading or self._state is None:
            return
        options = self._caps().sleep_options
        index = self.sleep_dd.get_selected()
        if 0 <= index < len(options):
            self._submit_edit("sleep", options[index], key="sleep", guard=self._request_guard())

    def _light_mode(self) -> int:
        return getattr(self, "_light_mode_value", 0)

    def _light_brightness(self) -> int:
        return getattr(self, "_light_brightness_value", 1)

    def _light_speed(self) -> int:
        return getattr(self, "_light_speed_value", 1)

    def _light_changed(self, mode: int, brightness: int | None = None, speed: int | None = None) -> None:
        if self._loading:
            return
        brightness = self._light_brightness() if brightness is None else brightness
        speed = self._light_speed() if speed is None else speed
        self._submit_edit("led", mode, brightness, speed, key="led", guard=self._request_guard())

    def _pick_profile(self, number: int) -> None:
        self.profile_picker.popdown()
        state = self._state
        if (self._connected and self.profile_picker.is_sensitive() and state is not None
                and state.profile is not None and number != state.profile
                and not state.read_only and not state.telemetry_only
                and (not state.feature_access or state.can_write("profile"))):
            self._profile_selected(number)

    def _profile_selected(self, number: int) -> None:
        if not self._loading:
            self._submit_edit("profile", number, guard=self._request_guard())

    # ------------------------------------------------------ local identities
    def _profile_name_changed(self, *_args) -> None:
        if self._profile_entries_loading:
            return
        self._update_profile_name_state()

    def _update_profile_name_state(self) -> None:
        service = self._profile_service
        if service is None or self.profile_save_names is None or self.profile_names_note is None:
            return
        view = service.view
        values: tuple[str, ...] | None = None
        validation_error: str | None = None
        try:
            values = normalize_profile_names(
                [entry.get_text() for entry in self.profile_name_entries]
            )
        except ValueError as exc:
            validation_error = str(exc)
        can_save = view.can_save
        for entry in self.profile_name_entries:
            entry.set_sensitive(can_save)
        if not can_save:
            self.profile_save_names.set_sensitive(False)
            if view.error:
                note = view.error
            elif view.active_id is None:
                note = "Choose the saved mouse for this connection first."
            else:
                note = "Local profile names are unavailable."
        else:
            changed = values is not None and tuple(values) != tuple(view.names)
            self.profile_save_names.set_sensitive(bool(values is not None and changed))
            if validation_error is not None:
                note = validation_error
            elif view.error:
                note = view.error
            else:
                note = "These names also appear in Game Profiles on this computer. Leave blank to reset."
        self.profile_names_note.set_text(note)

    def _save_profile_names(self) -> None:
        service = self._profile_service
        if service is None:
            return
        try:
            values = normalize_profile_names(
                [entry.get_text() for entry in self.profile_name_entries]
            )
        except ValueError as exc:
            if self.profile_names_note is not None:
                self.profile_names_note.set_text(str(exc))
            return
        if not service.view.can_save:
            self._update_profile_name_state()
            return
        if tuple(values) == tuple(service.view.names):
            self._update_profile_name_state()
            return
        if service.save_names(values):
            self.toast("Profile names saved.")
        else:
            self.toast(service.view.error or "Could not save profile names.")
        self._refresh_profile_controls()

    def _refresh_profile_identity(self, view) -> None:
        box = self.profile_identity_box
        if box is None or self.profile_identity_label is None:
            return
        show = bool(view.identity_available and view.active_id is None)
        box.set_visible(show)
        self.profile_name_editor.set_visible(not show)
        if not show:
            return
        self.profile_identity_label.set_text(
            "Choose a setup in Game Profiles to show saved slot names and game links."
            if view.candidates else "Name your slots and link games in Game Profiles."
        )
        self.setup_button.set_label("Choose game setup" if view.candidates else "Set up game profiles")

    def _refresh_profile_controls(self) -> None:
        service = self._profile_service
        if service is None or self.profile_local_box is None:
            return
        view = service.view
        key = (view.active_id, tuple(view.names))
        if key != self._profile_names_key:
            self._profile_names_key = key
            self._profile_entries_loading = True
            try:
                for slot, entry in enumerate(self.profile_name_entries, 1):
                    name = view.names[slot - 1] if slot <= len(view.names) else default_profile_name(slot)
                    entry.set_text("" if name == default_profile_name(slot) else name)
            finally:
                self._profile_entries_loading = False
        active_profile = self._state.profile if self._state is not None else None
        for slot, label in enumerate(self.profile_name_active_labels, 1):
            label.set_text("Active" if active_profile == slot else "")
        self._update_profile_name_state()
        self._refresh_profile_identity(view)

    def _start_new_profile_identity(self) -> None:
        service = self._profile_service
        if service is None:
            return
        created = service.create_new()
        if created is None:
            self.toast(service.view.error or "Could not save this mouse locally.")
        else:
            self.toast("Ready to name profiles and link games. Onboard settings are unchanged.")
        self._refresh_profile_controls()

    def on_profiles_changed(self) -> None:
        """Refresh only local-profile surfaces after a local metadata change."""
        if self._state is not None:
            self._update_overview(self._state, self._caps())
            self._update_device(self._state)
        elif not self._showing_last:
            self._refresh_profile_controls()
        if self.game_profiles_page is not None:
            self.game_profiles_page.refresh()

    def on_game_session_changed(self, view=None) -> None:
        """Refresh the Game Profiles session surfaces after a session change."""
        if self.game_profiles_page is not None:
            self.game_profiles_page.on_session_changed(view)

    def on_game_detection_changed(self, view=None) -> None:
        """Refresh the observed-title surfaces after a detection change."""
        if self.game_profiles_page is not None:
            self.game_profiles_page.on_detection_changed(view)

    def _autostart_toggled(self, switch: Gtk.Switch, _param) -> None:
        if self._reverting_switch is switch:
            self._reverting_switch = None
            return
        if self._loading:
            return
        enabled = bool(switch.get_active())
        if not config.set_autostart(enabled):
            self._reverting_switch = switch
            switch.set_active(not enabled)
            self.toast("Could not update autostart.")
            return
        app = self.get_application()
        if app is not None:
            app.change_action_state("autostart", GLib.Variant.new_boolean(enabled))

    def _start_minimized_toggled(self, switch: Gtk.Switch, _param) -> None:
        if self._reverting_switch is switch:
            self._reverting_switch = None
            return
        if self._loading:
            return
        enabled = bool(switch.get_active())
        data = config.load()
        data["start_hidden"] = enabled
        if not config.save(data):
            self._reverting_switch = switch
            switch.set_active(not enabled)
            self.toast("Could not save the start-minimized preference.")

    def _notification_toggled(self, switch: Gtk.Switch, _param, key: str) -> None:
        if self._reverting_switch is switch:
            self._reverting_switch = None
            return
        if self._loading:
            return
        enabled = bool(switch.get_active())
        data = config.load()
        data[key] = enabled
        if not config.save(data):
            self._reverting_switch = switch
            switch.set_active(not enabled)
            self.toast("Could not save the notification preference.")
        if key == "low_battery_notifications":
            self.low_battery_threshold_row.set_sensitive(bool(switch.get_active()))

    def _low_battery_threshold_changed(self, spin: Gtk.SpinButton) -> None:
        if self._loading:
            return
        value = int(spin.get_value())
        data = config.load()
        previous = int(data["low_battery_threshold"])
        data["low_battery_threshold"] = value
        if not config.save(data):
            self._loading = True
            try:
                spin.set_value(previous)
            finally:
                self._loading = False
            self.toast("Could not save the low battery threshold.")

    def _refresh_intervals_changed(self, _spin: Gtk.SpinButton) -> None:
        if self._loading:
            return
        live = float(self.live_refresh.get_value())
        full = float(self.full_refresh.get_value())
        data = config.load()
        previous = (
            float(data["live_refresh_seconds"]),
            float(data["full_refresh_seconds"]),
        )
        data["live_refresh_seconds"] = live
        data["full_refresh_seconds"] = full
        if not config.save(data):
            self._loading = True
            try:
                self.live_refresh.set_value(previous[0])
                self.full_refresh.set_value(previous[1])
            finally:
                self._loading = False
            self.toast("Could not save the refresh intervals.")
            return
        saved = config.load()
        live = float(saved["live_refresh_seconds"])
        full = float(saved["full_refresh_seconds"])
        if (live, full) != (float(self.live_refresh.get_value()),
                            float(self.full_refresh.get_value())):
            self._loading = True
            try:
                self.live_refresh.set_value(live)
                self.full_refresh.set_value(full)
            finally:
                self._loading = False
        setter = getattr(self.worker, "set_refresh_intervals", None)
        if setter is not None:
            setter(live, full)

    def set_tray_style(self, style: str) -> None:
        """Apply a tray-style change coming from the application or tray."""
        if style not in dict(config.TRAY_STYLES):
            style = config.DEFAULT_TRAY_STYLE
        self._tray_style = style
        self._update_tray_style_display()

    def _tray_style_selected(self, style: str) -> None:
        app = self.get_application()
        app.activate_action("tray-style", GLib.Variant.new_string(style))
        self.set_tray_style(style)

    def open_tray_chooser(self) -> None:
        if self._tray_chooser is not None:
            return
        chooser = TrayStyleChooser(
            self._tray_style,
            self._tray_color_mode,
            self._tray_status_colors,
            self._tray_style_selected,
        )
        chooser.connect("closed", self._tray_chooser_closed)
        self._tray_chooser = chooser
        chooser.present(self)

    def _tray_chooser_closed(self, chooser: TrayStyleChooser) -> None:
        chooser.release_handlers()
        self._tray_chooser = None

    def _update_tray_style_display(self) -> None:
        styles = dict(config.TRAY_STYLES)
        label = styles.get(self._tray_style, styles[config.DEFAULT_TRAY_STYLE])
        self.tray_style_name.set_text(label)
        _tray_sample_background(self.tray_style_preview, self._tray_color_mode)
        texture = _tray_texture(
            self._tray_style,
            32,
            self._tray_color_mode,
            self._tray_status_colors,
        )
        if texture is not None:
            self.tray_style_preview.set_paintable(texture)
        self._set_a11y_label(
            self.tray_style_preview,
            f"Selected tray icon: {label}, preview at {TRAY_PREVIEW_BATTERY}% battery",
        )
        if self._tray_chooser is not None:
            child = self._tray_chooser.choices.get(self._tray_style)
            if child is not None and not child.is_selected():
                self._tray_chooser.flow.select_child(child)

    def _tray_appearance_changed(self, *_args) -> None:
        if self._updating_tray_appearance:
            return
        mode = config.TRAY_COLOR_MODES[
            self.tray_color_dropdown.get_selected()
        ][0]
        status_colors = self.tray_status_switch.get_active()
        data = config.load()
        data["tray_color_mode"] = mode
        data["tray_status_colors"] = status_colors
        if not config.save(data):
            self._updating_tray_appearance = True
            try:
                self.tray_color_dropdown.set_selected(
                    list(dict(config.TRAY_COLOR_MODES)).index(self._tray_color_mode)
                )
                self.tray_status_switch.set_active(self._tray_status_colors)
            finally:
                self._updating_tray_appearance = False
            self.toast("Could not save tray appearance.")
            return
        self._tray_color_mode = mode
        self._tray_status_colors = status_colors
        self.tray_status_row.set_sensitive(mode != "color")
        app = self.get_application()
        if app is not None:
            tray = getattr(app, "tray", None)
            if tray is not None:
                tray.set_appearance(mode, status_colors)
        self._update_tray_style_display()

    # --------------------------------------------------------------- updates
    def _caps(self) -> devices.Capabilities:
        if self._caps_snapshot is not None:
            return self._caps_snapshot
        return capabilities.snapshot_ranges(self._state) if self._state else devices.default_capabilities()

    def _device_signature(self) -> tuple[object, ...]:
        try:
            available = self.worker.available_devices()
        except Exception:
            return ()
        return (
            tuple(
                (info.path, info.vendor_id, info.product_id, info.product_name, info.accessible)
                for info in available
            ),
            self.worker.device_path,
        )

    def _refresh_devices_if_changed(self, state: MouseState) -> None:
        signature = self._device_signature()
        if signature == self._last_device_signature:
            return
        self._last_device_signature = signature
        self._update_device_choices(state)

    def _show_last_settings(self, waiting: bool) -> None:
        if self._showing_last == waiting:
            return
        self._showing_last = waiting
        for key in self.nav_buttons:
            if key not in ("preferences", "game_profiles"):
                self.stack.get_child_by_name(key).set_sensitive(not waiting)

    def on_link(self, connected: bool, error: str | None) -> None:
        self._cancel_deferred_edits()
        self._connected = connected
        if not connected:
            self.profile_picker.popdown()
        self._link_known = True
        fix = getattr(self, "empty_permission_button", None)
        if fix is not None:
            fix.set_visible(bool(
                not connected
                and getattr(self.worker, "permission_denied", False)
            ))
        if connected:
            self.notice.set_reveal_child(False)
            self.stack.set_sensitive(True)
            if self.game_profiles_page is not None:
                self.game_profiles_page.refresh()
            return
        receiver_ready = getattr(self.worker, "waiting_for_mouse", False) is True
        waiting = receiver_ready and (
            self._showing_last or (self._state is not None and self._state.via_receiver)
        )
        self._state = None
        self._state_generation = None
        self._last_state_signature = None
        self._last_device_signature = None
        self._profile_names_key = None
        raw_reports = getattr(self, "include_raw_report", None)
        if raw_reports is not None:
            raw_reports.set_active(False)
        self._show_last_settings(waiting)
        if waiting:
            self.header_status.set_text("WAITING")
            self.header_status.remove_css_class("charging")
            self.header_status.add_css_class("offline")
            self.notice_label.set_text("Showing last known settings. Move the mouse to reconnect.")
            self.notice.set_reveal_child(True)
            if self.game_profiles_page is not None:
                self.game_profiles_page.refresh()
            return
        self._refresh_profile_controls()
        self.stack.set_sensitive(True)
        current = self.stack.get_visible_child_name()
        if current not in ("preferences", "game_profiles"):
            self.stack.set_visible_child_name("empty")
        self.empty_page.set_description(error or "Waiting for an ATK/VXE mouse…")
        self.notice.set_reveal_child(False)
        for key, button in self.nav_buttons.items():
            button.set_sensitive(key in ("overview", "preferences", "game_profiles"))
            button.remove_css_class("active")
        self.nav_buttons[
            current if current in ("preferences", "game_profiles") else "overview"
        ].add_css_class("active")
        self.header_model.set_text("NO MOUSE")
        self.set_title("ATK Control")
        self.header_status.set_text("WAITING" if receiver_ready else "OFFLINE")
        self.header_status.remove_css_class("charging")
        self.header_status.add_css_class("offline")
        self.hero_link.set_text("OFFLINE")
        self.hero_link.remove_css_class("charging")
        self.hero_link.add_css_class("offline")
        self.hero_receiver.set_text("—")
        self.battery_big.set_text("—")
        self.battery_suffix.set_text("")
        self.battery_rail.set_state(None, None)
        self.hero_charging.set_text("NO DATA")
        self.hero_model.set_text("No mouse connected")
        self.hero_sub.set_text("Connect a receiver or USB cable.")
        self.hero_firmware.set_text("—")
        self.hero_sensor.set_text("—")
        self.sidebar_device.set_text("RECEIVER CONNECTED" if receiver_ready else "NO DEVICE")
        self.sidebar_link.set_text("Move the mouse to wake it" if receiver_ready else "Waiting for a receiver")
        self.sidebar_battery.set_text("—")
        for label in self.device_values.values():
            label.set_text("—")
        self.dpi_active_number.set_text("—")
        self.metric_values["dpi"].set_text("—")
        self.metric_values["polling"].set_text("—")
        self.metric_values["profile"].set_text("—")
        for key in ("dpi", "polling", "profile"):
            self._update_metric_a11y(key)
        self.dpi_active_meta.set_text("Waiting for a mouse")
        self.dpi_active_note.set_text("")
        if self.game_profiles_page is not None:
            self.game_profiles_page.refresh()

    def on_state(self, state: MouseState, changed: set[str],
                 caps: devices.Capabilities | None = None, *,
                 generation: int | None = None) -> None:
        if generation is None:
            generation = self._worker_generation()
        if self._target_changed(self._state, state, generation):
            self._cancel_deferred_edits()
        self._state_generation = generation
        self._state = state
        self._show_last_settings(False)
        # The worker publishes the controller's capabilities with the state;
        # rebuilding them here would drop its per-model adjustments.
        self._caps_snapshot = caps
        self._connected = True
        # The worker re-emits the full state on every live poll. Rebuilding
        # every page when nothing rendered changed is expensive on an idle
        # GTK window, so compare the pure rendered-field signature.
        signature = state_signature(state)
        if not state_needs_redraw(signature, self._last_state_signature, changed):
            self._refresh_devices_if_changed(state)
            self._request_range_probe()
            return
        self._last_state_signature = signature
        telemetry = bool(state.telemetry_only)
        reason = read_only_reason(state)
        if telemetry:
            notice = f"{reason} Open Device to request support for settings."
        elif state.read_only:
            notice = f"{reason} Open Device to save a report and request support."
        elif state.support == "experimental" or (state.protocol == "v2" and state.support != "verified"):
            notice = "Experimental support. Record your settings before making changes."
        else:
            notice = ""
        if not state.dpi_writable and not (telemetry or state.read_only):
            notice = (notice + " DPI and colours are read-only.").strip()
        self.notice_label.set_text(notice)
        self.notice.set_reveal_child(bool(notice))
        locked = telemetry or state.read_only
        for key, button in self.nav_buttons.items():
            button.set_sensitive(not (locked and key in ("buttons", "performance", "dpi", "lighting")))
        if self.stack.get_visible_child_name() == "empty":
            target = self._last_page
            if locked and target in ("buttons", "performance", "dpi", "lighting"):
                target = "overview"
            self._select_page(target, remember=False)
        if locked and self.stack.get_visible_child_name() not in (
            "overview", "device", "game_profiles", "preferences"
        ):
            self._select_page("overview", remember=False)
        self.stack.set_sensitive(True)
        self._loading = True
        try:
            caps = self._caps()
            self._update_header(state, caps)
            self._update_overview(state, caps)
            self._update_buttons(state)
            self._update_performance(state, caps)
            self._update_dpi(state, caps)
            self._update_lighting(state)
            self._update_device(state)
            for key, note in (("angle", self.angle_lock), ("lighting", self.lighting_lock),
                              ("polling", self.polling_lock)):
                reason = state.feature_reasons.get(key)
                note.set_visible(bool(reason and state.feature_access.get(key) == "read-only"))
                note.set_text(f"Read-only · {reason}" if reason else "")
            if state.feature_access:
                self._apply_access(state)
            self._last_device_signature = self._device_signature()
            if self.game_profiles_page is not None:
                self.game_profiles_page.refresh()
        finally:
            self._loading = False
        self._request_range_probe()

    def _apply_access(self, state: MouseState) -> None:
        controls = {
            "polling": (self.rate_box, self.metric_buttons["polling"]),
            "lift_off": (self.lod_buttons_box,),
            "motion_sync": (self.dash_motion, self.perf_sync),
            "ripple": (self.dash_ripple, self.perf_ripple),
            "straight_line": (self.dash_line, self.perf_line),
            "sensor_mode": (self.sensor_mode_card,), "angle": (self.angle_card,),
            "debounce": (self.debounce_dd,), "sleep": (self.sleep_dd,),
            "profile": (self.metric_buttons["profile"], self.profile_card),
            "lighting": (self.lighting_card,),
            "ultra_long_range": (self.range_switch,),
        }
        for feature, widgets in controls.items():
            for widget in widgets:
                widget.set_sensitive(state.can_write(feature))
                widget.set_tooltip_text(state.feature_reasons.get(feature))

    def _update_header(self, state: MouseState, caps) -> None:
        label = "USB"
        if not state.wired:
            label = (f"{state.polling_rate:,} Hz"
                     if state.polling_observed and not state.telemetry_only else "Wireless")
        self.header_model.set_text(state.connected_name.upper())
        self.set_title(f"ATK Control — {state.connected_name}")
        self.header_status.set_text(label)
        self.header_status.remove_css_class("offline")
        if state.charging:
            self.header_status.add_css_class("charging")
        else:
            self.header_status.remove_css_class("charging")

    def _update_overview(self, state: MouseState, caps) -> None:
        if state.battery is None:
            self.battery_big.set_text("—")
            self.battery_suffix.set_text("")
        else:
            self.battery_big.set_text(str(max(0, min(100, state.battery))))
            self.battery_suffix.set_text("%")
        self.battery_rail.set_state(state.battery, state.charging)
        if state.battery is None:
            self.hero_charging.set_text("NO DATA")
        elif state.charging:
            self.hero_charging.set_text("CHARGING")
        elif state.wired:
            self.hero_charging.set_text("USB POWER")
        else:
            self.hero_charging.set_text("BATTERY")
        self.hero_model.set_text(state.connected_name)
        self.hero_sub.set_text(self._support_label(state))
        link = state.link_label
        self.hero_link.set_text("USB" if state.wired else "WIRELESS")
        self.hero_link.remove_css_class("offline")
        self.hero_receiver.set_text(link)
        self.hero_firmware.set_text(
            state.firmware or ("not reported" if state.via_receiver else "—")
        )
        self.hero_sensor.set_text(state.sensor or "—")
        self.sidebar_device.set_text(state.connected_name.upper())
        self.sidebar_battery.set_text(
            f"{state.battery}%" if state.battery is not None else "—"
        )
        names = self._profile_service.names if self._profile_service is not None else None
        if state.profile:
            profile = (
                profile_choice_label(names, state.profile)
                if names
                else f"Profile {state.profile}"
            )
        else:
            profile = self._support_label(state)
        self.sidebar_link.set_text(f"{link}\n{profile}")
        self.sidebar_link.set_tooltip_text(f"{link}\n{profile}")
        locked = bool(state.read_only or state.telemetry_only)
        if state.telemetry_only:
            for key in ("dpi", "polling", "profile"):
                self.metric_values[key].set_text("—")
        else:
            resolution = f"{state.dpi:,}"
            if state.dpi_y != state.dpi:
                resolution += f" × {state.dpi_y:,}"
            self.metric_values["dpi"].set_wrap(True)
            self.metric_values["dpi"].set_text(resolution)
            self.metric_values["polling"].set_text(f"{state.polling_rate:,} Hz")
            if state.profile:
                self.metric_values["profile"].set_text(
                    profile_name(names, state.profile)
                    if names
                    else f"{state.profile}/4"
                )
                if names:
                    self.metric_buttons["profile"].set_tooltip_text(
                        profile_choice_label(names, state.profile)
                    )
                else:
                    self.metric_buttons["profile"].set_tooltip_text(
                        f"Profile {state.profile} of 4"
                    )
            else:
                self.metric_values["profile"].set_text("—")
        available = {"dpi": state.dpi_writable, "polling": True, "profile": state.profile is not None}
        for key in available:
            self._update_metric_a11y(key)
            self.metric_buttons[key].set_sensitive(not locked and available[key])
        self._set_switch(self.dash_motion, state.motion_sync, self.dash_motion_row)
        self._set_switch(self.dash_ripple, state.ripple_control, self.dash_ripple_row)
        self._set_switch(self.dash_line, state.straight_line, self.dash_line_row)
        self.metrics.set_visible(not state.telemetry_only)
        self.motion_divider.set_visible(state.motion_sync is not None and state.ripple_control is not None)
        self.tracking_divider.set_visible(state.straight_line is not None and (
            state.ripple_control is not None or state.motion_sync is not None))
        self.quick_card.set_visible(not state.telemetry_only and any(
            row.get_visible() for row in (self.dash_motion_row, self.dash_ripple_row, self.dash_line_row)
        ))
        for switch in (self.dash_motion, self.dash_ripple, self.dash_line):
            switch.set_sensitive(not locked)
        self.overview_more.set_sensitive(not locked)
        self.overview_more.set_visible(not state.telemetry_only)

    @staticmethod
    def _support_label(state: MouseState) -> str:
        if state.telemetry_only:
            return "HUB identity · Read-only" if state.support == "recognised" else "Battery only"
        if state.read_only:
            return "Read-only access"
        if state.support == "verified":
            return "Verified model"
        if state.support == "experimental":
            return "Experimental support"
        return "Settings available"

    @staticmethod
    def _set_switch(switch: Gtk.Switch, value: bool | None, row: Gtk.Widget | None = None) -> None:
        if value is None:
            if row is not None:
                row.set_visible(False)
            return
        if row is not None:
            row.set_visible(True)
        if switch.get_active() != bool(value):
            switch.set_active(bool(value))

    def _update_performance(self, state: MouseState, caps) -> None:
        # report-rate pills
        rates = tuple(caps.polling_rates)
        if getattr(self, "_poll_rates_signature", None) != rates:
            for child in list(self.rate_box):
                self.rate_box.remove(child)
            self.poll_buttons.clear()
            for hz in rates:
                button = Gtk.Button(label=f"{hz:,}")
                button.add_css_class("pill")
                button.set_tooltip_text(f"{hz:,} Hz")
                button.connect("clicked", lambda _b, value=hz: self._set_polling(value))
                self.poll_buttons[hz] = button
                self.rate_box.append(button)
            self._poll_rates_signature = rates
        for hz, button in self.poll_buttons.items():
            self._set_active(button, hz == state.polling_rate)
            self._set_a11y_label(
                button,
                f"{hz:,} Hz report rate" + (
                    ", active" if hz == state.polling_rate else ""
                ),
            )
        self.rate_hint.set_visible(state.polling_rate not in caps.polling_rates)
        self.rate_hint.set_text(f"Current rate {state.polling_rate:,} Hz")
        self._set_switch(self.perf_sync, state.motion_sync, self.perf_sync_row)
        self._set_switch(self.perf_ripple, state.ripple_control, self.perf_ripple_row)
        self._set_switch(self.perf_line, state.straight_line, self.perf_line_row)
        range_access = state.feature_access.get("ultra_long_range")
        self.range_card.set_visible(range_access in ("read-only", "writable"))
        self._set_switch(self.range_switch, state.ultra_long_range, self.range_row)
        self.sensor_mode_card.set_visible(bool(state.supports_performance_mode))
        if state.supports_performance_mode:
            current_mode = state.sensor_mode if state.sensor_mode is not None else 0
            for mode, button in self.sensor_mode_buttons.items():
                button.set_visible(mode < 2 or bool(state.supports_sensor_max))
                self._set_active(button, mode == current_mode)
                label = button.get_label() or "Sensor mode"
                self._set_a11y_label(
                    button,
                    f"Sensor mode: {label}"
                    + (", active" if mode == current_mode else ""),
                )
            self.sensor_mode_readonly.set_visible(current_mode == 3)
            self.sensor_mode_readonly.set_text(
                "Competitive MAX 13K is active (read-only)."
                if current_mode == 3 else ""
            )
            self.sensor_mode_desc.set_visible(current_mode in self.sensor_mode_descriptions)
            self.sensor_mode_desc.set_text(
                self.sensor_mode_descriptions.get(current_mode, "")
            )

        self.angle_card.set_visible(bool(state.supports_angle))
        if state.supports_angle:
            angle = state.angle_degrees or 0
            if self.angle_scale.get_value() != angle:
                self.angle_scale.set_value(angle)
            self.angle_value.set_text(f"{angle}°")
            self.angle_switch.set_active(bool(state.angle_enabled))

        choices = tuple(caps.lift_off_choices)
        if getattr(self, "_lod_choices_signature", None) != choices:
            for child in list(self.lod_buttons_box):
                self.lod_buttons_box.remove(child)
            self._lod_dropdown = None
            if len(choices) > 3:
                dropdown = Gtk.DropDown.new_from_strings([f"{mm:g} mm" for _, mm in choices])
                self._set_a11y_label(dropdown, "Lift-off distance")
                dropdown.connect("notify::selected", self._lod_selected)
                self.lod_buttons_box.append(dropdown)
                self._lod_dropdown = dropdown
            else:
                for code, millimetres in choices:
                    button = Gtk.Button(label=f"{millimetres:g} mm")
                    button.add_css_class("pill")
                    button.connect("clicked", lambda _b, value=code: self._set_lod(value))
                    self.lod_buttons_box.append(button)
            self._lod_choices_signature = choices
        if self._lod_dropdown is not None:
            selected = next((i for i, (code, _) in enumerate(choices) if code == state.lod_code),
                            Gtk.INVALID_LIST_POSITION)
            # Gtk.DropDown can retain its previous item for an invalid index.
            self._lod_dropdown.set_visible(selected != Gtk.INVALID_LIST_POSITION)
            if selected != Gtk.INVALID_LIST_POSITION:
                self._lod_dropdown.set_selected(selected)
        else:
            for button, (code, millimetres) in zip(
                list(self.lod_buttons_box), choices
            ):
                self._set_active(button, state.lod_code == code)
                self._set_a11y_label(
                    button,
                    f"{millimetres:g} mm lift-off"
                    + (", active" if state.lod_code == code else ""),
                )
        known_codes = [code for code, _mm in caps.lift_off_choices]
        self.lod_note.set_visible(state.lod_code is not None and state.lod_code not in known_codes)
        if state.lod_code is not None and state.lod_code not in known_codes:
            self.lod_note.set_text(
                f"This firmware reports lift-off level {state.lod_code}, which is not in the "
                "verified map. Changes are locked to preserve this level."
            )

        # An observed value outside the allowed list must not become selectable.
        debounce = [f"{v} ms" for v in caps.debounce_options]
        if self._dropdown_values(self.debounce_dd) != debounce:
            self.debounce_dd.set_model(Gtk.StringList.new(debounce))
        if state.debounce_ms in caps.debounce_options:
            self.debounce_dd.set_selected(caps.debounce_options.index(state.debounce_ms))
        else:
            self.debounce_dd.set_selected(Gtk.INVALID_LIST_POSITION)
        self.debounce_dd.set_sensitive(state.debounce_ms is not None)
        sleep = [self._sleep_label(v) for v in caps.sleep_options]
        if self._dropdown_values(self.sleep_dd) != sleep:
            self.sleep_dd.set_model(Gtk.StringList.new(sleep))
        if state.sleep_seconds in caps.sleep_options:
            self.sleep_dd.set_selected(caps.sleep_options.index(state.sleep_seconds))
        else:
            self.sleep_dd.set_selected(Gtk.INVALID_LIST_POSITION)
        self.sleep_dd.set_sensitive(state.sleep_seconds is not None)

    def _set_polling(self, hz: int) -> None:
        if not self._loading:
            self._submit_edit("polling", hz, guard=self._request_guard())

    def _set_sensor_mode(self, mode: int) -> None:
        if not self._loading:
            self._submit_edit("sensor_mode", mode, key="sensor_mode", guard=self._request_guard())

    @staticmethod
    def _sleep_label(seconds: int) -> str:
        if seconds < 60:
            return f"{seconds} s"
        if seconds % 60:
            return f"{seconds // 60} min {seconds % 60} s"
        return f"{seconds // 60} min"

    @staticmethod
    def _dropdown_values(dropdown: Gtk.DropDown) -> list[str]:
        model = dropdown.get_model()
        if model is None:
            return []
        return [model.get_string(i) for i in range(model.get_n_items())]

    def _dpi_sync_enabled(self) -> bool:
        if self._state and self._state.feature_access and not self._state.can_write("xy_dpi"):
            return True
        return bool(self.sync_dpi_check.get_active())

    def _set_dpi_sync_checked(self, checked: bool) -> None:
        previous = self._loading
        self._loading = True
        try:
            self.sync_dpi_check.set_active(checked)
        finally:
            self._loading = previous

    def _apply_dpi_sync_controls(self, state: MouseState, caps) -> None:
        writable = bool(state.dpi_writable)
        xy_writable = not (state.feature_access and not state.can_write("xy_dpi"))
        synced = not xy_writable or bool(self.sync_dpi_check.get_active())
        note = f"{caps.sensor.name} · {caps.sensor.min_dpi:,}–{caps.sensor.max_dpi:,} DPI"
        if writable and synced:
            note += " · X and Y move together"
        elif not writable:
            note += " · read-only"
        self.dpi_active_note.set_text(note)
        for index, row in enumerate(self.dpi_rows):
            if index < state.stage_count:
                row["y"].set_sensitive(writable and not synced)

    def _dpi_sync_toggled(self, _check: Gtk.CheckButton) -> None:
        if self._loading or self._state is None:
            return
        self._apply_dpi_sync_controls(self._state, self._caps())

    def _update_dpi(self, state: MouseState, caps) -> None:
        writable = bool(state.dpi_writable)
        self.dpi_active_number.set_text(f"{state.dpi:,}")
        self.dpi_active_meta.set_text(
            f"Stage {state.active_stage + 1} of {state.stage_count} · {state.dpi:,} × {state.dpi_y:,}"
        )
        xy_writable = not (state.feature_access and not state.can_write("xy_dpi"))
        if not xy_writable:
            self._set_dpi_sync_checked(True)
            self.sync_dpi_check.set_sensitive(False)
        else:
            target = (self._state_generation, state.cid, state.mid, state.profile)
            if target != self._dpi_sync_target and state.stages:
                all_equal = all(x == y for x, y in state.stages[:state.stage_count])
                self._set_dpi_sync_checked(all_equal)
                self._dpi_sync_target = target
            self.sync_dpi_check.set_sensitive(writable)
        self._apply_dpi_sync_controls(state, caps)
        can_change_count = bool(state.supports_stage_count)
        restriction = (capabilities.dpi_restriction(state, caps, *state.stages[-1])
                       if state.stages and state.feature_access and can_change_count else None)
        self.add_stage_button.set_sensitive(
            writable and can_change_count and state.stage_count < 8 and not restriction)
        self.add_stage_button.set_tooltip_text(restriction or "Copy the last stage")
        self.remove_stage_button.set_sensitive(writable and can_change_count and state.stage_count > 1)
        step = 10 if caps.sensor.family == "ultra" and caps.sensor.max_dpi <= 42000 else 50
        for index, row in enumerate(self.dpi_rows):
            visible = index < state.stage_count
            row["row"].set_visible(visible)
            if not visible:
                continue
            active = index == state.active_stage
            if active:
                row["row"].add_css_class("stage-active")
            else:
                row["row"].remove_css_class("stage-active")
            x, y = state.stages[index] if index < len(state.stages) else (0, 0)
            for spin, value in ((row["x"], x), (row["y"], y)):
                spin.get_adjustment().set_lower(caps.sensor.min_dpi)
                spin.get_adjustment().set_upper(caps.sensor.max_dpi)
                spin.get_adjustment().set_step_increment(step)
                spin.get_adjustment().set_page_increment(step * 10)
                if not spin.has_focus() and int(spin.get_value()) != value:
                    spin.set_value(value)
                spin.set_sensitive(writable)
            row["y"].set_sensitive(writable and xy_writable and not self.sync_dpi_check.get_active())
            self._dpi_last[(index, "x")] = int(row["x"].get_value())
            self._dpi_last[(index, "y")] = int(row["y"].get_value())
            if writable and caps.stage_colors and state.supports_stage_colors:
                color = state.stage_colors[index] if index < len(state.stage_colors) else "#ff6b3d"
                current = row["color"].get_rgba()
                target = _gdk_rgba(color)
                if (abs(current.red - target.red) + abs(current.green - target.green)
                        + abs(current.blue - target.blue) > 0.005):
                    row["color"].set_rgba(target)
                row["color"].set_visible(True)
            else:
                row["color"].set_visible(False)
            restriction = (capabilities.dpi_restriction(state, caps, x, y)
                           if state.protocol == "v2" and state.feature_access else None)
            row["activate"].set_sensitive(writable and not active and not restriction)
            row["activate"].set_tooltip_text(restriction)
            row["color"].set_sensitive(writable and not restriction)
            row["color"].set_tooltip_text(restriction)
            row["activate"].set_label("Active" if active else "Use")
            self._set_a11y_label(
                row["activate"],
                f"DPI stage {index + 1} "
                + ("active" if active else "activate"),
            )
        self._update_light_dots(state)

    def _update_light_dots(self, state: MouseState) -> None:
        for child in list(self.light_colour_dots):
            self.light_colour_dots.remove(child)
        for index in range(state.stage_count):
            color = state.stage_colors[index] if index < len(state.stage_colors) else "#ff6b3d"
            dot = Gtk.DrawingArea()
            dot.set_content_width(16)
            dot.set_content_height(16)
            rgba = _rgb_from_hex(color)

            def draw(_area, ctx, width, height, rgb=rgba):
                ctx.arc(width / 2, height / 2, 6.0, 0, 2 * math.pi)
                ctx.set_source_rgba(*rgb, 1.0)
                ctx.fill()

            dot.set_draw_func(draw)
            dot.set_tooltip_text(f"Stage {index + 1}: {color}")
            self.light_colour_dots.append(dot)

    def _update_lighting(self, state: MouseState) -> None:
        available = bool(state.supports_lighting)
        self.lighting_card.set_visible(available)
        self.lighting_unavailable.set_visible(not available)
        if not available:
            reason = state.feature_reasons.get("lighting")
            if reason == "no valid response":
                self.lighting_unavailable_label.set_text(
                    "DPI lighting has not been reported on this connection."
                )
            elif reason == "HUB excludes DPI lighting":
                self.lighting_unavailable_label.set_text(
                    "DPI lighting is not available on this model."
                )
            elif reason:
                self.lighting_unavailable_label.set_text(
                    f"DPI lighting is unavailable on this connection: {reason}."
                )
            else:
                self.lighting_unavailable_label.set_text(
                    "DPI lighting is unavailable on this connection."
                )
            return
        mode = state.led_mode if state.led_mode is not None else 0
        brightness = state.led_brightness if state.led_brightness is not None else 1
        speed = state.led_speed if state.led_speed is not None else 1
        self._light_mode_value = mode
        self._light_brightness_value = brightness
        self._light_speed_value = speed
        for index, button in enumerate(self.light_mode_buttons):
            self._set_active(button, index == mode)
            self._set_a11y_label(
                button,
                f"DPI lighting effect: {button.get_label() or 'Off'}"
                + (", active" if index == mode else ""),
            )
        for index, button in enumerate(self.light_brightness_buttons):
            self._set_active(button, index == brightness)
            button.set_sensitive(mode != 0)
            self._set_a11y_label(
                button,
                f"DPI lighting brightness: {button.get_label() or 'Low'}"
                + (", active" if index == brightness else ""),
            )
        for index, button in enumerate(self.light_speed_buttons):
            self._set_active(button, index == speed)
            button.set_sensitive(mode == 2)
            self._set_a11y_label(
                button,
                f"DPI breathing speed: {button.get_label() or 'Slow'}"
                + (", active" if index == speed else ""),
            )
        color = state.stage_colors[state.active_stage] if (
            state.active_stage < len(state.stage_colors)
        ) else "#ff6b3d"
        self.lighting_preview.set_state(color, mode, brightness)

    @staticmethod
    def _set_active(button: Gtk.Button, active: bool) -> None:
        if active:
            button.add_css_class("active")
        else:
            button.remove_css_class("active")

    def _update_device(self, state: MouseState) -> None:
        self.feature_title.set_text(state.connected_name)
        self.feature_separator.set_visible(not state.telemetry_only or any(
            v is not None for v in (state.wheel_guard_ms, state.dpi_toggle_enabled, state.fast_trigger)
        ))
        self.feature_summary.set_text(
            f"{self._support_label(state)} · {state.link_label} · FW {state.firmware or 'unknown'}"
        )
        values: dict[str, str] = {}
        if not state.telemetry_only:
            rate = f"{state.polling_rate:,} Hz" if state.polling_observed else "Not reported"
            if state.via_receiver and not state.wired and state.receiver_pid:
                ceiling = self._caps().link_ceiling
                if state.polling_observed and state.polling_rate == ceiling:
                    rate += " · Maximum"
                else:
                    rate += f" · up to {ceiling:,} Hz"
            values["Polling rate"] = rate
            locked = state.read_only or state.telemetry_only
            if state.stages:
                mode = "Read-only" if locked or not state.dpi_writable else (
                    "Adjustable" if state.supports_stage_count else "Fixed count"
                )
                values["DPI stages"] = f"{len(state.stages)} · {mode}"
            if state.buttons:
                mode = "Read-only" if locked or not state.supports_button_remap else "Remappable"
                values["Button mapping"] = f"{len(state.buttons)} buttons · {mode}"
            if state.supports_angle and state.angle_degrees is not None:
                angle = f"{state.angle_degrees}°"
                values["Sensor rotation"] = angle if state.angle_enabled else f"Off · saved {angle}"
            if state.supports_lighting:
                writable = state.can_write("lighting") if state.feature_access else not locked
                values["DPI lighting"] = "Available" if writable else "Read-only"
            for title in ("DPI stages", "Button mapping", "Sensor rotation", "DPI lighting"):
                values.setdefault(title, "Unavailable")
        if state.wheel_guard_ms is not None:
            values["Wheel guard"] = f"{state.wheel_guard_ms} ms" if state.wheel_guard_ms else "Off"
        if state.dpi_toggle_enabled is not None:
            values["DPI toggle"] = "On" if state.dpi_toggle_enabled else "Off"
        if state.fast_trigger is not None:
            left, right = state.fast_trigger
            values["Fast trigger"] = f"Left {'on' if left else 'off'} · Right {'on' if right else 'off'}"
        for title, (row, value) in self.feature_rows.items():
            row.set_visible(title in values)
            value.set_text(values.get(title, ""))
        self.extras_note.set_visible(any(k in values for k in ("Wheel guard", "DPI toggle", "Fast trigger")))
        self.device_values["Model"].set_text(state.connected_name)
        self.device_values["Sensor"].set_text(state.sensor or "—")
        self.device_values["Connection"].set_text(state.link_label)
        self.device_values["USB"].set_text(f"{state.vendor_id:04x}:{state.product_id:04x}")
        self.device_values["CID / MID"].set_text(state.identity)
        self.device_values["Receiver"].set_text(
            f"{state.receiver_name} (0x{state.receiver_pid:04x})" if state.receiver_pid else "—"
        )
        self.device_values["Device revision"].set_text(state.usb_bcd or "—")
        self.firmware_value.set_text(state.firmware or "Not reported")
        dongle = state.dongle_firmware
        self.dongle_firmware_value.set_text(f"Receiver firmware {dongle}" if dongle else "")
        self.dongle_firmware_value.set_visible(bool(dongle))
        self._update_device_choices(state)
        self.profile_card.set_visible(state.profile is not None and not state.telemetry_only)
        names = self._profile_service.names if self._profile_service is not None else None
        for number, button in enumerate(self.profile_buttons, start=1):
            self._set_active(button, state.profile == number)
            button.set_sensitive(not state.read_only and not state.telemetry_only)
            choice = (
                profile_choice_label(names, number) if names else f"Profile {number}"
            )
            option = self.profile_options[number - 1]
            option.set_label(f"✓  {choice}" if state.profile == number else choice)
            option.set_sensitive(state.profile != number and self.profile_picker.get_sensitive())
            self._set_a11y_label(option, f"{choice}, current profile" if state.profile == number else choice)
            button.set_tooltip_text(
                f"Current profile: {choice}"
                if state.profile == number else f"Switch to {choice}"
            )
            self._set_a11y_label(
                button,
                f"{choice}, current profile"
                if state.profile == number else f"Switch to {choice}",
            )
        self._refresh_profile_controls()

    def _update_device_choices(self, state: MouseState | None = None) -> None:
        if not hasattr(self.worker, "available_devices"):
            self.devices_card.set_visible(False)
            return
        available = self.worker.available_devices()
        current = self.worker.device_path
        self.devices_card.set_visible(len(available) > 1 or any(i.path != current for i in available))
        for child in list(self.devices_list):
            self.devices_list.remove(child)
        for info in available:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            text.set_hexpand(True)
            receiver = devices.receiver_for(info.product_id, info.product_name)
            title = receiver.name if receiver else info.product_name
            text.append(self._label(title, "row-title"))
            kind = "receiver" if info.is_receiver else "mouse"
            state_text = f"{info.vendor_id:04x}:{info.product_id:04x} · {kind}"
            if info.path == current and state is not None and state.model_name:
                state_text += f" · mouse: {state.model_name}"
            if not info.accessible:
                state_text += " · no permission"
            text.append(self._label(state_text, "row-sub"))
            row.append(text)
            if info.path == current:
                badge = self._label("IN USE", "status-pill")
                badge.set_valign(Gtk.Align.CENTER)
                row.append(badge)
            else:
                button = Gtk.Button(label="Use")
                button.add_css_class("pill")
                button.set_sensitive(info.accessible)
                self._set_a11y_label(button, f"Use {title}")
                button.connect("clicked", lambda _b, path=info.path: self.worker.select_device(path))
                row.append(button)
            self.devices_list.append(row)

    # ---------------------------------------------------------------- support
    def _open_support(self) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri(config.SUPPORT_URL, None)
        except GLib.Error:
            self.toast("Could not open the GitHub support request.")

    def _save_report(self) -> None:
        dialog = Gtk.FileDialog()
        dialog.set_title("Save ATK Control support report")
        name = (
            diagnostics.default_filename()
            if getattr(self.worker, "connected", False)
            else diagnostics.discovery_filename()
        )
        dialog.set_initial_name(name)
        dialog.save(self, None, self._report_saved)

    def _report_include_raw(self) -> bool:
        """Raw bytes are only offered where the opt-in checkbox is visible."""
        checkbox = getattr(self, "include_raw_report", None)
        stack = getattr(self, "stack", None)
        if checkbox is None or stack is None:
            return False
        return bool(
            checkbox.get_active()
            and stack.get_visible_child_name() == "device"
        )

    def _report_saved(self, dialog, result) -> None:
        try:
            gfile = dialog.save_finish(result)
        except GLib.Error:
            return
        if gfile is None or not gfile.get_path():
            return
        try:
            include_raw = self._report_include_raw()
            if hasattr(self.worker, "save_support_report"):
                self.worker.save_support_report(
                    gfile.get_path(),
                    include_raw=include_raw,
                )
                self.toast("Generating support report…")
            elif self._state is not None:
                path = diagnostics.write_report(
                    gfile.get_path(), self._state, self.worker.device_path, self.worker.capabilities
                )
                self.toast(f"Saved {Path(path).name}")
            else:
                path = diagnostics.write_discovery_report(gfile.get_path())
                self.toast(f"Discovery report saved: {Path(path).name}")
        except Exception as exc:
            self.toast(f"Could not save report: {exc}")
        finally:
            checkbox = getattr(self, "include_raw_report", None)
            if checkbox is not None:
                checkbox.set_active(False)

    def toast(self, message: str) -> None:
        toast = Adw.Toast.new(message)
        toast.set_timeout(3)
        self.toast_overlay.add_toast(toast)
