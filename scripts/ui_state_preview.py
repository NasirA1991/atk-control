#!/usr/bin/env python3
"""Open the real window with a synthetic support state for manual UI checks.

This is a developer helper. It uses the DemoWorker, never opens a device, and
does not write preferences unless you change a preference in the preview.
"""

from __future__ import annotations

import argparse
import atexit
import os
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import gi

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Keep preview preferences and autostart entries away from the real app.
_preview_config = tempfile.mkdtemp(prefix="atk-control-preview-")
os.environ["XDG_CONFIG_HOME"] = _preview_config
atexit.register(shutil.rmtree, _preview_config, ignore_errors=True)

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw  # noqa: E402

from atk_control.state import MouseState  # noqa: E402
from atk_control.ui import MainWindow  # noqa: E402
from atk_control.worker import DemoWorker  # noqa: E402

STATES = ("verified", "experimental", "readonly", "unknown", "telemetry", "no-mouse")


def preview_state(name: str, base: MouseState) -> MouseState | None:
    if name == "no-mouse":
        return None
    if name == "verified":
        return replace(base, support="verified", protocol="v2")
    if name == "experimental":
        return replace(base, support="experimental", protocol="v1")
    if name == "readonly":
        return replace(
            base,
            support="recognised",
            experimental=True,
            protocol="v1",
            read_only=True,
        )
    if name == "unknown":
        return replace(
            base,
            support="unknown",
            experimental=False,
            protocol="v1",
            read_only=True,
        )
    if name == "telemetry":
        return replace(
            base,
            support="experimental",
            protocol="v2",
            read_only=True,
            telemetry_only=True,
        )
    raise ValueError(name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", choices=STATES, default="experimental")
    parser.add_argument(
        "--page",
        choices=["overview", "buttons", "performance", "dpi", "lighting", "device", "preferences"],
        default="overview",
    )
    args = parser.parse_args()
    worker = DemoWorker(lambda *_: None, lambda *_: None)
    app = Adw.Application(application_id="io.github.atkcontrol.StatePreview")

    def activate(application: Adw.Application) -> None:
        window = MainWindow(worker, initial_page=args.page)
        state = preview_state(args.state, worker._demo_state())
        if state is None:
            window.on_link(False, "Preview: no mouse connected")
        else:
            window.on_link(True, None)
            window.on_state(state, set(), None)
        window.set_title(f"ATK Control preview — {args.state}")
        application.add_window(window)
        window.present()
        window.toast(f"Preview state: {args.state}")

    app.connect("activate", activate)
    return app.run([])


if __name__ == "__main__":
    sys.exit(main())
