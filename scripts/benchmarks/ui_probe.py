#!/usr/bin/env python3
"""Drive the production GTK window for navigation and stability measurements.

This process is launched by atk_bench.py under a private D-Bus session with a
minimal StatusNotifierWatcher.  It deliberately exercises production UI paths
(the real MainWindow, page selection and tray chooser) without modifying any
application behaviour or touching hardware.
"""

from __future__ import annotations

import argparse
import gc
import json
import statistics
import sys
import threading
import time
import weakref
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import GLib, Gtk  # noqa: E402

from atk_control import ui as ui_module  # noqa: E402
from atk_control.app import AtkApplication  # noqa: E402

PAGES = (
    "overview",
    "buttons",
    "performance",
    "dpi",
    "lighting",
    "device",
    "game_profiles",
    "preferences",
)

_ORIGINAL_CHOOSER = ui_module.TrayStyleChooser
_CHOOSER_REFS: list[weakref.ref] = []


class TrackedChooser(_ORIGINAL_CHOOSER):
    """Production chooser that keeps a weak reference for leak diagnostics."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        _CHOOSER_REFS.append(weakref.ref(self))


# MainWindow.open_tray_chooser() resolves the global in atk_control.ui at call
# time.  Replacing it only in this diagnostic process does not alter the app.
ui_module.TrayStyleChooser = TrackedChooser


def _summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "median": None, "p95": None, "max": None}
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, max(0, int(len(ordered) * 0.95) - 1))]
    return {
        "count": len(values),
        "median": statistics.median(values),
        "p95": p95,
        "max": max(values),
    }


def _ms_since(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0


class Driver:
    def __init__(self, app: AtkApplication, args: argparse.Namespace) -> None:
        self.app = app
        self.args = args
        self.window = None
        self.activated = False
        self.ready_tries = 0
        self.start = 0.0
        self.end = 0.0
        self.bursts = 0
        self.page_switch_ms: dict[str, list[float]] = {page: [] for page in PAGES}
        self.latency_ms: list[float] = []
        self.chooser_open_ms: list[float] = []
        self.chooser_map_ms: list[float] = []
        self.chooser_close_ms: list[float] = []
        self.hide_ms: list[float] = []
        self.show_ms: list[float] = []
        self.object_samples: list[dict[str, object]] = []
        self.errors: list[str] = []
        self._chooser_ref: weakref.ref | None = None
        self._chooser_started = 0.0
        self._chooser_phase_start = 0.0
        self._hide_left = 0
        self._last_object_sample = 0.0
        self._lat_nav = 0
        self._lat_thread: threading.Thread | None = None
        self._lat_stop = threading.Event()
        self._lat_finish_source = 0
        self._lat_index = 0
        self._next_burst_source = 0
        self._finished = False
        self._started = False
        self.time = time.perf_counter

    # -- lifecycle --------------------------------------------------------
    def app_activated(self, _app) -> None:
        if self.activated:
            return
        self.activated = True
        GLib.timeout_add(50, self._wait_ready)

    def _wait_ready(self) -> bool:
        self.ready_tries += 1
        window = self.app.window
        if window is not None and window.get_visible():
            # The private-session watcher should make the tray real.  If the
            # app fell back to a window-only mode, hide/show cycles would not
            # exercise the tray path.
            if self.app.tray is None or not self.app.tray.visible:
                self.errors.append("tray item was not registered")
            self.window = window
            GLib.timeout_add(max(1, int(self.args.settle * 1000)), self._begin)
            return False
        if self.ready_tries > 300:
            self.errors.append("main window did not become visible")
            self._finish()
            return False
        return True

    def _begin(self) -> bool:
        if self._started or self.window is None:
            return False
        self._started = True
        self.start = self.time()
        self.end = self.start + max(5.0, self.args.duration)
        self._record_objects("start")
        self._start_latency_probe()
        return False

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        if self.window is not None:
            try:
                self._record_objects("final")
            except Exception as exc:  # pragma: no cover - diagnostic path
                self.errors.append(f"final object sample failed: {exc}")
            window = self.window
            checks = {
                "angle_timer_zero": getattr(window, "_angle_timer", None) == 0,
                "dpi_timers_empty": not getattr(window, "_dpi_timers", {}),
                "color_timers_empty": not getattr(window, "_color_timers", {}),
                "tray_chooser_closed": getattr(window, "_tray_chooser", None) is None,
                "tray_choosers_released": bool(_CHOOSER_REFS) and all(
                    ref() is None for ref in _CHOOSER_REFS
                ),
            }
        else:
            checks = {}
        payload = {
            "suite": "ui",
            "duration_s": self.args.duration,
            "cycle_interval_s": self.args.cycle_interval,
            "settle_s": self.args.settle,
            "bursts_completed": self.bursts,
            "page_switch_ms": {
                page: _summary(values) for page, values in self.page_switch_ms.items()
            },
            "latency_ms": _summary(self.latency_ms),
            "tray_chooser": {
                "open": _summary(self.chooser_open_ms),
                "map": _summary(self.chooser_map_ms),
                "close": _summary(self.chooser_close_ms),
                "cycles": len(self.chooser_map_ms),
            },
            "hide_show": {
                "hide": _summary(self.hide_ms),
                "show": _summary(self.show_ms),
                "cycles": len(self.hide_ms),
            },
            "object_samples": self.object_samples,
            "checks": checks,
            "errors": self.errors,
        }
        output = Path(self.args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        try:
            self.app._quit()
        except Exception:
            self.app.quit()

    # -- object tracking --------------------------------------------------
    def _record_objects(self, label: str) -> None:
        if self.window is None:
            return
        gc.collect()
        objects = gc.get_objects()
        widgets = sum(isinstance(obj, Gtk.Widget) for obj in objects)
        try:
            toplevels = len(Gtk.Window.list_toplevels())
        except Exception:
            toplevels = None
        self.object_samples.append(
            {
                "label": label,
                "t_s": round(self.time() - self.start, 3),
                "python_objects": len(objects),
                "gtk_widgets": widgets,
                "gtk_toplevels": toplevels,
                "allocated_blocks": sys.getallocatedblocks(),
                "tray_chooser_weakrefs_alive": sum(
                    ref() is not None for ref in _CHOOSER_REFS
                ),
                "tray_chooser_open": getattr(self.window, "_tray_chooser", None) is not None,
                "angle_timer": getattr(self.window, "_angle_timer", None),
                "dpi_timers": len(getattr(self.window, "_dpi_timers", {})),
                "color_timers": len(getattr(self.window, "_color_timers", {})),
            }
        )

    # -- startup / latency probes ----------------------------------------
    def _start_latency_probe(self) -> None:
        duration = max(1.0, self.args.latency_duration)
        self._lat_stop.clear()
        self._lat_index = 0
        self._lat_nav = GLib.timeout_add(25, self._latency_nav)
        self._lat_thread = threading.Thread(target=self._latency_thread, daemon=True)
        self._lat_thread.start()
        self._lat_finish_source = GLib.timeout_add(
            max(1, int(duration * 1000)), self._latency_finish
        )

    def _latency_thread(self) -> None:
        while not self._lat_stop.is_set():
            time.sleep(0.010)
            posted = time.perf_counter()
            GLib.idle_add(self._latency_idle, posted)

    def _latency_idle(self, posted: float) -> bool:
        self.latency_ms.append(max(0.0, (time.perf_counter() - posted) * 1000.0))
        return False

    def _latency_finish(self) -> bool:
        self._lat_finish_source = 0
        self._lat_stop.set()
        if self._lat_nav:
            GLib.source_remove(self._lat_nav)
            self._lat_nav = 0
        if self._lat_thread is not None:
            self._lat_thread.join(timeout=1.0)
            self._lat_thread = None
        # Let idle callbacks already queued by the probe thread dispatch.
        GLib.timeout_add(50, self._latency_done)
        return False

    def _latency_nav(self) -> bool:
        if self.window is None:
            return False
        self._lat_index = (self._lat_index + 1) % len(PAGES)
        self.window._select_page(PAGES[self._lat_index])
        return True

    def _latency_done(self) -> None:
        if self.window is None:
            self._finish()
            return
        # Measure direct page-selection work.  This is deliberately separate
        # from the event-loop lag probe above.
        for _ in range(max(1, self.args.page_rounds)):
            for page in PAGES:
                start = self.time()
                self.window._select_page(page)
                self.page_switch_ms[page].append(_ms_since(start))
        self.window._select_page("overview")
        self._schedule_burst(0.0)

    # -- burst actions ----------------------------------------------------
    def _schedule_burst(self, delay: float) -> None:
        if self._finished:
            return
        self._next_burst_source = GLib.timeout_add(max(1, int(delay * 1000)), self._burst_start)

    def _burst_start(self) -> bool:
        self._next_burst_source = 0
        if self.time() >= self.end:
            self._finish()
            return False
        if self.window is None:
            self._finish()
            return False
        for page in PAGES:
            self.window._select_page(page)
        self.window._select_page("preferences")
        self._open_chooser()
        return False

    def _open_chooser(self) -> None:
        if self.window is None:
            self._after_burst()
            return
        start = self.time()
        try:
            self.window.open_tray_chooser()
        except Exception as exc:
            self.errors.append(f"open_tray_chooser failed: {exc}")
            self._after_burst()
            return
        self.chooser_open_ms.append(_ms_since(start))
        self._chooser_ref = weakref.ref(self.window._tray_chooser) if self.window._tray_chooser else None
        self._chooser_started = start
        self._chooser_phase_start = self.time()
        if self._chooser_ref is None:
            self.errors.append("tray chooser did not open")
            self._after_burst()
            return
        GLib.timeout_add(5, self._poll_chooser_map)

    def _poll_chooser_map(self) -> bool:
        chooser = self._chooser_ref() if self._chooser_ref is not None else None
        if chooser is None:
            self.errors.append("tray chooser disappeared before mapping")
            self._after_burst()
            return False
        if chooser.get_mapped():
            self.chooser_map_ms.append((self.time() - self._chooser_started) * 1000.0)
            self._chooser_started = self.time()
            chooser.close()
            GLib.timeout_add(5, self._poll_chooser_closed)
            return False
        if self.time() - self._chooser_phase_start > 2.0:
            self.errors.append("tray chooser did not map within 2 seconds")
            chooser.close()
            GLib.timeout_add(5, self._poll_chooser_closed)
            return False
        return True

    def _poll_chooser_closed(self) -> bool:
        if getattr(self.window, "_tray_chooser", None) is None:
            self.chooser_close_ms.append((self.time() - self._chooser_started) * 1000.0)
            self._chooser_ref = None
            self._hide_left = 2
            self._hide_cycle()
            return False
        if self.time() - self._chooser_started > 2.0:
            self.errors.append("tray chooser did not close within 2 seconds")
            self._after_burst()
            return False
        return True

    def _hide_cycle(self) -> None:
        if self.window is None:
            self._after_burst()
            return
        if self._hide_left <= 0:
            self._after_burst()
            return
        self._hide_left -= 1
        self._hide_started = self.time()
        self.window.close()
        GLib.timeout_add(5, self._poll_hidden)

    def _poll_hidden(self) -> bool:
        if self.window is not None and not self.window.get_visible():
            self.hide_ms.append((self.time() - self._hide_started) * 1000.0)
            self._show_started = self.time()
            self.app.activate_action("show", None)
            GLib.timeout_add(5, self._poll_shown)
            return False
        if self.time() - self._hide_started > 2.0:
            self.errors.append("window did not hide within 2 seconds")
            self._after_burst()
            return False
        return True

    def _poll_shown(self) -> bool:
        if self.window is not None and self.window.get_visible():
            self.show_ms.append((self.time() - self._show_started) * 1000.0)
            self._hide_cycle()
            return False
        if self.time() - self._show_started > 2.0:
            self.errors.append("window did not show within 2 seconds")
            self._after_burst()
            return False
        return True

    def _after_burst(self) -> None:
        self.bursts += 1
        now = self.time()
        if now - self._last_object_sample >= self.args.object_interval:
            self._last_object_sample = now
            self._record_objects(f"burst-{self.bursts}")
        if now >= self.end:
            self._finish()
            return
        self._schedule_burst(self.args.cycle_interval)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=60.0)
    parser.add_argument("--cycle-interval", type=float, default=10.0)
    parser.add_argument("--settle", type=float, default=3.0)
    parser.add_argument("--latency-duration", type=float, default=5.0)
    parser.add_argument("--page-rounds", type=int, default=10)
    parser.add_argument("--object-interval", type=float, default=60.0)
    parser.add_argument("--output", required=True, type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    app = AtkApplication(start_hidden=False, use_tray=True, page="overview", demo=True)
    driver = Driver(app, args)
    app.connect("activate", driver.app_activated)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
