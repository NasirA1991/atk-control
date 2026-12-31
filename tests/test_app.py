"""Application-level tray lifecycle tests."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

try:
    from atk_control.app import AtkApplication, main
except (ImportError, ValueError) as exc:  # GTK/Adwaita not installed
    AtkApplication = None
    main = None
    _IMPORT_ERROR = exc

from atk_control import config
from atk_control.game_profiles import (
    GameProfileService,
    GameProfileStore,
    default_profile_names,
)
from atk_control.protocol import DeviceInfo
from atk_control.state import MouseState
from atk_control.worker import RequestGuard


class _FakeTray:
    def __init__(self) -> None:
        self.visible = False
        self.starts = 0
        self.stops = 0
        self.updates: list[tuple] = []

    def start(self) -> bool:
        self.starts += 1
        self.visible = True
        return True

    def update(self, state, connected, message=None, caps=None) -> None:
        self.updates.append((state, connected, message, caps))

    def stop(self) -> None:
        self.stops += 1
        self.visible = False


class _FakeWorker:
    permission_denied = False
    capabilities = None
    state = None
    connected = True


class _FailingTray(_FakeTray):
    def start(self) -> bool:
        self.starts += 1
        return False


class _ProfileTray(_FakeTray):
    def __init__(self) -> None:
        super().__init__()
        self.names: tuple[str, ...] = default_profile_names()
        self.name_updates: list[tuple[str, ...]] = []

    def set_profile_names(self, names) -> None:
        self.names = tuple(names)
        self.name_updates.append(self.names)


class _ProfileWorker:
    permission_denied = False
    capabilities = None
    connected = True
    generation = 1

    def __init__(self) -> None:
        self.state = MouseState(
            vendor_id=0x373B,
            product_id=0x1040,
            cid=2,
            mid=54,
            model_name="MAD R +",
            via_receiver=True,
            receiver_pid=0x1040,
            rf_id="A4 19 7C",
            battery=76,
        )
        self.info = DeviceInfo(
            path="/dev/hidraw-test",
            vendor_id=0x373B,
            product_id=0x1040,
            product_name="MAD 8K Dongle",
            unique_id="",
        )
        self.submits: list[tuple] = []

    @property
    def device_info(self) -> DeviceInfo:
        return self.info

    def submit(self, *args, **kwargs) -> None:
        self.submits.append((args, kwargs))


@unittest.skipIf(AtkApplication is None, "GTK/Adwaita unavailable")
class TrayLifecycleTests(unittest.TestCase):
    def _app(self, tray: _FakeTray):
        app = AtkApplication.__new__(AtkApplication)
        app.tray = tray
        app.window = None
        app.worker = _FakeWorker()
        app._permission_prompted = False
        app._tray_fallback_shown = False
        app._latest_state = None
        app._latest_link = (False, None)
        return app

    def _notification_app(self):
        app = AtkApplication.__new__(AtkApplication)
        app.tray = None
        app.window = None
        app.worker = _FakeWorker()
        app._permission_prompted = False
        app._tray_fallback_shown = False
        app._latest_state = None
        app._latest_link = (False, None)
        app._low_battery_notified = set()
        app.send_notification = Mock()
        return app

    def test_tray_is_registered_before_any_mouse_is_present(self) -> None:
        tray = _FakeTray()
        app = self._app(tray)
        app._tray_unavailable = lambda: self.fail("unexpected fallback")
        app._start_tray(tray)
        self.assertEqual(tray.starts, 1)
        self.assertTrue(tray.visible)
        self.assertEqual(tray.updates, [])

    def test_missing_tray_host_uses_the_fallback_window(self) -> None:
        tray = _FailingTray()
        app = self._app(tray)
        fallback = []
        app._tray_unavailable = lambda: fallback.append(True)
        app._start_tray(tray)
        self.assertEqual(tray.starts, 1)
        self.assertEqual(fallback, [True])

    def test_setting_notifications_require_confirmed_changes_and_opt_in(self):
        app = self._notification_app()
        prefs = {"dpi_notifications": True, "profile_notifications": True}

        def apply(dpi, slot=1, rf="A", valid=True, generation=1):
            state = MouseState(cid=2, mid=54, model_name="MAD R+", profile=slot, rf_id=rf,
                               dpi=dpi, dpi_y=dpi, stages_observed=valid)
            app._notify_setting_changes(state, prefs, generation)

        apply(800)
        apply(800)
        apply(1600, 2)
        apply(1600, 2)
        app.send_notification.assert_called_once()
        self.assertEqual(app.send_notification.call_args.args[0], "mouse-settings")
        apply(800, 1, "B")
        apply(900, 1, "B", valid=False)
        apply(1200, 1, "B")
        apply(1300, 2, "B", generation=2)
        app.send_notification.assert_called_once()
        prefs["dpi_notifications"] = False
        apply(1400, 2, "B", generation=2)
        app.send_notification.assert_called_once()
        apply(1400, 3, "B", generation=2)
        self.assertEqual(app.send_notification.call_count, 2)
        prefs.clear()
        apply(1600)
        apply(900, 2)
        self.assertEqual(app.send_notification.call_count, 2)

    def test_linked_profile_notification_uses_unambiguous_game_and_profile_names(self):
        app = self._notification_app()
        app.game_session = SimpleNamespace(view=SimpleNamespace(source="linked", target=2))
        match = SimpleNamespace(slots={2}, titles=("Demo game",))
        app.game_detection = SimpleNamespace(view=SimpleNamespace(match=match))
        app._game_slot_label = lambda slot: "Competitive"
        prefs = {"profile_notifications": True}
        with patch("atk_control.app.Gio.Notification.new") as create:
            app._notify_setting_changes(MouseState(profile=1), prefs, 1)
            app._notify_setting_changes(MouseState(profile=2), prefs, 1)
            create.assert_called_once_with("Demo game")
            create.return_value.set_body.assert_called_once_with("Competitive activated")

    def test_low_battery_notification_uses_the_configured_threshold(self) -> None:
        app = self._notification_app()
        with patch("atk_control.app.config.load", return_value={
            "low_battery_notifications": True,
            "low_battery_threshold": 30,
        }):
            app._apply_state(MouseState(model_name="MAD R+", battery=31), set())
            app.send_notification.assert_not_called()
            app._apply_state(MouseState(model_name="MAD R+", battery=30), set())
            app.send_notification.assert_called_once()

    def test_low_battery_latch_is_per_device_and_hysteretic(self) -> None:
        app = self._notification_app()
        with patch("atk_control.app.config.load", return_value={
            "low_battery_notifications": True,
            "low_battery_threshold": 30,
        }):
            def a(battery, charging=False):
                return MouseState(
                    model_name="MAD R+", cid=2, mid=54,
                    battery=battery, charging=charging,
                )

            def b(battery, charging=False):
                return MouseState(
                    model_name="VXE R1", cid=2, mid=12,
                    battery=battery, charging=charging,
                )

            app._apply_state(a(10), set())
            self.assertEqual(app.send_notification.call_count, 1)
            app._apply_state(a(None), set())
            app._apply_state(a(10), set())
            self.assertEqual(app.send_notification.call_count, 1)
            app._apply_state(b(8), set())
            self.assertEqual(app.send_notification.call_count, 2)
            app._apply_state(b(None), set())
            app._apply_state(b(8), set())
            self.assertEqual(app.send_notification.call_count, 2)
            app._apply_state(b(8, charging=True), set())
            app._apply_state(b(8), set())
            self.assertEqual(app.send_notification.call_count, 3)
            app._apply_state(a(10), set())
            self.assertEqual(app.send_notification.call_count, 3)

    def test_low_battery_notification_can_be_disabled(self) -> None:
        app = self._notification_app()
        with patch("atk_control.app.config.load", return_value={
            "low_battery_notifications": False,
            "low_battery_threshold": 30,
        }):
            app._apply_state(MouseState(model_name="MAD R+", battery=10), set())
            app.send_notification.assert_not_called()

    def test_session_profile_drift_runs_before_generation_reconciliation(self) -> None:
        app = self._notification_app()
        worker = _ProfileWorker()
        app.worker = worker
        app.game_session = Mock()
        with patch("atk_control.app.config.load", return_value={}):
            app._apply_state(worker.state, set(), generation=1)
        self.assertEqual(
            [item[0] for item in app.game_session.method_calls],
            ["on_state", "refresh_rule"],
        )

    def test_detection_rule_refreshes_only_when_the_profile_view_changes(self) -> None:
        app = self._notification_app()
        app.worker = _ProfileWorker()
        service = SimpleNamespace(
            observe=Mock(return_value=False),
            active_id=None,
        )
        app.profile_service = service
        app.game_detection = Mock()
        with patch("atk_control.app.config.load", return_value={}):
            app._apply_state(MouseState(), set(), generation=1)
            app.game_detection.refresh_rule.assert_not_called()
            service.observe.return_value = True
            app._apply_state(MouseState(), set(), generation=1)
            app.game_detection.refresh_rule.assert_called_once_with()

    def test_profile_observer_receives_connection_generation_not_edit_generation(self) -> None:
        app = self._notification_app()
        worker = _ProfileWorker()
        worker.generation = 3
        worker.connection_generation = 2
        app.worker = worker
        service = SimpleNamespace(observe=Mock(return_value=False), active_id=None)
        app.profile_service = service
        with patch("atk_control.app.config.load", return_value={}):
            app._apply_state(
                worker.state, set(), generation=3, connection_generation=2
            )
        service.observe.assert_called_once_with(
            worker.state, worker.device_info, generation=2
        )

    def test_profile_observer_falls_back_to_edit_generation(self) -> None:
        app = self._notification_app()
        worker = _ProfileWorker()
        worker.generation = 3
        app.worker = worker
        service = SimpleNamespace(observe=Mock(return_value=False), active_id=None)
        app.profile_service = service
        with patch("atk_control.app.config.load", return_value={}):
            app._apply_state(worker.state, set(), generation=3)
        service.observe.assert_called_once_with(
            worker.state, worker.device_info, generation=3
        )

    def test_preferences_cache_reloads_after_config_changes(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": folder}
        ), patch("atk_control.app.config.load", wraps=config.load) as load:
            config.save({"tray_icon_style": "ring"})
            app = AtkApplication.__new__(AtkApplication)
            app._preferences_cache = None
            self.assertEqual(app._preferences()["tray_icon_style"], "ring")
            self.assertEqual(load.call_count, 1)
            self.assertEqual(app._preferences()["tray_icon_style"], "ring")
            self.assertEqual(load.call_count, 1)
            config.save({"tray_icon_style": "number"})
            self.assertEqual(app._preferences()["tray_icon_style"], "number")
            self.assertEqual(load.call_count, 2)

    def test_unknown_or_retired_tray_style_is_not_saved(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": folder}
        ):
            config.save({"tray_icon_style": "ring"})
            app = AtkApplication.__new__(AtkApplication)
            app.tray = None
            app.window = None
            app._tray_style("quad")
            self.assertEqual(config.load()["tray_icon_style"], "ring")

    def test_start_minimized_config_is_passed_to_the_application(self) -> None:
        with patch("atk_control.app.config.load", return_value={
            "start_hidden": True,
        }), patch("atk_control.app.AtkApplication") as application:
            application.return_value.run.return_value = 0
            self.assertEqual(main([]), 0)
            self.assertTrue(application.call_args.kwargs["start_hidden"])

    def test_tray_edits_require_a_displayed_snapshot(self):
        app = AtkApplication.__new__(AtkApplication)
        app.worker = Mock()
        app._latest_generation = 7
        for handler, value, method in (
            (app._tray_polling, 500, "polling"),
            (app._tray_motion, True, "motion_sync"),
            (app._tray_ripple, True, "ripple"),
            (app._tray_straight, True, "straight_line"),
            (app._tray_profile, 2, "profile"),
        ):
            app.worker.submit.reset_mock()
            app._latest_state = None
            handler(value)
            app.worker.submit.assert_not_called()
            app._latest_state = MouseState(profile=1, stage_count=3)
            handler(value)
            app.worker.submit.assert_called_once_with(
                method, value, key=None, guard=RequestGuard(7, 1, 3)
            )

    def test_tray_dpi_resolves_the_active_stage_in_the_worker(self) -> None:
        app = AtkApplication.__new__(AtkApplication)
        app.worker = Mock()
        app._latest_state = MouseState(profile=1, stage_count=3)
        app._latest_generation = 7
        app.worker.state = MouseState(profile=2, active_stage=2)
        app.worker.generation = 8
        app._tray_dpi(1600)
        app.worker.submit.assert_called_once_with(
            "stage_dpi_active", 1600, 1600, key="tray-dpi", guard=RequestGuard(7, 1, 3)
        )

    def test_stale_state_is_ignored_but_link_callbacks_are_not_dropped(self) -> None:
        app = self._notification_app()
        app.worker.generation = 2
        stale_state = MouseState(model_name="Stale", battery=80)
        self.assertFalse(app._apply_state(stale_state, set(), generation=1))
        self.assertIsNone(app._latest_state)
        fresh_state = MouseState(model_name="Fresh", battery=80)
        with patch("atk_control.app.config.load", return_value={}):
            self.assertFalse(app._apply_state(fresh_state, set(), generation=2))
        self.assertEqual(app._latest_state.model_name, "Fresh")
        app.worker.generation = 3
        app.game_session = Mock()
        app._latest_link = (True, None)
        app._apply_link(False, "quick reconnect", generation=2)
        self.assertIsNone(app._latest_generation)
        app._apply_link(True, None, generation=3)
        self.assertEqual(
            app.game_session.on_link.call_args_list,
            [call(False), call(True)],
        )
        self.assertEqual(app.game_session.refresh_rule.call_count, 2)
        self.assertEqual(app._latest_link, (True, None))

    def test_disconnect_keeps_the_tray_item_registered(self) -> None:
        tray = _FakeTray()
        app = self._app(tray)
        app._apply_link(True, None)
        self.assertTrue(tray.visible)
        app._apply_link(False, "the paired mouse is offline")
        self.assertTrue(tray.visible)
        self.assertEqual(tray.stops, 0)
        self.assertIsNone(tray.updates[-1][0])
        self.assertFalse(tray.updates[-1][1])
        app._apply_link(True, None)
        self.assertEqual(tray.starts, 1)
        self.assertEqual(tray.stops, 0)


@unittest.skipIf(AtkApplication is None, "GTK/Adwaita unavailable")
class LocalProfileAppTests(unittest.TestCase):
    def test_state_auto_selects_a_strong_mouse_and_rename_updates_tray(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": folder}
        ), patch("atk_control.app.config.load", return_value={}):
            worker = _ProfileWorker()
            store = GameProfileStore.load()
            service = GameProfileService(store)
            app = AtkApplication.__new__(AtkApplication)
            app.worker = worker
            app.tray = _ProfileTray()
            app.window = Mock()
            app._permission_prompted = False
            app._tray_fallback_shown = False
            app._latest_state = None
            app._latest_link = (False, None)
            app._low_battery_notified = set()
            app._preferences_cache = None
            app.send_notification = Mock()
            app.profile_store = store
            app.profile_service = service
            service.on_change = app._profile_service_changed

            self.assertFalse(app._apply_state(worker.state, set(), generation=1))
            self.assertIsNotNone(service.active_id)
            self.assertTrue(app.window.on_state.called)
            self.assertTrue(app.window.on_profiles_changed.called)
            self.assertEqual(worker.submits, [])
            self.assertEqual(app._latest_link, (True, None))

            self.assertTrue(
                service.save_names(
                    ["Everyday", "Competitive", "Adventure", "Creative"]
                )
            )
            self.assertEqual(
                app.tray.names,
                ("Everyday", "Competitive", "Adventure", "Creative"),
            )
            self.assertEqual(worker.submits, [])

            self.assertFalse(app._apply_link(False, "test disconnect", generation=1))
            self.assertIsNone(service.active_id)
            self.assertEqual(app.tray.names, default_profile_names())
            self.assertEqual(worker.submits, [])


@unittest.skipIf(AtkApplication is None, "GTK/Adwaita unavailable")
class QuitGuardTests(unittest.TestCase):
    def _app(self, view):
        app = AtkApplication.__new__(AtkApplication)
        app.game_session = SimpleNamespace(view=view)
        app._quitting = False
        app._quit_dialog = None
        app._quit_after_restore = False
        app._quit_now = Mock()
        app._show_quit_active_dialog = Mock(return_value=True)
        app._show_quit_pending_dialog = Mock(return_value=True)
        app._toast_from_thread = Mock()
        return app

    @staticmethod
    def _view(**overrides):
        values = {
            "phase": "active",
            "source": "gamemode",
            "can_end": True,
            "pending": None,
            "recovery": None,
            "recovery_unreadable": False,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_an_owned_session_gets_a_return_dialog_before_quitting(self) -> None:
        app = self._app(self._view())
        self.assertTrue(app._request_quit())
        app._show_quit_active_dialog.assert_called_once()
        app._show_quit_pending_dialog.assert_not_called()
        app._quit_now.assert_not_called()

    def test_a_pending_transition_gets_the_pending_dialog(self) -> None:
        for phase in ("starting", "ending"):
            with self.subTest(phase=phase):
                app = self._app(self._view(phase=phase))
                app._request_quit()
                app._show_quit_active_dialog.assert_not_called()
                app._show_quit_pending_dialog.assert_called_once()
                app._quit_now.assert_not_called()

    def test_no_owned_session_quits_without_a_dialog(self) -> None:
        app = self._app(self._view(phase="waiting", source=None, can_end=False))
        app._request_quit()
        app._show_quit_active_dialog.assert_not_called()
        app._show_quit_pending_dialog.assert_not_called()
        app._quit_now.assert_called_once()

    def test_quit_after_restore_waits_for_the_return(self) -> None:
        app = self._app(self._view(phase="ending"))
        app._quit_after_restore = True
        app._continue_quit_after_restore()
        app._quit_now.assert_not_called()
        self.assertTrue(app._quit_after_restore)

    def test_quit_after_restore_quits_once_the_session_is_gone(self) -> None:
        app = self._app(self._view(phase="waiting", source=None, can_end=False))
        app._quit_after_restore = True
        app._continue_quit_after_restore()
        app._quit_now.assert_called_once()

    def test_quit_after_restore_cancels_if_the_restore_is_interrupted(self) -> None:
        app = self._app(self._view(phase="ending"))
        app._quit_after_restore = True
        app.game_session.view = self._view(phase="review", recovery={"session_id": "s"})
        app._continue_quit_after_restore()
        app._quit_now.assert_not_called()
        self.assertFalse(app._quit_after_restore)
        self.assertTrue(app._toast_from_thread.called)

    def test_quit_after_restore_cancels_if_the_session_continues(self) -> None:
        app = self._app(self._view(phase="active"))
        app._quit_after_restore = True
        app._continue_quit_after_restore()
        app._quit_now.assert_not_called()
        self.assertFalse(app._quit_after_restore)


if __name__ == "__main__":
    unittest.main()
