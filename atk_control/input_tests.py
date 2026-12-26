"""Short, foreground-only mouse tests. No device grabs, writes or persistent logs."""
from __future__ import annotations

import math
import os
import stat
import struct
import time
from pathlib import Path

_EVENT = struct.Struct("@llHHi")  # Linux input_event: timeval, type, code, value
_RATE, _BUTTONS, _WHEEL, _DPI, _ANGLE = range(5)
_GUIDES = (
    "Move in continuous circles for 5 seconds. This measures motion frames delivered by Linux, "
    "which may differ from the configured USB polling rate.",
    "Click inside the test area. Pairs within 250 ms are counted as quick pairs. "
    "A quick pair alone does not prove a faulty switch.",
    "Scroll up and down inside the test area. Counts are desktop scroll steps.",
    "Mark a 10 cm line. After the countdown, move once along the line from left to right. "
    "Hold still at the end until the test finishes.",
    "After the countdown, move once to the right along a straight edge with your normal grip. "
    "Hold still at the end. Repeat to check consistency before adjusting rotation manually.",
)


def _mouse_node(hidraw: str, sysroot: Path = Path("/sys/class")) -> Path:
    """Require one relative mouse interface on the selected USB device."""
    name = Path(hidraw).name
    if not name.startswith("hidraw") or not name[6:].isdecimal():
        raise ValueError("Raw motion requires a connected physical mouse.")
    hid = (sysroot / "hidraw" / name / "device").resolve(strict=True)
    usb = next((p for p in hid.parents if (p / "idVendor").is_file() and (p / "idProduct").is_file()), None)
    if usb is None:
        raise ValueError("Could not identify the USB connection.")
    matches = []
    for node in (sysroot / "input").glob("event[0-9]*"):
        dev = (node / "device").resolve()
        if usb not in dev.parents:
            continue
        if any(dev.glob("mouse[0-9]*")):
            matches.append(node)
    if len(matches) != 1:
        raise ValueError("Could not match exactly one mouse input on this connection.")
    return matches[0]


