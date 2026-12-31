"""Regression tests for performance and lightweight runtime optimizations."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from atk_control import capabilities, devices, protocol, ui, worker
from atk_control.game_files import GameObserver, running_files
from atk_control.game_profiles import GameProfileService, GameProfileStore
from atk_control.protocol import DeviceInfo
from atk_control.state import Button, MouseState


def _populated_state() -> MouseState:
    return MouseState(
        vendor_id=0x373B,
        product_id=0x11D9,
        usb_name="Compx ATK 8K DONGLE",
        cid=1,
        mid=3,
        model_name="ATK A9 Ultimate",
        brand="ATK",
        sensor="PAW3950Ultra",
        firmware="3.03",
        via_receiver=True,
        receiver_name="ATK 8K Dongle",
        receiver_pid=0x11D9,
        rf_id="AB CD 12",
        receiver_online=True,
        support="verified",
        protocol="v1",
        feature_access={"dpi": "writable", "profile": "writable"},
        feature_reasons={"angle": "unsupported"},
        vendor_flags={"XyDpi": True},
        advertised={"macro": False},
        battery=75,
        charging=False,
        dpi=1600,
        dpi_y=1600,
        stages=[(400, 400), (800, 800), (1600, 1600), (3200, 3200)],
        active_stage=2,
        stage_count=4,
        stage_colors=["#4cd7d0", "#8ee36b", "#ff8a4c", "#ffd166"],
        polling_rate=1000,
        polling_observed=True,
        stages_observed=True,
        lod_code=2,
        lod_mm=1.0,
        debounce_ms=4,
        motion_sync=True,
        sleep_seconds=60,
        ripple_control=False,
        straight_line=False,
        angle_enabled=False,
        angle_degrees=0,
        performance_mode=True,
        sensor_mode=1,
        led_mode=1,
        led_brightness=2,
        led_speed=1,
        profile=1,
        buttons=[
            Button("Left", "Left Click", "01010053", "left", True),
            Button("Right", "Right Click", "01020052", "right", True),
        ],
    )


def _reference_clamp_dpi(value: int, options: list[int]) -> int:
    if not options:
        return value
    return min(options, key=lambda item: abs(item - value))


def _reference_snap_dpi(
    value: int, previous: int | None, options: list[int], step: int
) -> int:
    if not options or value in options:
        return value
    if previous is not None and 0 < abs(value - previous) <= step:
        if value > previous:
            above = [item for item in options if item >= value]
            return above[0] if above else options[-1]
        below = [item for item in options if item <= value]
        return below[-1] if below else options[0]
    return _reference_clamp_dpi(value, options)


class TestFastSnapshotsAndDpiLookup(unittest.TestCase):
    def test_mouse_state_copy_and_deepcopy_isolate_mutables(self) -> None:
        original = _populated_state()
        for clone in (original.copy(), copy.deepcopy(original)):
            self.assertEqual(clone, original)
            self.assertIsNot(clone, original)
            clone.feature_access["dpi"] = "read-only"
            clone.feature_reasons["dpi"] = "locked"
            clone.vendor_flags["XyDpi"] = False
            clone.advertised["macro"] = True
            clone.stages.append((6400, 6400))
            clone.stage_colors[0] = "#000000"
            clone.buttons.append(Button("Middle", "Middle Click", "01040050", "middle", True))
            self.assertEqual(original.feature_access["dpi"], "writable")
            self.assertNotIn("dpi", original.feature_reasons)
            self.assertTrue(original.vendor_flags["XyDpi"])
            self.assertFalse(original.advertised["macro"])
            self.assertEqual(len(original.stages), 4)
            self.assertEqual(original.stage_colors[0], "#4cd7d0")
            self.assertEqual(len(original.buttons), 2)

    def test_capabilities_copy_and_deepcopy_isolate_mutables(self) -> None:
        state = _populated_state()
        caps = capabilities.resolve(
            state,
            devices.MODEL_BY_CIDMID[(1, 3)],
            devices.receiver_for(0x11D9, "Compx ATK 8K DONGLE"),
        )
        for clone in (caps.copy(), copy.deepcopy(caps)):
            self.assertEqual(clone, caps)
            self.assertIsNot(clone, caps)
            clone.polling_rates.append(16000)
            clone.lift_off_choices.append((9, 9.0))
            clone.debounce_options.append(99)
            clone.sleep_options.append(999)
            clone.dpi_options.append(99999)
            self.assertNotIn(16000, caps.polling_rates)
            self.assertNotIn((9, 9.0), caps.lift_off_choices)
            self.assertNotIn(99, caps.debounce_options)
            self.assertNotIn(999, caps.sleep_options)
            self.assertNotIn(99999, caps.dpi_options)

    def test_dpi_values_cache_returns_fresh_lists(self) -> None:
        first = protocol.dpi_values(10, 42000, "ultra")
        sentinel = list(first)
        first.append(99999)
        first[0] = -1
        second = protocol.dpi_values(10, 42000, "ultra")
        self.assertEqual(second, sentinel)
        self.assertIsNot(first, second)

    def test_clamp_and_snap_dpi_match_reference(self) -> None:
        self.assertEqual(protocol.clamp_dpi(800, []), 800)
        self.assertEqual(protocol.snap_dpi(800, 750, [], 50), 800)
        for sensor_name in ("PAW3950Ultra", "PAW3395"):
            options = devices.SENSORS[sensor_name].options()
            probes = (
                -100, 0, options[0] - 1, options[0], options[0] + 5,
                800, 805, 825, 1600, 1625, 10000, 10025, 10040, 10050,
                30000, 30050, 30075, 30100, options[-1] - 1, options[-1],
                options[-1] + 500,
            )
            for value in probes:
                self.assertEqual(
                    protocol.clamp_dpi(value, options),
                    _reference_clamp_dpi(value, options),
                    msg=f"clamp mismatch for {sensor_name} value={value}",
                )
            for previous in (None, options[0], 800, 10000, 10050, 30000, 30100, options[-1]):
                for delta in (-60, -50, -10, -1, 0, 1, 10, 50, 60):
                    value = (previous or 800) + delta
                    for step in (10, 50):
                        self.assertEqual(
                            protocol.snap_dpi(value, previous, options, step),
                            _reference_snap_dpi(value, previous, options, step),
                            msg=f"snap mismatch {sensor_name} v={value} p={previous} s={step}",
                        )


class TestLazyImports(unittest.TestCase):
    def test_modules_do_not_eagerly_import_optional_dependencies(self) -> None:
        root = str(Path(__file__).resolve().parents[1])
        env = {**os.environ, "PYTHONPATH": root}
        checks = (
            ("atk_control.cli", ("atk_control.diagnostics", "platform")),
            ("atk_control.worker", ("atk_control.diagnostics",)),
            ("atk_control.ui", ("shlex", "atk_control.diagnostics", "atk_control.privileges")),
        )
        for module, forbidden in checks:
            code = (
                f"import importlib, json, sys; importlib.import_module({module!r}); "
                f"print(json.dumps([m for m in {list(forbidden)!r} if m in sys.modules]))"
            )
            out = subprocess.check_output(
                [sys.executable, "-c", code], env=env, text=True
            ).strip()
            self.assertEqual(json.loads(out), [], msg=f"{module} eagerly imported {out}")

    def test_lazy_attribute_patching_still_works(self) -> None:
        with patch("atk_control.worker.diagnostics.write_discovery_report") as writer:
            self.assertIs(worker._diagnostics().write_discovery_report, writer)
        with patch("atk_control.ui.diagnostics.default_filename", return_value="report.md"):
            self.assertEqual(ui._lazy_module("diagnostics").default_filename(), "report.md")
        with patch("atk_control.ui.shlex.quote", return_value="'quoted'"):
            self.assertEqual(ui._lazy_module("shlex").quote("x"), "'quoted'")


class TestDeferredGameDetection(unittest.TestCase):
    def _app_stub(self, store: GameProfileStore, *, demo: bool = False):
        from atk_control.app import AtkApplication

        app = AtkApplication.__new__(AtkApplication)
        app.demo = demo
        app.use_tray = False
        app.profile_store = store
        app.profile_service = GameProfileService(store)
        app.game_detection = None
        app.window = None
        app._latest_link = (True, None)
        app._preferences_cache = None
        app._game_detection_rule = Mock()
        app._game_detection_changed = Mock()
        return app

    def test_has_detection_enabled_reflects_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = GameProfileStore.load(Path(tmp) / "profiles.json")
            self.assertFalse(store.has_detection_enabled())
            service = GameProfileService(store)
            state = _populated_state()
            info = DeviceInfo("/dev/hidraw99", 0x373B, 0x11D9, "Compx ATK 8K DONGLE")
            service.observe(state, info, generation=1)
            self.assertFalse(store.has_detection_enabled())
            self.assertTrue(service.set_launch_mode(1, consent=True))
            self.assertTrue(store.has_detection_enabled())

    def test_ensure_game_detection_creates_links_and_attaches_controller(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = GameProfileStore.load(Path(tmp) / "profiles.json")
            app = self._app_stub(store)
            app.window = SimpleNamespace(game_detection=None)
            fake_controller = Mock()
            with patch("atk_control.app.config.in_flatpak", return_value=False), patch(
                "atk_control.game_detection.TitleDetectionController",
                return_value=fake_controller,
            ) as factory:
                created = app.ensure_game_detection()
                self.assertIs(created, fake_controller)
                self.assertIs(app.game_detection, fake_controller)
                self.assertIs(app.window.game_detection, fake_controller)
                fake_controller.set_link.assert_called_once_with(True)
                fake_controller.refresh_rule.assert_called_once_with()
                # Subsequent call reuses existing instance.
                self.assertIs(app.ensure_game_detection(), fake_controller)
                factory.assert_called_once()


class TestProfileServicePollCache(unittest.TestCase):
    def test_observe_and_snapshot_cache_hits_and_invalidations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = GameProfileStore.load(Path(tmp) / "profiles.json")
            service = GameProfileService(store)
            state = _populated_state()
            info = DeviceInfo(
                "/dev/hidraw99", 0x373B, 0x11D9, "Compx ATK 8K DONGLE", unique_id="u1"
            )
            capabilities.resolve(
                state,
                devices.MODEL_BY_CIDMID[(1, 3)],
                devices.receiver_for(0x11D9, info.product_name),
            )
            service.observe(state, info, generation=1)
            self.assertTrue(service.capture_snapshot(state, now=100.0))
            # capture_snapshot committed a new store revision, so refresh once.
            self.assertFalse(service.observe(state, info, generation=1))

            with patch(
                "atk_control.game_profiles.identity_from_device",
                side_effect=AssertionError("observe cache missed"),
            ), patch.object(
                store,
                "capture_snapshot",
                side_effect=AssertionError("snapshot cache missed"),
            ):
                self.assertFalse(service.observe(state, info, generation=1))
                self.assertTrue(service.capture_snapshot(state, now=103.0))

            # rf_id change invalidates observe cache.
            changed_rf = state.copy()
            changed_rf.rf_id = "DE AD BE"
            with patch(
                "atk_control.game_profiles.identity_from_device",
                wraps=__import__(
                    "atk_control.game_profiles", fromlist=["identity_from_device"]
                ).identity_from_device,
            ) as spy:
                service.observe(changed_rf, info, generation=1)
                spy.assert_called_once()

            # Preview-relevant state change invalidates snapshot cache.
            service.observe(state, info, generation=1)
            changed_dpi = state.copy()
            changed_dpi.dpi = 3200
            with patch.object(
                store, "capture_snapshot", wraps=store.capture_snapshot
            ) as snap_spy:
                self.assertTrue(service.capture_snapshot(changed_dpi, now=106.0))
                snap_spy.assert_called_once()

            # Store revision bump invalidates observe cache.
            self.assertTrue(service.save_names(["Default", "Game", "Work", "Alt"]))
            with patch(
                "atk_control.game_profiles.identity_from_device",
                wraps=__import__(
                    "atk_control.game_profiles", fromlist=["identity_from_device"]
                ).identity_from_device,
            ) as spy:
                service.observe(state, info, generation=1)
                spy.assert_called_once()


class TestGameObserverAndRunningFiles(unittest.TestCase):
    def test_running_files_empty_wanted_skips_proc_scan(self) -> None:
        tracked = {"1234"}
        with patch("atk_control.game_files.os.scandir") as scandir:
            found, native = running_files(frozenset(), proc=Path("/proc"), tracked=tracked)
        self.assertEqual((found, native), (frozenset(), frozenset()))
        self.assertEqual(tracked, set())
        scandir.assert_not_called()

    def test_game_observer_reuses_single_thread_and_stops_cleanly(self) -> None:
        seen_threads: list[int] = []
        done = threading.Event()

        def fake_running(_files, *, tracked=None):
            seen_threads.append(threading.get_ident())
            return frozenset(), frozenset()

        def fake_idle(fn, *args):
            result = fn(*args)
            done.set()
            return result

        observer = GameObserver(lambda _obs: None, lambda: frozenset({"file:/game.elf"}))
        with patch("atk_control.game_files.running_files", side_effect=fake_running), patch(
            "atk_control.game_files.GLib.idle_add",
            side_effect=fake_idle,
        ):
            self.assertTrue(observer._sample())
            self.assertTrue(done.wait(timeout=2.0))
            thread = observer._thread
            self.assertIsNotNone(thread)
            done.clear()
            self.assertTrue(observer._sample())
            self.assertTrue(done.wait(timeout=2.0))
            self.assertEqual(len(seen_threads), 2)
            self.assertEqual(seen_threads[0], seen_threads[1])
            observer.stop()
            assert thread is not None
            thread.join(timeout=2.0)
            self.assertFalse(thread.is_alive())
