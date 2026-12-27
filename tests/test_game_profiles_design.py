"""Copy and picker-label rules for the Game Profiles page redesign.

These cover the module-level wording helpers in ``game_profiles_ui`` without
constructing any GTK widget, so they run in the plain (no-display) suite.
Widget behaviour is covered by ``scripts/ui_smoke.py`` and the recorded
``results/`` evidence of the lab run.
"""

from __future__ import annotations

import unittest

try:
    from atk_control import game_profiles_ui as gpui
except (ImportError, ValueError):  # GTK/Adwaita unavailable
    gpui = None


@unittest.skipIf(gpui is None, "GTK/Adwaita unavailable")
class PickerChoiceLabelTests(unittest.TestCase):
    def test_same_names_and_counts_are_distinct(self) -> None:
        choices = (("a", "Desktop · no linked games"), ("b", "Desktop · no linked games"))
        labels = gpui.setup_labels(choices)
        self.assertEqual(len(set(labels)), 2)
        self.assertTrue(all("Desktop" in x for x in labels))

    def test_counts_are_not_duplicated(self) -> None:
        labels = gpui.setup_labels((("a", "Desktop · 1 linked game · model/receiver match"),))
        self.assertEqual(labels, ["Desktop · 1 linked game"])

    def test_pairing_match_is_visible(self) -> None:
        self.assertIn("pairing match", gpui.setup_labels((("a", "Desk · pairing match"),))[0])


@unittest.skipIf(gpui is None, "GTK/Adwaita unavailable")
class CopyTests(unittest.TestCase):
    def test_local_only_note_states_storage_and_no_mouse_write(self) -> None:
        note = gpui.LOCAL_ONLY_NOTE
        self.assertIn("stored on this computer only", note)
        self.assertIn("does not change the mouse", note)

    def test_offline_label_no_longer_sounds_like_hardware_management(self) -> None:
        self.assertEqual(gpui.OFFLINE_LINKS_LABEL, "Game links for")
        self.assertNotIn("mouse", gpui.OFFLINE_LINKS_LABEL.lower())

    def test_manual_mode_subtitle_explains_no_watching(self) -> None:
        self.assertIn("No game activity is watched", gpui.MANUAL_MODE_SUBTITLE)

    def test_suggest_mode_subtitle_explains_confirmation(self) -> None:
        self.assertIn("you confirm each switch", gpui.SUGGEST_MODE_SUBTITLE)

    def test_gamemode_subtitle_refers_to_the_visible_target_row(self) -> None:
        # The target row now sits above the switch, not inside an expander.
        self.assertIn("selected above", gpui.GAMEMODE_SWITCH_SUBTITLE)
        self.assertNotIn("Temporary profile", gpui.GAMEMODE_SWITCH_SUBTITLE)

    def test_hero_captions_name_the_active_bank_and_target(self) -> None:
        self.assertEqual(gpui.HERO_ACTIVE_CAPTION, "Your mouse is on")
        self.assertEqual(gpui.HERO_TARGET_CAPTION, "Gaming slot")

    def test_empty_library_hint_invites_scan_or_manual_add(self) -> None:
        self.assertIn("Scan", gpui.EMPTY_LIBRARY_HINT)
        self.assertIn("add one manually", gpui.EMPTY_LIBRARY_HINT)

    def test_target_tooltip_mentions_per_game_overrides(self) -> None:
        self.assertIn("Each game below can use a different profile", gpui.TARGET_TOOLTIP)

    def test_no_games_notice_points_at_the_library(self) -> None:
        self.assertIn("below", gpui.NO_GAMES_NOTICE)

    def test_slot_tile_subtitle_does_not_claim_the_mouse_is_on_every_slot(self) -> None:
        # Regression: the weak-identity tile subtitle read "On mouse" on all four
        # tiles while the hero already names the single active slot.
        self.assertEqual(gpui.SLOT_TILE_ONBOARD_SUBTITLE, "Onboard")
        self.assertNotIn("mouse is on", gpui.SLOT_TILE_ONBOARD_SUBTITLE.lower())

    def test_weak_identity_suffix_is_not_repeated_next_to_the_full_warning(self) -> None:
        # Regression: with "Switch" stored and a weak identity, the detection
        # subtitle showed the same "unique mouse identity" reason twice (plus the
        # session banner). The suffix must be empty in exactly that case.
        warning = "Automatic switching needs a unique mouse identity."
        self.assertEqual(gpui.weak_identity_suffix(2, warning), "")
        self.assertIn("unique mouse ID", gpui.weak_identity_suffix(1, ""))
        self.assertIn("unique mouse ID", gpui.weak_identity_suffix(2, ""))


if __name__ == "__main__":
    unittest.main()
