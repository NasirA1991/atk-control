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

from atk_control.game_profiles import (
    GameProfileService,
    GameProfileStore,
    identity_from_device,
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


if __name__ == "__main__":
    unittest.main()
