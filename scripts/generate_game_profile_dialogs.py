#!/usr/bin/env python3
"""Capture the local Game Profiles dialogs and recovery surface.

Run from a checkout with a display:

    GDK_BACKEND=x11 python3 scripts/generate_game_profile_dialogs.py

The script uses the real GTK client, DemoWorker and a private temporary XDG
configuration.  It never opens a HID device and never writes mouse settings.
The game library and names are synthetic demo data.
"""

from __future__ import annotations

import argparse
import atexit
import os
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("GSK_RENDERER", "cairo")
os.environ.setdefault("GTK_A11Y", "none")
_dialog_config = tempfile.mkdtemp(prefix="atk-control-dialogs-")
os.environ["XDG_CONFIG_HOME"] = _dialog_config
atexit.register(shutil.rmtree, _dialog_config, ignore_errors=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")

from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

from atk_control import session_recovery  # noqa: E402
from atk_control.game_detection import (  # noqa: E402
    TITLE_WATCHING,
    TitleDetectionView,
    TitleMatch,
)
from atk_control.game_profiles import (  # noqa: E402
    GameCandidate,
    GameProfileService,
    GameProfileStore,
    effective_target_slot,
    profile_name,
)
from atk_control.game_session import AutoRule, GameSessionManager  # noqa: E402
from atk_control.ui import MainWindow  # noqa: E402
from atk_control.worker import DemoWorker  # noqa: E402


class _DemoDetection:
    def __init__(self, view: TitleDetectionView) -> None:
        self.view = view


def _capture(widget: Gtk.Widget, output: Path) -> None:
    width, height = widget.get_width(), widget.get_height()
    if width <= 1 or height <= 1:
        raise RuntimeError(f"{widget.get_title()!r} is not mapped ({width}x{height})")
    paintable = Gtk.WidgetPaintable.new(widget)
    snapshot = Gtk.Snapshot()
    paintable.snapshot(snapshot, width, height)
    node = snapshot.to_node()
    renderer = widget.get_native().get_renderer()
    texture = renderer.render_texture(node, Graphene.Rect().init(0, 0, width, height))
    texture.save_to_png(str(output))
    print(f"wrote {output} ({width}x{height})")


def _dialog(title: str) -> Gtk.Window | None:
    for window in Gtk.Window.list_toplevels():
        if (window.get_title() or "") == title:
            return window
    return None


def _seed(worker: DemoWorker, service: GameProfileService) -> None:
    service.observe(worker.state, worker.device_info, generation=worker.generation)
    assert service.active_id is not None
    assert service.save_names(("Competitive", "Everyday", "Adventure", "Creative"))
    assert service.merge_scan([
        GameCandidate(
            id="steam:demo:101", title="Amber Summit", source="Steam",
            provider="steam", provider_id="101", context="demo",
        ),
        GameCandidate(
            id="desktop:demo:blue", title="Deep Blue", source="Heroic", storefront="Epic Games Store",
            provider="desktop", provider_id="demo-blue", context="demo",
        ),
        GameCandidate(
            id="retroarch:demo:rally", title="Desert Rally", source="RetroArch",
            provider="retroarch", provider_id="demo-rally", context="demo",
        ),
        GameCandidate(
            id="libraries:demo:winds", title="Tidal Winds", source="Lutris", storefront="GOG",
            provider="desktop", provider_id="demo-winds", context="demo",
        ),
    ], scanned_at=time.time() - 300)
    manual = service.add_manual_game("Night Flight", context_path="/tmp/night-flight")
    assert manual
    assert service.set_target_slot(1)
    assert service.set_game_links(1, ["steam:demo:101", "desktop:demo:blue"])
    assert service.capture_snapshot(
        replace(worker.state, profile=1, dpi=800, dpi_y=800, polling_rate=4000),
        now=time.time() - 180,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs" / "screenshots",
        help="destination directory for the PNGs (default: docs/screenshots)",
    )
    args = parser.parse_args(argv)
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    GLib.set_prgname("atk-control-dialogs")
    GLib.set_application_name("ATK Control Dialog Screenshots")
    app = Adw.Application(application_id="io.github.atkcontrol.DialogScreenshots")
    app.connect("startup", lambda application: application.get_style_manager().set_color_scheme(Adw.ColorScheme.FORCE_DARK))
    holder: dict[str, object] = {}
    failures: list[BaseException] = []

    def fail(exc: BaseException) -> None:
        failures.append(exc)
        holder["failure"] = True
        GLib.idle_add(lambda: (app.quit(), False)[1])

    def step(function, delay: int = 300) -> None:
        def run() -> bool:
            try:
                function()
            except Exception as exc:  # pragma: no cover - developer tool
                import traceback

                traceback.print_exc()
                fail(exc)
            return False

        GLib.timeout_add(delay, run)

    def activate(application: Adw.Application) -> None:
        try:
            worker = holder["worker"] = DemoWorker(lambda *_: None, lambda *_: None)
            service = holder["service"] = GameProfileService(GameProfileStore.load())
            _seed(worker, service)
            window = holder["window"] = MainWindow(
                worker,
                initial_page="game_profiles",
                profile_service=service,
            )
            window.set_default_size(1080, 1120)
            window.set_size_request(1080, 1120)
            window.set_resizable(False)
            application.add_window(window)
            window.present()
            window.on_link(True, None)
            window.on_state(worker._demo_state(), set(), worker.capabilities)
            window.on_profiles_changed()

            def rule():
                if service.active_id is None:
                    return None
                current = window._state.profile if window._state is not None else worker.state.profile
                automation = service.store.automation(service.active_id)
                return AutoRule(
                    service.active_id,
                    bool(automation.get("enabled", False)),
                    effective_target_slot(automation.get("target"), current),
                    str(automation.get("source", "gamemode")),
                )

            manager = holder["manager"] = GameSessionManager(
                worker=worker,
                rule_provider=rule,
                on_change=window.on_game_session_changed,
                slot_label=lambda slot: profile_name(service.names, slot),
            )
            window.game_session = manager
            detection_view = TitleDetectionView(
                enabled=True,
                observing=True,
                state=TITLE_WATCHING,
                reason="",
                source="steam-log",
                running=frozenset(),
                match=TitleMatch((), frozenset()),
                link=True,
            )
            window.game_detection = _DemoDetection(detection_view)
            window.on_game_detection_changed(detection_view)
            manager.on_link(True)
            manager.on_state(worker._demo_state())
            manager.refresh_rule()
            window.on_game_session_changed(manager.view)
            step(open_library, 700)
        except Exception as exc:  # pragma: no cover - developer tool
            import traceback

            traceback.print_exc()
            fail(exc)

    def open_library() -> None:
        _capture(holder["window"], output / "game-library.png")
        window = holder["window"]
        page = window.game_profiles_page
        page.options.set_expanded(True)
        page.default_choice.set_selected(1)
        step(capture_default, 450)

    def capture_default() -> None:
        page = holder["window"].game_profiles_page
        dialog = page._default_dialog
        assert dialog is not None
        _capture(dialog.get_native(), output / "game-default.png")
        dialog.emit("response", "cancel")
        service = holder["service"]
        key = service.active_id
        assert key and service.set_game_default(key, 1, include_existing=True)
        assert service.assign_game("retroarch:demo:rally", 3, key)
        assert service.assign_game("libraries:demo:winds", 0, key)
        page.refresh()
        step(capture_options, 500)

    def capture_options() -> None:
        window = holder["window"]
        _capture(window, output / "game-options.png")
        page = window.game_profiles_page
        page.options.set_expanded(False)
        page.library.profile_filter.set_selected(1)
        step(capture_filter, 450)

    def capture_filter() -> None:
        window = holder["window"]
        _capture(window, output / "game-filter.png")
        window.game_profiles_page.library.profile_filter.set_selected(0)
        step(open_editor, 200)

    def open_editor() -> None:
        window = holder["window"]
        games = window.game_profiles_page.library
        games._open_editor(None)
        step(capture_editor, 400)

    def capture_editor() -> None:
        dialog = _dialog("Add game manually")
        if dialog is None:
            raise RuntimeError("Add-game dialog did not appear")
        holder["editor_window"] = dialog
        _capture(dialog, output / "game-add.png")
        step(close_editor, 200)

    def close_editor() -> None:
        window = holder["window"]
        editor = window.game_profiles_page.library._editor
        if editor is not None:
            editor.dialog.close()
        step(open_preview, 500)

    def open_preview() -> None:
        window = holder["window"]
        window.game_profiles_page._open_preview()
        step(capture_preview, 500)

    def capture_preview() -> None:
        dialog = _dialog("Competitive")
        if dialog is None:
            raise RuntimeError("Profile preview did not appear")
        holder["preview_window"] = dialog
        _capture(dialog, output / "game-preview.png")
        step(write_recovery, 200)

    def write_recovery() -> None:
        window = holder["window"]
        manager = holder["manager"]
        preview = window.game_profiles_page._preview_dialog
        if preview is not None:
            preview.dialog.close()
        service = holder["service"]
        assert service.active_id is not None
        assert session_recovery.write_record(
            session_id="screenshot-recovery",
            enrollment_id=service.active_id,
            source="gamemode",
            baseline=1,
            target=2,
            generation=holder["worker"].generation,
        )
        manager.refresh_recovery()
        window.on_game_session_changed(manager.view)
        step(capture_recovery_page, 500)

    def capture_recovery_page() -> None:
        window = holder["window"]
        _capture(window, output / "game-recovery.png")
        window.game_profiles_page._review_recovery()
        step(capture_recovery_dialog, 500)

    def capture_recovery_dialog() -> None:
        dialog = _dialog("Review previous session")
        if dialog is None:
            raise RuntimeError("Recovery dialog did not appear")
        holder["recovery_window"] = dialog
        _capture(dialog, output / "game-recovery-review.png")
        step(cleanup, 200)

    def cleanup() -> None:
        window = holder.get("window")
        manager = holder.get("manager")
        if manager is not None:
            manager.close()
        session_recovery.clear_record()
        if window is not None:
            window.destroy()
        app.quit()

    app.connect("activate", activate)
    app.run([])
    if failures:
        raise failures[0]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
