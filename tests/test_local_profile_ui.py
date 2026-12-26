"""Local profile controls must not submit any hardware operation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

try:
    from atk_control.ui import MainWindow
except (ImportError, ValueError):  # GTK/Adwaita unavailable
    MainWindow = None

try:
    from atk_control.game_profiles_ui import GameProfilesPage
except (ImportError, ValueError):
    GameProfilesPage = None

from atk_control.game_profiles import (
    GameProfileService,
    GameProfileStore,
)
from atk_control.protocol import DeviceInfo
from atk_control.state import MouseState


def _state() -> MouseState:
    return MouseState(
        vendor_id=0x373B,
        product_id=0x1040,
        cid=2,
        mid=54,
        model_name="MAD R +",
        via_receiver=True,
        receiver_pid=0x1040,
        rf_id="A4 19 7C",
        profile=2,
    )


def _info() -> DeviceInfo:
    return DeviceInfo(
        path="/dev/hidraw-test",
        vendor_id=0x373B,
        product_id=0x1040,
        product_name="MAD 8K Dongle",
        unique_id="",
    )


@unittest.skipIf(MainWindow is None, "GTK/Adwaita unavailable")
class LocalProfileUiActionTests(unittest.TestCase):
    def test_custom_button_placeholder_is_not_submitted_or_left_selected(self) -> None:
        state = SimpleNamespace(buttons=[])
        harness = SimpleNamespace(
            _loading=False,
            _button_action_keys=["left", "custom"],
            _state=state,
            _update_buttons=Mock(),
            worker=Mock(),
        )
        dropdown = Mock()
        dropdown.get_selected.return_value = 1
        MainWindow._button_selected(harness, 0, dropdown)
        harness._update_buttons.assert_called_once_with(state)
        harness.worker.submit.assert_not_called()
        self.assertFalse(harness._loading)

    def test_raw_report_opt_in_only_applies_on_the_device_page(self) -> None:
        checkbox = Mock()
        checkbox.get_active.return_value = True
        stack = Mock()
        harness = SimpleNamespace(include_raw_report=checkbox, stack=stack)
        stack.get_visible_child_name.return_value = "overview"
        self.assertFalse(MainWindow._report_include_raw(harness))
        stack.get_visible_child_name.return_value = "device"
        self.assertTrue(MainWindow._report_include_raw(harness))
        checkbox.get_active.return_value = False
        self.assertFalse(MainWindow._report_include_raw(harness))

    def test_save_names_uses_the_service_and_never_calls_the_worker(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = GameProfileStore.load(Path(folder) / "game-profiles.json")
            service = GameProfileService(store)
            service.observe(_state(), _info(), generation=1)
            self.assertIsNotNone(service.active_id)
            worker = Mock()
            note = SimpleNamespace(text="", set_text=lambda value: setattr(note, "text", value))
            harness = SimpleNamespace(
                _profile_service=service,
                profile_name_entries=[
                    SimpleNamespace(get_text=lambda value=value: value)
                    for value in ("Everyday", "Competitive", "Adventure", "Creative")
                ],
                profile_names_note=note,
                worker=worker,
                toast=Mock(),
                _refresh_profile_controls=Mock(),
                _update_profile_name_state=Mock(),
            )
            MainWindow._save_profile_names(harness)
            self.assertEqual(
                service.names,
                ("Everyday", "Competitive", "Adventure", "Creative"),
            )
            worker.submit.assert_not_called()
            self.assertTrue(harness.toast.called)

    def test_save_names_without_a_selected_mouse_does_not_call_the_worker(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = GameProfileStore.load(Path(folder) / "game-profiles.json")
            service = GameProfileService(store)
            service.observe(
                MouseState(
                    vendor_id=0x373B,
                    product_id=0x1040,
                    cid=2,
                    mid=54,
                    via_receiver=True,
                    receiver_pid=0x1040,
                    rf_id="",
                    profile=2,
                ),
                _info(),
                generation=1,
            )
            worker = Mock()
            harness = SimpleNamespace(
                _profile_service=service,
                profile_name_entries=[
                    SimpleNamespace(get_text=lambda value=value: value)
                    for value in ("Everyday", "Profile 2", "Profile 3", "Profile 4")
                ],
                profile_names_note=SimpleNamespace(text="", set_text=lambda value: None),
                worker=worker,
                toast=Mock(),
                _refresh_profile_controls=Mock(),
                _update_profile_name_state=Mock(),
            )
            MainWindow._save_profile_names(harness)
            worker.submit.assert_not_called()
            self.assertIsNone(service.active_id)


@unittest.skipIf(GameProfilesPage is None, "GTK/Adwaita unavailable")
class GameProfilesReadinessTests(unittest.TestCase):
    def test_recovery_identity_status_distinguishes_connection_states(self) -> None:
        record = {"enrollment_id": "e1"}
        service = SimpleNamespace(active_id=None, identity=None)
        page = SimpleNamespace(service=service)
        self.assertEqual(
            GameProfilesPage._record_mouse_status(page, record), "disconnected"
        )
        service.identity = SimpleNamespace(has_strong=False)
        self.assertEqual(
            GameProfilesPage._record_mouse_status(page, record), "unconfirmed"
        )
        service.active_id = "e2"
        self.assertEqual(
            GameProfilesPage._record_mouse_status(page, record), "different"
        )
        service.active_id = "e1"
        self.assertEqual(
            GameProfilesPage._record_mouse_status(page, record), "same"
        )

    def test_automatic_mode_warns_for_weak_identity_and_scope_fallback(self) -> None:
        service = SimpleNamespace(
            store=SimpleNamespace(writable=True),
            identity=SimpleNamespace(has_strong=False),
            detection_links=lambda: (),
        )
        window = SimpleNamespace(
            worker=SimpleNamespace(can_switch_profiles=True),
        )
        page = SimpleNamespace(
            service=service,
            window=window,
            _detection_view=lambda: None,
        )
        self.assertIn(
            "unique mouse identity",
            GameProfilesPage._automatic_switching_warning(page),
        )
        service.identity = SimpleNamespace(has_strong=True)
        service.detection_links = lambda: (
            ("steam", "730", "Counter-Strike 2", 2),
        )
        page._detection_view = lambda: SimpleNamespace(
            state="watching", source="steam-scopes"
        )
        self.assertIn(
            "Steam activity log",
            GameProfilesPage._automatic_switching_warning(page),
        )
        page._detection_view = lambda: SimpleNamespace(
            state="watching", source="steam-log"
        )
        self.assertEqual(
            GameProfilesPage._automatic_switching_warning(page), ""
        )

    def test_scope_fallback_is_not_downgraded_when_a_native_file_link_exists(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            native = Path(folder) / "Game.run"
            native.write_bytes(b"native payload")
            service = SimpleNamespace(
                store=SimpleNamespace(writable=True),
                identity=SimpleNamespace(has_strong=True),
                detection_links=lambda: (
                    ("steam", "730", "Counter-Strike 2", 2),
                    ("file", f"file:{native}", "Local Game", 3),
                ),
            )
            window = SimpleNamespace(
                worker=SimpleNamespace(can_switch_profiles=True),
            )
            page = SimpleNamespace(
                service=service,
                window=window,
                _detection_view=lambda: SimpleNamespace(
                    state="watching", source="steam-scopes+files"
                ),
            )
            self.assertEqual(
                GameProfilesPage._automatic_switching_warning(page), ""
            )

    def test_conflict_action_clears_search_and_launcher_filter(self) -> None:
        library = SimpleNamespace(launcher=Mock(), search=Mock())
        page = SimpleNamespace(
            _detected_action_kind="conflict",
            library=library,
        )
        GameProfilesPage._detected_action_clicked(page)
        library.launcher.set_selected.assert_called_once_with(0)
        library.search.set_text.assert_called_once_with("")
        library.search.grab_focus.assert_called_once_with()

    def test_saved_mouse_selection_survives_a_label_refresh(self) -> None:
        mouse_choice = Mock()
        mouse_choice.get_selected.return_value = 2
        candidates = [
            SimpleNamespace(id="first", label="First mouse"),
            SimpleNamespace(id="second", label="Second mouse"),
        ]
        service = SimpleNamespace(
            view=SimpleNamespace(
                candidates=candidates,
                identity_available=True,
                can_create=False,
            ),
            store=SimpleNamespace(writable=True),
        )
        page = SimpleNamespace(
            service=service,
            window=SimpleNamespace(_connected=True),
            mouse_choice=mouse_choice,
            _choices=(("first", "Old label"), ("second", "Old label")),
            mouse_actions=Mock(),
            change_setup=Mock(),
            mouse_note=Mock(),
            _selector_locked=Mock(return_value=False),
            _session_view=Mock(return_value=None),
            use_mouse=Mock(),
            new_mouse=Mock(),
            offline_actions=Mock(),
            offline_mouse_choice=Mock(),
            offline_label=Mock(),
            _offline_id=None,
            _offline_choices=(),
            _offline_updating=False,
        )
        GameProfilesPage._refresh_mouse_choice(page, None)
        mouse_choice.set_model.assert_called_once()
        mouse_choice.set_selected.assert_called_once_with(2)

    def test_automatic_detection_refusal_explains_the_current_session_lock(self) -> None:
        service = SimpleNamespace(
            automation_enabled=lambda: True,
            launch_mode=lambda: 0,
            identity=None,
        )
        page = SimpleNamespace(
            _detection_updating=False,
            service=service,
            _target_locked=GameProfilesPage._target_locked,
            _session_view=Mock(return_value=None),
            launch_mode=Mock(),
            window=SimpleNamespace(toast=Mock()),
            _refresh_detection=Mock(),
        )
        page.launch_mode.get_sensitive.return_value = True
        dropdown = Mock()
        dropdown.get_selected.return_value = 2
        GameProfilesPage._launch_mode_changed(page, dropdown, None)
        page.window.toast.assert_called_once_with(
            "Turn off automatic GameMode switching under “Manual session and GameMode”."
        )
        page.window.toast.reset_mock()
        page._session_view.return_value = SimpleNamespace(source="manual", phase="active")
        GameProfilesPage._launch_mode_changed(page, dropdown, None)
        page.window.toast.assert_called_once_with(
            "End the current session, then turn off GameMode switching."
        )

    def test_idle_temporary_profile_copy_does_not_reference_a_missing_session(self) -> None:
        view = SimpleNamespace(
            phase="idle",
            link=True,
            source=None,
            auto_enabled=False,
            target=None,
            auto_target=None,
            observer_state="off",
            auto_start_scheduled=False,
        )
        _pill, _css, _status, detail = GameProfilesPage._session_texts(
            SimpleNamespace(),
            view,
            ("Competitive", "Everyday", "Adventure", "Creative"),
        )
        self.assertEqual(
            detail,
            "Choose a profile and start a session. Use Return to switch back.",
        )


if __name__ == "__main__":
    unittest.main()
