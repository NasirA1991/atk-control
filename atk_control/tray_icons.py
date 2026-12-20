"""Pure Cairo tray artwork, shared by the SNI and the GTK icon chooser."""
from __future__ import annotations

import math
import sys

import cairo

from .config import DEFAULT_TRAY_COLOR_MODE, DEFAULT_TRAY_STYLE
from .state import MouseState

ICON_SIZE = 64
NATIVE_SIZES = (64, 48, 32, 24, 22, 16)
ACCENT = (1.0, 0.42, 0.24)
CYAN = (0.19, 0.84, 0.77)
INK = (0.035, 0.04, 0.055)
WHITE = (1.0, 1.0, 1.0)
GREY = (0.55, 0.57, 0.62)
RED = (1.0, 0.32, 0.31)
YELLOW = (1.0, 0.72, 0.22)
GREEN = (0.33, 0.86, 0.47)


def _argb_pixmap(surface: cairo.ImageSurface) -> list[tuple[int, int, bytes]]:
    surface.flush()
    data = bytes(surface.get_data())
    width, height = surface.get_width(), surface.get_height()
    stride = surface.get_stride()
    out = bytearray(width * height * 4)
    for y in range(height):
        row = data[y * stride:y * stride + width * 4]
        base = y * width * 4
        end = base + width * 4
        # Cairo ARGB32 uses native byte order; SNI uses network byte order.
        if sys.byteorder == "little":
            out[base:end:4] = row[3::4]
            out[base + 1:end:4] = row[2::4]
            out[base + 2:end:4] = row[1::4]
            out[base + 3:end:4] = row[0::4]
        else:
            out[base:end] = row
    return [(width, height, bytes(out))]


