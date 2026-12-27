#!/usr/bin/env python3
"""Cycle the Game Profiles dialogs, scans and icon cache, checking object release.

Run from the repository root with an X11 or Wayland display:

    GDK_BACKEND=x11 python3 scripts/ui_lifetime_probe.py --cycles 5

The probe uses DemoWorker and an isolated temporary XDG configuration.  It
never opens a HID device, a launcher or a game.  A non-zero exit means a closed
dialog or editor remained strongly referenced.
"""

from __future__ import annotations

import argparse
import atexit
import gc
import json
import os
import shutil
import sys
import tempfile
import time
import weakref
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("GSK_RENDERER", "cairo")
os.environ.setdefault("GTK_A11Y", "none")
_probe_config = tempfile.mkdtemp(prefix="atk-control-lifetime-")
os.environ["XDG_CONFIG_HOME"] = _probe_config
atexit.register(shutil.rmtree, _probe_config, ignore_errors=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from atk_control import game_library, session_recovery  # noqa: E402
from atk_control.game_profiles import (  # noqa: E402
    GameCandidate,
    GameProfileService,
    GameProfileStore,
    profile_name,
)
from atk_control.game_session import AutoRule, GameSessionManager  # noqa: E402
from atk_control.ui import MainWindow  # noqa: E402
from atk_control.worker import DemoWorker  # noqa: E402


class Probe:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.app = Adw.Application(
            application_id="io.github.atkcontrol.LifetimeProbe",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self.app.connect("activate", self.activate)
        self.window = None
        self.worker = None
        self.service = None
        self.manager = None
        self.page = None
        self.cycles = 0
        self.scans = 0
        self.failures: list[str] = []
        self.refs: dict[str, weakref.ref] = {}
        self.icon_loaded = False
        self.icon_invalidated = False
        self.widget_counts: list[int] = []
        self._scan_patch = None

    def activate(self, _app) -> None:
        try:
            self.worker = DemoWorker(lambda *_: None, lambda *_: None)
            self.service = GameProfileService(GameProfileStore.load())
            self.service.observe(
                self.worker.state,
                self.worker.device_info,
                generation=self.worker.generation,
            )
            assert self.service.active_id is not None
            self.service.save_names(("Competitive", "Everyday", "Adventure", "Creative"))
            self.service.merge_scan(
                [
                    GameCandidate(
                        id="steam:probe:101",
                        title="Amber Summit",
                        source="Steam",
                        provider="steam",
                        provider_id="101",
                        context="probe",
                    )
                ],
                scanned_at=time.time() - 300,
            )
            icon = ROOT / "data" / "icons" / "hicolor" / "16x16" / "apps" / "atk-control.png"
            self.service.add_manual_game("Icon Probe", icon={"kind": "file", "value": str(icon)})
            self.service.set_target_slot(1)
            self.service.set_game_links(1, ["steam:probe:101"])
            self.window = MainWindow(
                self.worker,
                initial_page="game_profiles",
                profile_service=self.service,
            )
            self.app.add_window(self.window)
            self.window.present()
            self.window.on_link(True, None)
            self.window.on_state(self.worker.state, set(), self.worker.capabilities)
            self.window.on_profiles_changed()
            self.manager = GameSessionManager(
                worker=self.worker,
                rule_provider=lambda: AutoRule(
                    self.service.active_id, False, self.service.target_slot() or 1
                ),
                on_change=self.window.on_game_session_changed,
                dispatcher=lambda callback: callback(),
                slot_label=lambda slot: profile_name(self.service.names, slot),
            )
            self.window.game_session = self.manager
            self.manager.on_link(True)
            self.manager.on_state(self.worker.state)
            self.manager.refresh_rule()
            self.window.on_game_session_changed(self.manager.view)
            self.page = self.window.game_profiles_page
            GLib.timeout_add(350, self.start_cycle)
        except Exception:
            import traceback

            traceback.print_exc()
            self.failures.append("activation failed")
            GLib.idle_add(self.app.quit)

    def schedule(self, delay_ms: int, callback) -> None:
        GLib.timeout_add(delay_ms, callback)

    def check_dead(self, label: str) -> None:
        gc.collect()
        if self.refs.get(label) is not None and self.refs[label]() is not None:
            self.failures.append(label)
        self.refs.pop(label, None)

    def start_cycle(self) -> bool:
        if self.cycles >= self.args.cycles:
            return self.start_scans()
        library = self.page.library
        self.refs["row"] = weakref.ref(next(iter(library._rows.values())))
        library.search.set_text("no matches anywhere")
        library._search_changed()
        self.schedule(150, self.after_library)
        return False

    def after_library(self) -> bool:
        self.check_dead("row")
        loader = getattr(self.page, "_icon_loader", None)
        if loader is not None:
            cache = getattr(loader, "_cache", {})
            if cache:
                self.icon_loaded = True
            loader.invalidate()
            if not getattr(loader, "_cache", {}):
                self.icon_invalidated = True
        self.page.library.search.set_text("")
        self.page.library._search_changed()
        self.schedule(150, self.open_editor)
        return False

    def open_editor(self) -> bool:
        dialog = self.page.library
        if dialog is None:
            self.failures.append("editor parent disappeared")
            return False
        dialog._open_editor(None)
        if dialog._editor is None:
            self.failures.append("editor did not open")
            return False
        chooser = Mock()
        chooser.open_finish.return_value = Gio.File.new_for_path(
            str(Path(_probe_config) / "Game_Test.exe")
        )
        dialog._editor._context_chosen(chooser, None)
        if dialog._editor.name_entry.get_text() != "Game Test":
            self.failures.append("manual executable did not suggest a game name")
        self.refs["editor"] = weakref.ref(dialog._editor)
        self.refs["editor_dialog"] = weakref.ref(dialog._editor.dialog)
        self.schedule(150, self.close_editor)
        return False

    def close_editor(self) -> bool:
        dialog = self.page.library
        if dialog is not None and dialog._editor is not None:
            dialog._editor.close()
        self.schedule(150, self.after_editor)
        return False

    def after_editor(self) -> bool:
        self.check_dead("editor")
        self.check_dead("editor_dialog")
        if self.page.library._editor is not None:
            self.failures.append("editor reference not cleared")
        self.page._open_preview()
        if self.page._preview_dialog is None:
            self.failures.append("preview did not open")
        else:
            self.refs["preview"] = weakref.ref(self.page._preview_dialog)
            self.refs["preview_dialog"] = weakref.ref(self.page._preview_dialog.dialog)
            self.schedule(150, self.close_preview)
        return False

    def close_preview(self) -> bool:
        if self.page._preview_dialog is not None:
            self.page._preview_dialog.close()
        self.schedule(150, self.after_preview)
        return False

    def after_preview(self) -> bool:
        self.check_dead("preview")
        self.check_dead("preview_dialog")
        assert session_recovery.write_record(
            session_id=f"probe-{self.cycles}",
            enrollment_id=self.service.active_id,
            source="gamemode",
            baseline=1,
            target=2,
            generation=self.worker.generation,
        )
        self.manager.refresh_recovery()
        self.window.on_game_session_changed(self.manager.view)
        self.page._review_recovery()
        if self.page._recovery_dialog is None:
            self.failures.append("recovery dialog did not open")
            return self.finish_review()
        self.refs["recovery_dialog"] = weakref.ref(self.page._recovery_dialog)
        self.schedule(200, self.close_recovery)
        return False

    def close_recovery(self) -> bool:
        if self.page._recovery_dialog is not None:
            self.page._recovery_dialog.close()
        self.schedule(200, self.after_recovery)
        return False

    def after_recovery(self) -> bool:
        self.check_dead("recovery_dialog")
        if self.page._recovery_dialog is not None:
            self.failures.append("recovery dialog reference not cleared")
        self.finish_review()
        self.cycles += 1
        gc.collect()
        self.widget_counts.append(
            sum(isinstance(obj, Gtk.Widget) for obj in gc.get_objects())
        )
        if self.cycles >= self.args.cycles:
            return self.start_scans()
        self.schedule(150, self.start_cycle)
        return False

    def finish_review(self) -> bool:
        session_recovery.clear_record()
        if self.manager is not None:
            self.manager.dismiss_recovery()
            self.window.on_game_session_changed(self.manager.view)
        return False

    def start_scans(self) -> bool:
        self._scan_patch = patch.object(
            game_library,
            "scan_installed_games",
            lambda **_kwargs: game_library.LibraryScan((), time.time(), (), True),
        )
        self._scan_patch.start()
        self.schedule(100, self.run_scan)
        return False

    def run_scan(self) -> bool:
        if self.scans >= 3:
            games = [
                GameCandidate(f"steam:probe:{n}", f"Scroll test {n}", "Steam", "steam", str(n))
                for n in range(1000, 1500)
            ]
            if not self.service.merge_scan(games):
                self.failures.append("could not seed scroll test")
                return self.finish()
            self.page.refresh()
            self.schedule(250, self.scroll_to_last)
            return False
        self.scans += 1
        self.page.library._scan_games()
        self.schedule(100, self.after_scan)
        return False

    def after_scan(self) -> bool:
        if self.page.library is not None and self.page.library._scanning:
            self.schedule(50, self.after_scan)
            return False
        self.schedule(50, self.run_scan)
        return False

    def scroll_to_last(self) -> bool:
        library = self.page.library
        if not 0 < len(library._rows) < 100:
            self.failures.append("expected a bounded set of populated game rows")
        adjustment = library.viewport.get_vadjustment()
        adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
        self.schedule(300, self.check_last)
        return False

    def check_last(self) -> bool:
        library = self.page.library
        key = "steam:probe:1499"
        if key not in library._rows:
            self.failures.append("last game was unreachable")
            return self.finish()
        with patch.object(self.page, "offer_detection"):
            library._rows[key].set_selected(3)
        library.search.set_text("Scroll test 1499")
        library._search_changed()
        if (list(library._rows) != [key] or library._rows[key].get_selected() != 3
                or self.service.links().get(key) != 3):
            self.failures.append("scrolled assignment changed after filtering")
        return self.finish()

    def finish(self) -> bool:
        if self._scan_patch is not None:
            self._scan_patch.stop()
            self._scan_patch = None
        loader = getattr(self.page, "_icon_loader", None)
        if loader is not None:
            loader.close()
        if self.page.library is not None:
            self.page.library.close()
        if self.manager is not None:
            self.manager.close()
        self.window.destroy()
        self.app.quit()
        return False

    def payload(self) -> dict[str, object]:
        return {
            "cycles": self.cycles,
            "scans": self.scans,
            "icon_loaded": self.icon_loaded,
            "icon_invalidated": self.icon_invalidated,
            "widget_counts": self.widget_counts,
            "failures": self.failures,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=5)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if not 1 <= args.cycles <= 100:
        parser.error("--cycles must be between 1 and 100")
    probe = Probe(args)
    try:
        probe.app.run([])
    except Exception:
        import traceback

        traceback.print_exc()
        probe.failures.append("application failed")
    payload = probe.payload()
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2), flush=True)
    return 1 if probe.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
