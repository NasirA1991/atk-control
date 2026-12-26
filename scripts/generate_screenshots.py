#!/usr/bin/env python3
"""Regenerate the documentation screenshots from the real GTK client.

Run from the repository root with an X11 or Wayland display available:

    GDK_BACKEND=x11 python3 scripts/generate_screenshots.py

The client is driven with DemoWorker and documented synthetic states only.  It
uses an isolated XDG_CONFIG_HOME and never opens a HID device.  Pillow is
required for the tray-style gallery; the window captures themselves use GTK's
GSK snapshot API.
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

# Keep the offscreen renderer deterministic and independent of the desktop's
# live settings.  These are set before GTK is initialised.
os.environ.setdefault("GSK_RENDERER", "cairo")
os.environ.setdefault("GTK_A11Y", "none")
_shot_config = tempfile.mkdtemp(prefix="atk-control-screenshots-")
os.environ["XDG_CONFIG_HOME"] = _shot_config
atexit.register(shutil.rmtree, _shot_config, ignore_errors=True)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")

from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

from atk_control import capabilities, config, devices  # noqa: E402
from atk_control.game_detection import (  # noqa: E402
    TITLE_WATCHING,
    TitleDetectionView,
    TitleLink,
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
from atk_control.state import MouseState  # noqa: E402
from atk_control.tray_icons import render_tray_icon  # noqa: E402
from atk_control.ui import MainWindow  # noqa: E402
from atk_control.worker import DemoWorker  # noqa: E402

SHOTS = (
    ("overview.png", "overview", 1080, 880, "demo"),
    ("buttons.png", "buttons", 1080, 880, "demo"),
    ("performance.png", "performance", 1080, 880, "demo"),
    ("ultra-long-range.png", "performance", 1080, 880, "range"),
    ("dpi.png", "dpi", 1080, 880, "demo"),
    ("lighting.png", "lighting", 1080, 880, "demo"),
    ("device.png", "device", 1080, 1120, "demo"),
    ("settings-comparison.png", "device", 1080, 880, "snapshot"),
    ("mouse-check.png", "device", 1080, 880, "verify"),
    ("diagnostics.png", "device", 1080, 880, "diagnostics"),
    ("game-profiles.png", "game_profiles", 1080, 880, "game-profiles"),
    ("game-hint.png", "game_profiles", 1080, 880, "game-hint"),
    ("game-temporary.png", "game_profiles", 1080, 880, "game-temporary"),
    ("game-active.png", "game_profiles", 1080, 880, "game-active"),
    ("preferences.png", "preferences", 1080, 1120, "demo"),
    ("no-mouse.png", "overview", 1080, 880, "no-mouse"),
    ("feature-readback.png", "device", 1080, 880, "feature-readback"),
    ("tray-chooser.png", "preferences", 1080, 1120, "tray-chooser"),
)

_profile_data_ready = False


class _DemoDetection:
    """A synthetic observation view for the documented Game Profiles demo."""

    def __init__(self, view: TitleDetectionView) -> None:
        self.view = view


def _feature_state():
    """The documented synthetic F1 V3 Ultimate+ readback example."""
    base = DemoWorker(lambda *_: None, lambda *_: None)._demo_state()
    state = replace(
        base,
        cid=1,
        mid=62,
        model_name="ATK F1 V3 Ultimate+",
        brand="ATK",
        sensor="PAW3955",
        firmware="1.00",
        support="experimental",
        experimental=False,
        read_only=False,
        telemetry_only=False,
        wheel_guard_ms=30,
        dpi_toggle_enabled=True,
        fast_trigger=None,
    )
    model = devices.MODEL_BY_CIDMID[(1, 62)]
    receiver = devices.receiver_for(0x1040)
    capabilities.identify(state, model)
    caps = capabilities.resolve(state, model, receiver)
    return state, caps


def _profile_service(worker: DemoWorker):
    """Seed the screenshot profile store once with local names and games."""
    global _profile_data_ready
    service = GameProfileService(GameProfileStore.load())
    service.observe(
        worker.state, worker.device_info, generation=worker.generation
    )
    if service.active_id is not None and not _profile_data_ready:
        service.save_names(("Competitive", "Everyday", "Adventure", "Creative"))
        service.merge_scan(
            [
                GameCandidate(
                    id="steam:demo:101",
                    title="Amber Summit",
                    source="Steam",
                    provider="steam",
                    provider_id="101",
                    context="demo",
                ),
                GameCandidate(
                    id="desktop:demo:blue",
                    title="Deep Blue",
                    source="Heroic", storefront="Epic Games Store",
                    provider="desktop",
                    provider_id="demo-blue",
                    context="demo",
                ),
                GameCandidate(
                    id="retroarch:demo:rally",
                    title="Desert Rally",
                    source="RetroArch",
                    provider="retroarch",
                    provider_id="demo-rally",
                    context="demo",
                ),
                GameCandidate(
                    id="libraries:demo:winds",
                    title="Tidal Winds",
                    source="Lutris", storefront="GOG",
                    provider="desktop",
                    provider_id="demo-winds",
                    context="demo",
                ),
            ],
            scanned_at=time.time() - 300,
        )
        service.add_manual_game("Night Flight", context_path="/tmp/night-flight")
        service.set_target_slot(1)
        service.set_game_links(1, ["steam:demo:101", "desktop:demo:blue"])
        service.set_launch_mode(1, consent=True)
        service.capture_snapshot(
            replace(worker.state, profile=1, dpi=800, dpi_y=800, polling_rate=4000),
            now=time.time() - 180,
        )
        _profile_data_ready = True
    return service


def _game_manager(service, worker: DemoWorker, window: MainWindow):
    def rule():
        if service.active_id is None:
            return None
        current = window._state.profile if window._state is not None else worker.state.profile
        automation = service.store.automation(service.active_id)
        return AutoRule(
            enrollment_id=service.active_id,
            enabled=bool(automation.get("enabled", False)),
            target=effective_target_slot(automation.get("target"), current),
            source=str(automation.get("source", "gamemode")),
        )

    return GameSessionManager(
        worker=worker,
        rule_provider=rule,
        on_change=window.on_game_session_changed,
        slot_label=lambda slot: profile_name(service.names, slot),
    )


def _capture_window(window: Gtk.Window, output: Path, expected: tuple[int, int]) -> None:
    width, height = window.get_width(), window.get_height()
    if (width, height) != expected:
        raise RuntimeError(
            f"{window.get_title()!r} was {width}x{height}, expected "
            f"{expected[0]}x{expected[1]}"
        )
    paintable = Gtk.WidgetPaintable.new(window)
    snapshot = Gtk.Snapshot()
    paintable.snapshot(snapshot, width, height)
    node = snapshot.to_node()
    native = window.get_native()
    renderer = native.get_renderer() if native is not None else None
    if renderer is None:
        raise RuntimeError("GTK did not expose a renderer for the screenshot")
    texture = renderer.render_texture(node, Graphene.Rect().init(0, 0, width, height))
    texture.save_to_png(str(output))


def _render_tray_gallery(output: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    background = (22, 24, 30)
    width, height = 1080, 360
    image = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("/usr/share/fonts/TTF/DejaVuSans.ttf", 15)
    for index, (style, label) in enumerate(config.TRAY_STYLES):
        column, row = index % 5, index // 5
        centre = 108 + column * 216
        icon = render_tray_icon(
            MouseState(battery=76),
            True,
            style,
            size=64,
            color_mode="color",
            status_colors=True,
        )[0][2]
        rendered = Image.frombuffer("RGBA", (64, 64), icon, "raw", "ARGB", 0, 1)
        image.paste(rendered, (centre - 32, row * 120 + 8), rendered)
        box = draw.textbbox((0, 0), label, font=font)
        draw.text(
            (centre - (box[2] - box[0]) / 2, row * 120 + 80),
            label,
            font=font,
            fill=(210, 211, 219),
        )
    image.save(output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "docs" / "screenshots",
        help="destination directory for the PNG gallery (default: docs/screenshots)",
    )
    args = parser.parse_args(argv)
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    pending = list(SHOTS)
    failure: list[str] = []
    # Give this developer tool its own WM class and avoid window-manager size
    # restoration changing the requested capture geometry between runs.
    GLib.set_prgname("atk-control-screenshots")
    GLib.set_application_name("ATK Control Screenshots")
    app = Adw.Application(application_id="io.github.atkcontrol.ScreenshotGenerator")

    def next_shot(_application) -> None:
        if not pending:
            try:
                _render_tray_gallery(output / "tray-styles.png")
            except Exception as exc:  # pragma: no cover - developer tool
                failure.append(f"tray-styles.png: {exc}")
                print(f"error: {failure[-1]}", file=sys.stderr)
            app.release()
            app.quit()
            return
        name, page, width, height, mode = pending.pop(0)
        worker = DemoWorker(lambda *_: None, lambda *_: None)
        service = (
            _profile_service(worker)
            if mode in ("demo", "tray-chooser", "snapshot", "game-profiles", "game-hint", "game-temporary", "game-active", "range")
            else None
        )
        window = MainWindow(worker, initial_page=page, profile_service=service)
        window.set_default_size(width, height)
        window.set_size_request(width, height)
        window.set_resizable(False)
        app.add_window(window)
        window.present()
        manager = None
        if mode in ("game-profiles", "game-hint", "game-temporary", "game-active"):
            worker._state.polling_rate = 1000
            service.capture_snapshot(worker.state)
        if mode in ("demo", "tray-chooser", "snapshot", "verify", "diagnostics"):
            window.on_link(True, None)
            window.on_state(worker.state, set(), worker.capabilities)
            if service is not None:
                window.on_profiles_changed()
        elif mode in ("game-profiles", "game-hint", "game-temporary", "game-active"):
            window.on_link(True, None)
            window.on_state(worker.state, set(), worker.capabilities)
            window.on_profiles_changed()
            manager = _game_manager(service, worker, window)
            window.game_session = manager
            manager.on_link(True)
            manager.on_state(worker._demo_state())
            manager.refresh_rule()
            window.on_game_session_changed(manager.view)
            running = frozenset({"101"}) if mode == "game-profiles" else frozenset()
            link = TitleLink("steam", "101", "Amber Summit", 1)
            detection_view = TitleDetectionView(
                enabled=True,
                observing=True,
                state=TITLE_WATCHING,
                reason="",
                source="steam-log",
                running=running,
                match=TitleMatch((link,) if running else (), frozenset({1})),
                link=True,
            )
            window.game_detection = _DemoDetection(detection_view)
            if mode == "game-hint":
                # Isolate the page from all real system activity.
                class DemoHints:
                    sources = {"game-performance"}

                    def stop(self):
                        pass

                window.game_profiles_page._hints = DemoHints()
            window.on_game_detection_changed(detection_view)
            if mode == "game-temporary":
                window.game_profiles_page.manual.set_expanded(True)
            if mode == "game-active":
                def start_session() -> bool:
                    if not manager.manual_start():
                        print(
                            f"error: could not start screenshot session: {manager.view.message}",
                            file=sys.stderr,
                        )
                    return False

                def update_session_state() -> bool:
                    state = replace(worker.state, dpi=800, dpi_y=800, polling_rate=4000)
                    window.on_state(state, set(), worker.capabilities)
                    return False

                GLib.timeout_add(250, start_session)
                GLib.timeout_add(550, update_session_state)
        elif mode == "range":
            state = replace(
                worker._demo_state(),
                ultra_long_range=True,
                ultra_long_range_checked=True,
                ultra_long_range_reply_length=10,
            )
            window.on_link(True, None)
            window.on_state(state, set(), worker.capabilities)
        elif mode == "no-mouse":
            window.on_link(False, "Waiting for an ATK/VXE mouse…")
        elif mode == "feature-readback":
            state, caps = _feature_state()
            window.on_link(True, None)
            window.on_state(state, set(), caps)
        if mode == "tray-chooser":
            def open_chooser() -> bool:
                # libadwaita embeds the dialog in the parent window only while
                # the parent is resizable.  The window has already been sized.
                window.set_resizable(True)
                window.open_tray_chooser()
                return False

            GLib.timeout_add(700, open_chooser)
        if mode in ("snapshot", "verify", "diagnostics"):
            from atk_control.mouse_tools import save_snapshot, snapshot_path

            if mode == "snapshot":
                saved = replace(worker.state, dpi=800, dpi_y=800, active_stage=1,
                                polling_rate=1000, motion_sync=False)
                save_snapshot(snapshot_path(saved, service.active_id), saved)

            def open_tool() -> bool:
                window.set_resizable(True)
                window._open_mouse_tool(mode)
                return False

            GLib.timeout_add(400, open_tool)
            delay = 1250
        elif mode == "tray-chooser":
            delay = 1600
        elif mode == "game-active":
            delay = 1150
        elif mode == "game-profiles":
            delay = 750
        else:
            delay = 650

        def capture() -> bool:
            try:
                _capture_window(window, output / name, (width, height))
                print(f"wrote {output / name}")
            except Exception as exc:  # pragma: no cover - developer tool
                failure.append(f"{name}: {exc}")
                print(f"error: {failure[-1]}", file=sys.stderr)
            finally:
                if manager is not None:
                    manager.close()
                window.destroy()
            GLib.idle_add(next_shot, app)
            return False

        GLib.timeout_add(delay, capture)

    app.connect("activate", next_shot)
    app.hold()
    app.run([])
    if failure:
        for message in failure:
            print(f"failed: {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
