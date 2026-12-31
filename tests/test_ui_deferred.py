"""Deferred GTK edits must stay bound to their original target."""

from __future__ import annotations

import types
import unittest
from unittest.mock import Mock, patch

try:
    from atk_control.ui import MainWindow
except (ImportError, ValueError):  # GTK/Adwaita not installed
    MainWindow = None

from atk_control.state import MouseState
from atk_control.worker import RequestGuard


class _FakeClock:
    def __init__(self) -> None:
        self.next_id = 1
        self.callbacks: dict[int, tuple] = {}
        self.removed: list[int] = []

    def timeout_add(self, _interval, callback, *args):
        source = self.next_id
        self.next_id += 1
        self.callbacks[source] = (callback, args)
        return source

    def source_remove(self, source):
        self.removed.append(source)
        self.callbacks.pop(source, None)

    def advance(self) -> None:
        callbacks = list(self.callbacks.values())
        self.callbacks.clear()
        for callback, args in callbacks:
            callback(*args)


class _Harness:
    def __init__(self) -> None:
        self._loading = False
        self.worker = Mock()
        self.worker.generation = 1
        self.toast = Mock()
        self._angle_timer = 0
        self._angle_pending = None
        self._dpi_timers = {}
        self._dpi_pending = {}
        self._dpi_guards = {}
        self._color_timers = {}
        self._color_guards = {}
        self._state = MouseState(
            profile=1, stage_count=1, cid=2, mid=54,
            vendor_id=0x373B, product_id=0x1040,
        )
        self._state_generation = 1
        self._request_guard = lambda: MainWindow._request_guard(self)
        self._submit_edit = lambda *args, **kwargs: MainWindow._submit_edit(self, *args, **kwargs)
        self.angle_scale = types.SimpleNamespace(value=5.0, get_value=lambda: self.angle_scale.value)
        self.angle_switch = types.SimpleNamespace(active=True, get_active=lambda: self.angle_switch.active)
        self.angle_value = types.SimpleNamespace(text="", set_text=lambda value: setattr(self.angle_value, "text", value))
        self._send_angle = lambda: MainWindow._send_angle(self)
        self._send_dpi = lambda index: MainWindow._send_dpi(self, index)