def _open_motion(hidraw: str) -> int:
    node = _mouse_node(hidraw)
    expected = (node / "dev").read_text().strip()
    fd = os.open(f"/dev/input/{node.name}", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        actual = f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
        if not stat.S_ISCHR(info.st_mode) or actual != expected or _mouse_node(hidraw) != node:
            raise ValueError("The input device changed. Reconnect and try again.")
    except Exception:
        os.close(fd)
        raise
    return fd


class Motion:
    def __init__(self):
        self.x = self.y = self.frames = 0
        self.moved = False
        self.first = self.last = 0

    def feed(self, data: bytes) -> None:
        if len(data) % _EVENT.size:
            raise ValueError("Incomplete input. Please repeat the test.")
        for sec, usec, kind, code, value in _EVENT.iter_unpack(data):
            if kind == 2 and code in (0, 1):  # REL_X or REL_Y
                self.moved = True
                if code == 0:
                    self.x += value
                else:
                    self.y += value
            elif kind == 0 and code == 3:  # SYN_DROPPED
                raise ValueError("Linux lost input events. Repeat the test.")
            elif kind == 0 and code == 0 and self.moved:
                stamp = sec * 1_000_000 + usec
                if self.frames and stamp < self.last:
                    raise ValueError("Input clock changed. Repeat the test.")
                if not self.frames:
                    self.first = stamp
                self.last = stamp
                self.frames += 1
                self.moved = False

    def result(self, mode: int, dpi: tuple[int, int] | None) -> str:
        if mode == _RATE:
            elapsed = (self.last - self.first) / 1_000_000
            if elapsed < 1 or self.frames < 50:
                return "Too little continuous movement. Try again."
            return f"Average motion rate · {(self.frames - 1) / elapsed:,.0f} Hz over {elapsed:.1f} s"
        if self.x < 100 or abs(self.y) > self.x:
            return "Use a longer, mostly horizontal stroke to the right."
        if mode == _DPI:
            measured = self.x * 2.54 / 10
            delta = f" ({(measured / dpi[0] - 1):+.1%} vs {dpi[0]:,} DPI)" if dpi else ""
            return f"Estimated horizontal DPI · {measured:,.0f}{delta}"
        if dpi and dpi[0] != dpi[1]:
            return "Use equal X and Y DPI before measuring the stroke angle."
        angle = math.degrees(math.atan2(self.y, self.x))
        if abs(angle) < 0.05:
            return "Stroke is level within 0.1°."
        return f"Stroke drift · {abs(angle):.1f}° {'down' if angle > 0 else 'up'}. No correction applied."


def build_tests(window, dialog, body) -> None:
    from gi.repository import GLib, Gtk

    picker = Gtk.DropDown.new_from_strings([
        "Polling rate", "Buttons and double clicks", "Scroll wheel", "DPI accuracy", "Sensor angle",
    ])
    window._set_a11y_label(picker, "Diagnostic test")
    guide = window._label("", "row-sub", wrap=True)
    pad = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    pad.set_size_request(-1, 132)
    pad.add_css_class("card")
    status = window._label("", "title-4", xalign=0.5, wrap=True)
    status.set_justify(Gtk.Justification.CENTER)
    status.set_vexpand(True)
    pad.append(status)
    button = Gtk.Button(label="Start test")
    button.add_css_class("suggested-action")
    for child in (picker, guide, pad, button):
        body.append(child)
    body.append(window._label("Motion tests use the selected mouse. Click and wheel tests receive "
                              "any pointer over the test area. Results stay in this dialog.",
                              "row-sub", wrap=True))
    fd = None
    watch = timer = 0
    running = False
    motion = Motion()
    counts: dict[int, int] = {}
    last: dict[int, float] = {}
    pairs = 0
    deadline = 0.0
    dpi = None
    generation = None
    mode = 0

    def finish(message):
        nonlocal watch, timer, fd, running
        running = False
        if watch:
            GLib.source_remove(watch)
            watch = 0
        if timer:
            GLib.source_remove(timer)
            timer = 0
        if fd is not None:
            os.close(fd)
            fd = None
        button.set_label("Start test")
        picker.set_sensitive(True)
        status.set_text(message)

    def pressed(gesture, _n, _x, _y):
        nonlocal pairs
        if not running or mode != _BUTTONS:
            return
        code = gesture.get_current_button()
        now = time.monotonic()
        if now - last.get(code, -1) <= 0.25:
            pairs += 1
            last.pop(code)
        else:
            last[code] = now
        counts[code] = counts.get(code, 0) + 1
        name = {1: "Left", 2: "Middle", 3: "Right", 8: "Back", 9: "Forward"}.get(code, f"Button {code}")
        status.set_text(f"{name} · {counts[code]} presses\nQuick pairs across buttons · {pairs}")

    def scroll(_controller, _dx, dy):
        if not running or mode != _WHEEL:
            return False
        key = 1 if dy > 0 else -1
        counts[key] = counts.get(key, 0) + int(abs(dy))
        status.set_text(f"Up · {counts.get(-1, 0)}     Down · {counts.get(1, 0)}")
        return True

    def events(source, condition):
        if condition & (GLib.IO_ERR | GLib.IO_HUP | GLib.IO_NVAL):
            finish("Input disconnected.")
            return False
        try:
            data = os.read(source, _EVENT.size * 512)
            if not data:
                raise OSError
            motion.feed(data)
        except BlockingIOError:
            return True
        except ValueError as exc:
            finish(str(exc))
            return False
        except OSError:
            finish("Motion data unavailable.")
            return False
        return True

    def tick():
        nonlocal fd, watch, deadline
        if not window._connected or generation != window._worker_generation() or not window.get_visible() or not window.is_active():
            finish("Connection or window focus changed. Test stopped.")
            return False
        remaining = math.ceil(deadline - time.monotonic())
        if mode in (_BUTTONS, _WHEEL):
            if remaining <= 0:
                finish(status.get_text() if counts else "No input received.")
                return False
            button.set_label(f"Stop · {remaining} s")
        elif fd is None:
            if remaining > 0:
                status.set_text(f"Get ready · {remaining}")
            else:
                try:
                    fd = _open_motion(window.worker.device_path or "")
                    watch = GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT,
                                              GLib.IO_IN | GLib.IO_ERR | GLib.IO_HUP | GLib.IO_NVAL, events)
                except (OSError, ValueError, GLib.Error) as exc:
                    finish(str(exc) if isinstance(exc, ValueError) else
                           "Linux mouse input is unavailable here. Click and wheel tests still work.")
                    return False
                deadline = time.monotonic() + 5
                status.set_text("Move now · 5 s")
        elif remaining <= 0:
            finish(motion.result(mode, dpi))
            return False
        else:
            status.set_text(f"Measuring · {remaining} s")
        return True

    def start(_button):
        nonlocal running, mode, deadline, generation, motion, pairs, dpi, timer
        if running:
            finish(status.get_text() if counts else "Stopped.")
            return
        state = window._state
        if state is None or not window._connected:
            finish("Connect a mouse first.")
            return
        generation = window._worker_generation()
        mode = picker.get_selected()
        dpi = (state.dpi, state.dpi_y) if state.stages_observed and min(state.dpi, state.dpi_y) > 0 else None
        counts.clear()
        last.clear()
        pairs = 0
        motion = Motion()
        running = True
        picker.set_sensitive(False)
        button.set_label("Stop")
        status.set_text("Click here" if mode == _BUTTONS else "Scroll here")
        deadline = time.monotonic() + (30 if mode in (_BUTTONS, _WHEEL) else 3)
        timer = GLib.timeout_add(200, tick)
        tick()

    def changed(*_args):
        guide.set_text(_GUIDES[picker.get_selected()])
        status.set_text("Ready")

    clicks = Gtk.GestureClick.new()
    clicks.set_button(0)
    clicks.connect("pressed", pressed)
    pad.add_controller(clicks)
    wheel = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL |
                                         Gtk.EventControllerScrollFlags.DISCRETE)
    wheel.connect("scroll", scroll)
    pad.add_controller(wheel)
    picker.connect("notify::selected", changed)
    button.connect("clicked", start)
    dialog.connect("unmap", lambda *_: finish("Stopped."))
    dialog.connect("closed", lambda *_: finish("Stopped."))
    changed()