def _rounded(ctx, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def _hex(ctx, cx, cy, radius):
    for index in range(6):
        angle = -math.pi / 2 + index * math.pi / 3
        x = cx + radius * math.cos(angle)
        y = cy + radius * math.sin(angle)
        if index == 0:
            ctx.move_to(x, y)
        else:
            ctx.line_to(x, y)
    ctx.close_path()


def _stack_fill_count(state: MouseState | None, connected: bool) -> int:
    if not connected or state is None or state.battery is None or state.battery <= 0:
        return 0
    return min(5, math.ceil(max(0, min(100, state.battery)) / 20))


def _fill(ctx, color, alpha=1.0):
    ctx.set_source_rgba(*color, alpha)
    ctx.fill()


def _stroke(ctx, color, width, alpha=1.0):
    ctx.set_source_rgba(*color, alpha)
    ctx.set_line_width(width)
    ctx.stroke()


def _rect(ctx, x, y, w, h, r, color, alpha=1.0):
    if w > 0 and h > 0:
        if r:
            _rounded(ctx, x, y, w, h, r)
        else:
            ctx.rectangle(x, y, w, h)
        _fill(ctx, color, alpha)


def _line(ctx, points, color, width, alpha=1.0):
    ctx.move_to(*points[0])
    for point in points[1:]:
        ctx.line_to(*point)
    _stroke(ctx, color, width, alpha)


def _text(ctx, value, cx, cy, size, color, halo):
    ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(size)
    ext = ctx.text_extents(value)
    ctx.move_to(cx - ext.width / 2 - ext.x_bearing, cy - ext.height / 2 - ext.y_bearing)
    ctx.text_path(value)
    ctx.set_source_rgba(*halo, 0.85)
    ctx.set_line_width(1.8)
    ctx.stroke_preserve()
    _fill(ctx, color)


def _progress(ctx, points, level, color, width):
    """Trace a polyline continuously, rather than rounding to whole edges."""
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    remaining = level * sum(lengths)
    if remaining <= 0:
        return
    ctx.move_to(*points[0])
    for a, b, length in zip(points, points[1:], lengths):
        fraction = min(1, remaining / length)
        ctx.line_to(a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)
        remaining -= length
        if remaining <= 0:
            break
    _stroke(ctx, color, width)


def render_tray_icon(state: MouseState | None, connected: bool,
                     style: str = DEFAULT_TRAY_STYLE, *, size: int = ICON_SIZE,
                     color_mode: str = DEFAULT_TRAY_COLOR_MODE,
                     status_colors: bool = True):
    """Render one native-size premultiplied ARGB pixmap from 64-unit artwork."""
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surface)
    ctx.scale(size / ICON_SIZE, size / ICON_SIZE)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    reading = state.battery if connected and state is not None else None
    known = reading is not None
    charging = bool(connected and state is not None and state.charging)
    battery = max(0, min(100, reading)) if reading is not None else 0
    level = battery / 100
    value = str(battery) if known else ("?" if connected else "×")
    mono = color_mode in ("light", "dark")
    fg = (0.10, 0.10, 0.10) if color_mode == "dark" else WHITE
    halo = WHITE if color_mode == "dark" else (0.06, 0.06, 0.06) if mono else INK
    track = fg if mono else GREY
    color = GREY if not known else (
        CYAN if charging else RED if battery <= 15 else YELLOW if battery <= 35 else GREEN
    )
    if mono:
        color = color if status_colors and known and (charging or battery <= 35) else fg
    brand = fg if mono else ACCENT
    digit_color = color if known and (charging or battery <= 15) else fg
    # At small sizes, reserve enough width for three digits.
    def number(x, y, normal=32, triple=25, tint=digit_color):
        _text(ctx, value, x, y, normal if len(value) <= 2 else triple, tint, halo)
    if not known:
        color = track

    if style in ("hex", "hex_progress"):
        points = [(32 + 28 * math.cos(-math.pi / 2 + i * math.pi / 3),
                   32 + 28 * math.sin(-math.pi / 2 + i * math.pi / 3)) for i in range(6)]
        points.append(points[0])
        if style == "hex":
            _hex(ctx, 32, 32, 28)
            _fill(ctx, halo, 0.92 if not mono else 0.50)
            if known and level:
                ctx.save()
                _hex(ctx, 32, 32, 26)
                ctx.clip()
                ctx.rectangle(4, 60 - 56 * level, 56, 56 * level)
                _fill(ctx, color, 0.24)
                ctx.restore()
            border = color if known and battery <= 15 else brand
            _line(ctx, points, border if known else track, 3.4, 1 if known else .48)
        else:
            _line(ctx, points, track, 4.5, .4)
            _progress(ctx, points, max(.01, level) if known else 0, color, 4.5)
        number(32, 32, 33, 25, digit_color)
    elif style == "bars":
        for i, h in enumerate((17, 28, 39, 50)):
            x = 5 + i * 14
            _rect(ctx, x, 57-h, 11, h, 3, track, .32)
            amount = max(0, min(1, level * 4 - i))
            if known and amount:
                _rect(ctx, x, 57-h*amount, 11, h*amount, 3, color)
        if known and not battery:
            _line(ctx, [(5, 58), (15, 58)], color, 4)
    elif style == "reticle":
        for x, y, dx, dy in ((7,7,1,1),(57,7,-1,1),(57,57,-1,-1),(7,57,1,-1)):
            _line(ctx, [(x+dx*12,y),(x,y),(x,y+dy*12)], color, 4.5, 1 if known else .4)
        number(32, 32, 34, 25, fg)
    elif style == "battery":
        _rounded(ctx, 4, 13, 48, 38, 7)
        _stroke(ctx, color, 4, 1 if known else .4)
        _rect(ctx, 54, 24, 6, 16, 2, color, 1 if known else .4)
        _rect(ctx, 9, 18, 38*level, 28, 4, color)
    elif style in ("ring", "ring_number", "dial"):
        start, sweep = (-math.pi/2, math.tau) if style != "dial" else (
            3*math.pi/4, 3*math.pi/2
        )
        ctx.arc(32, 32, 25, start, start+sweep)
        _stroke(ctx, track, 7 if style == "ring" else 5.5, .32)
        if known:
            # A zero reading has a short start marker instead of looking offline.
            ctx.arc(32, 32, 25, start, start+sweep*max(.01, level))
            _stroke(ctx, color, 7 if style == "ring" else 5.5)
        if style != "ring":
            number(32, 34 if style == "dial" else 32, 28, 21, fg)
    elif style in ("number", "digits"):
        number(32, 27 if style == "number" else 32, 40, 29)
        if style == "number":
            _rect(ctx, 5, 50, 54, 7, 3, track, .32)
            _rect(ctx, 5, 50, 54*level, 7, 3, color)
    elif style == "stack":
        cells = 5
        filled = _stack_fill_count(state, connected)
        for index in range(cells):
            _rect(ctx, 11, 4+index*11.5, 42, 8, 3, color if index >= cells-filled else track,
                  1 if index >= cells-filled else .32)
        if known and not battery:
            _line(ctx, [(15, 60), (49, 60)], color, 3)
    elif style == "mouse":
        _rounded(ctx, 13, 3, 38, 58, 19)
        _stroke(ctx, color, 4, 1 if known else .4)
        ctx.save()
        _rounded(ctx, 18, 8, 28, 48, 14)
        ctx.clip()
        ctx.rectangle(18, 56-48*level, 28, 48*level)
        _fill(ctx, color)
        ctx.restore()
        _line(ctx, [(14, 26), (50, 26)], halo, 2.5)
        _rect(ctx, 28.5, 7, 7, 13, 3, fg)
    elif style == "signature":
        _line(ctx, [(10, 44), (32, 5), (54, 44)], brand, 6, 1 if known else .4)
        _line(ctx, [(20, 32), (44, 32)], brand, 6, 1 if known else .4)
        _rect(ctx, 7, 53, 50, 7, 3, track, .32)
        _rect(ctx, 7, 53, max(3, 50*level) if known else 0, 7, 3, color)
    elif style == "capsule":
        _rounded(ctx, 3, 12, 58, 40, 10)
        _fill(ctx, halo, .92)
        ctx.save()
        _rounded(ctx, 5, 14, 54, 36, 8)
        ctx.clip()
        ctx.rectangle(5, 14, 54*level, 36)
        _fill(ctx, color, .8)
        ctx.restore()
        _rounded(ctx, 3, 12, 58, 40, 10)
        _stroke(ctx, color, 3, 1 if known else .4)
        number(32, 32, 31, 24, fg)
    elif style == "rail":
        _rect(ctx, 4, 5, 8, 54, 4, track, .32)
        _rect(ctx, 4, 59-54*level, 8, 54*level, 4, color)
        number(37, 32, 33, 23)
    else:
        return render_tray_icon(state, connected, DEFAULT_TRAY_STYLE, size=size,
                                color_mode=color_mode, status_colors=status_colors)

    if not known and style in ("bars", "battery", "ring", "stack", "mouse", "signature"):
        ctx.arc(32, 32, 16, 0, math.tau)
        _fill(ctx, halo, .96)
        number(32, 32, 27, 23, fg)
    return _argb_pixmap(surface)


def render_tray_pixmaps(state: MouseState | None, connected: bool,
                        style: str = DEFAULT_TRAY_STYLE, **appearance):
    """Advertise multiple native rasters; keep 64 first for older callers."""
    return [render_tray_icon(state, connected, style, size=size, **appearance)[0]
            for size in NATIVE_SIZES]
