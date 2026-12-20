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

from atk_control import capabilities, devices  # noqa: E402
from atk_control.state import MouseState  # noqa: E402
from atk_control.ui import MainWindow  # noqa: E402
from atk_control.worker import DemoWorker  # noqa: E402

STATES = ("verified", "experimental", "readonly", "unknown", "telemetry", "no-mouse")


def preview_state(name: str, base: MouseState) -> MouseState | None:
    if name == "no-mouse":
        return None
    if name in ("unknown", "telemetry"):
        state = MouseState(
            protocol="v2" if name == "telemetry" else "v1",
            vendor_id=base.vendor_id, model_name="Unknown ATK/VXE mouse",
            battery=base.battery, via_receiver=True,
        )
        model = None
    else:
        identity = {"verified": (2, 54), "experimental": (2, 49), "readonly": (2, 72)}[name]
        model = devices.MODEL_BY_CIDMID[identity]
        state = replace(
            base, cid=model.cid, mid=model.mid, brand=model.brand, model_name=model.name,
            sensor=model.sensor, polling_rate=min(base.polling_rate, model.max_polling),
        )
    capabilities.identify(state, model)
    capabilities.resolve(state, model, devices.receiver_for(state.receiver_pid or 0))
    return state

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