@unittest.skipIf(MainWindow is None, "GTK/Adwaita unavailable")
class DeferredEditTests(unittest.TestCase):
    def _clock(self):
        clock = _FakeClock()
        patcher = patch.multiple(
            "atk_control.ui.GLib",
            timeout_add=clock.timeout_add,
            source_remove=clock.source_remove,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return clock

    def test_no_displayed_target_rejects_edit(self):
        harness = _Harness()
        harness._state = None
        MainWindow._set_polling(harness, 500)
        harness.worker.submit.assert_not_called()

    def test_immediate_polling_uses_displayed_generation(self):
        harness = _Harness()
        harness.worker.generation = 2
        MainWindow._set_polling(harness, 500)
        harness.worker.submit.assert_called_once_with(
            "polling", 500, guard=RequestGuard(1, 1, 1)
        )

    def test_left_click_dialog_keeps_original_profile(self):
        harness = _Harness()
        harness._left_click_removal_done = lambda *args: MainWindow._left_click_removal_done(
            harness, *args
        )
        with patch("atk_control.ui.Adw.AlertDialog") as dialog:
            MainWindow._confirm_left_click_removal(harness, 0, "right")
            harness._state.profile = 2
            dialog.return_value.choose_finish.return_value = "apply"
            callback = dialog.return_value.choose.call_args.args[-1]
            callback(dialog.return_value, None)
        harness.worker.submit.assert_called_once_with(
            "button", 0, "right", True, key="button:0", guard=RequestGuard(1, 1, 1)
        )

    def test_rf_id_change_cancels_deferred_edits(self):
        harness = _Harness()
        previous = MouseState(rf_id="AA BB CC")
        self.assertFalse(MainWindow._target_changed(harness, previous, MouseState(), 1))
        self.assertTrue(MainWindow._target_changed(
            harness, previous, MouseState(rf_id="DD EE FF"), 1
        ))

    def test_reset_dialog_keeps_original_profile(self):
        harness = _Harness()
        harness._button_reset_done = lambda *args: MainWindow._button_reset_done(harness, *args)
        with patch("atk_control.ui.Adw.AlertDialog") as dialog:
            MainWindow._confirm_button_reset(harness)
            harness._state.profile = 2
            dialog.return_value.choose_finish.return_value = "reset"
            callback = dialog.return_value.choose.call_args.args[-1]
            callback(dialog.return_value, None)
        harness.worker.submit.assert_called_once_with(
            "buttons_reset", key="buttons_reset", guard=RequestGuard(1, 1, 1)
        )

    def test_angle_timer_captures_values_and_guard(self) -> None:
        clock = self._clock()
        harness = _Harness()
        MainWindow._angle_changed(harness)
        self.assertEqual(harness._angle_pending, (5, True, RequestGuard(1, 1, 1)))
        harness.angle_scale.value = 20.0
        harness.angle_switch.active = False
        clock.advance()
        harness.worker.submit.assert_called_once_with(
            "angle", 5, True, key="angle", guard=RequestGuard(1, 1, 1)
        )
        self.assertEqual(harness.angle_value.text, "5°")

    def test_cancellation_drops_timers_and_shows_feedback(self) -> None:
        clock = self._clock()
        harness = _Harness()
        MainWindow._angle_changed(harness)
        harness._color_timers[0] = clock.timeout_add(250, lambda: False)
        self.assertTrue(clock.callbacks)
        dropped = MainWindow._cancel_deferred_edits(harness)
        self.assertGreaterEqual(dropped, 2)
        self.assertEqual(clock.callbacks, {})
        self.assertIsNone(harness._angle_pending)
        self.assertEqual(harness._color_guards, {})
        harness.toast.assert_called_once()
        clock.advance()
        harness.worker.submit.assert_not_called()

    def test_dpi_send_uses_debounced_values_and_guard(self) -> None:
        harness = _Harness()
        guard = RequestGuard(1, 1, 1)
        harness._dpi_pending = {0: (1200, 1300)}
        harness._dpi_guards = {0: guard}
        MainWindow._send_dpi(harness, 0)
        harness.worker.submit.assert_called_once_with(
            "stage_dpi", 0, 1200, 1300, key="stage:0", guard=guard
        )

    def test_color_timer_captures_color_and_guard(self) -> None:
        clock = self._clock()
        harness = _Harness()
        rgba = types.SimpleNamespace(red=0.2, green=0.4, blue=0.6)
        button = types.SimpleNamespace(get_rgba=lambda: rgba)
        MainWindow._color_changed(harness, 0, button)
        rgba.red = 1.0
        rgba.green = 1.0
        rgba.blue = 1.0
        clock.advance()
        harness.worker.submit.assert_called_once_with(
            "stage_color", 0, "#336699", key="color:0", guard=RequestGuard(1, 1, 1)
        )

    def test_target_changes_are_detected(self) -> None:
        harness = _Harness()
        previous = harness._state
        self.assertFalse(
            MainWindow._target_changed(harness, previous, previous, 1)
        )
        self.assertTrue(
            MainWindow._target_changed(
                harness, previous, MouseState(profile=2, stage_count=1,
                                              cid=2, mid=54,
                                              vendor_id=0x373B,
                                              product_id=0x1040),
                1,
            )
        )
        self.assertTrue(
            MainWindow._target_changed(
                harness, previous, MouseState(profile=1, stage_count=2,
                                              cid=2, mid=54,
                                              vendor_id=0x373B,
                                              product_id=0x1040),
                1,
            )
        )
        self.assertTrue(MainWindow._target_changed(harness, previous, previous, 2))


@unittest.skipIf(MainWindow is None, "GTK/Adwaita unavailable")
class RangeProbeRequestTests(unittest.TestCase):
    @staticmethod
    def _harness(state, generation=1):
        harness = types.SimpleNamespace(
            _state=state,
            _connected=True,
            _loading=False,
            _range_probe_key=None,
            stack=types.SimpleNamespace(get_visible_child_name=lambda: "performance"),
            worker=types.SimpleNamespace(submit=Mock(), generation=generation),
        )
        harness._worker_generation = lambda: MainWindow._worker_generation(harness)
        return harness

    @staticmethod
    def _candidate():
        return MouseState(
            cid=2,
            mid=54,
            profile=1,
            feature_access={"ultra_long_range": "unavailable"},
            feature_reasons={"ultra_long_range": "not probed yet"},
        )

    def test_probe_runs_only_for_eligible_unprobed_state_once(self) -> None:
        harness = self._harness(self._candidate())
        MainWindow._request_range_probe(harness)
        harness.worker.submit.assert_called_once_with(
            "probe_ultra_long_range", key="ultra_long_range_probe"
        )
        MainWindow._request_range_probe(harness)
        harness.worker.submit.assert_called_once()
        MainWindow._request_range_probe(harness, force=True)
        self.assertEqual(harness.worker.submit.call_count, 2)

    def test_probe_skips_excluded_and_read_only_devices(self) -> None:
        excluded = MouseState(
            cid=2,
            mid=67,
            profile=1,
            feature_access={"ultra_long_range": "unavailable"},
            feature_reasons={"ultra_long_range": "HUB excludes this feature for this model"},
        )
        harness = self._harness(excluded)
        MainWindow._request_range_probe(harness)
        harness.worker.submit.assert_not_called()

        read_only = self._candidate()
        read_only.read_only = True
        harness = self._harness(read_only)
        MainWindow._request_range_probe(harness)
        harness.worker.submit.assert_not_called()


class _FakeSpin:
    def __init__(self, value: float, lower: float = 10.0) -> None:
        self.value = value
        self.lower = lower

    def get_value(self) -> float:
        return self.value

    def set_value(self, value: float) -> None:
        self.value = max(self.lower, float(value))

    def get_adjustment(self):
        spin = self

        class _Adj:
            def set_lower(self, lower: float) -> None:
                spin.lower = float(lower)

        return _Adj()


@unittest.skipIf(MainWindow is None, "GTK/Adwaita unavailable")
class RefreshIntervalUiTests(unittest.TestCase):
    @staticmethod
    def _harness(live: float, full: float):
        harness = types.SimpleNamespace(
            _loading=False,
            live_refresh=_FakeSpin(live, lower=2.0),
            full_refresh=_FakeSpin(full, lower=max(10.0, live)),
            worker=types.SimpleNamespace(set_refresh_intervals=Mock()),
            toast=Mock(),
        )
        harness._sync_full_refresh_bounds = lambda value: MainWindow._sync_full_refresh_bounds(
            harness, value
        )
        return harness

    def test_refresh_intervals_updates_lower_bound_and_clamps_full(self) -> None:
        harness = self._harness(60.0, 30.0)
        stored = {"live_refresh_seconds": 3.0, "full_refresh_seconds": 30.0}
        with patch("atk_control.ui.config.load", side_effect=lambda: dict(stored)), patch(
            "atk_control.ui.config.save",
            side_effect=lambda data: stored.update({
                "live_refresh_seconds": float(data["live_refresh_seconds"]),
                "full_refresh_seconds": max(
                    float(data["full_refresh_seconds"]),
                    float(data["live_refresh_seconds"]),
                ),
            }) or True,
        ) as save:
            MainWindow._refresh_intervals_changed(harness, harness.live_refresh)
        save.assert_called_once()
        self.assertEqual(harness.full_refresh.lower, 60.0)
        self.assertEqual(harness.full_refresh.get_value(), 60.0)
        harness.worker.set_refresh_intervals.assert_called_once_with(60.0, 60.0)

    def test_refresh_intervals_skips_save_when_clamped_value_unchanged(self) -> None:
        harness = self._harness(60.0, 30.0)
        stored = {"live_refresh_seconds": 60.0, "full_refresh_seconds": 60.0}
        with patch("atk_control.ui.config.load", return_value=stored), patch(
            "atk_control.ui.config.save"
        ) as save:
            MainWindow._refresh_intervals_changed(harness, harness.full_refresh)
        save.assert_not_called()
        harness.worker.set_refresh_intervals.assert_not_called()
        self.assertEqual(harness.full_refresh.lower, 60.0)
        self.assertEqual(harness.full_refresh.get_value(), 60.0)

    def test_refresh_intervals_restores_bound_and_values_on_save_failure(self) -> None:
        harness = self._harness(60.0, 60.0)
        stored = {"live_refresh_seconds": 3.0, "full_refresh_seconds": 30.0}
        with patch("atk_control.ui.config.load", return_value=stored), patch(
            "atk_control.ui.config.save", return_value=False
        ):
            MainWindow._refresh_intervals_changed(harness, harness.live_refresh)
        self.assertEqual(harness.full_refresh.lower, 10.0)
        self.assertEqual(harness.live_refresh.get_value(), 3.0)
        self.assertEqual(harness.full_refresh.get_value(), 30.0)
        harness.toast.assert_called_once()
        harness.worker.set_refresh_intervals.assert_not_called()


if __name__ == "__main__":
    unittest.main()
