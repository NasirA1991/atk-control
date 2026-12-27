"""Identity, confirmation and local-record regressions.

Synthetic controller and store data only.  No HID device is opened.
"""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from test_capabilities import session

from atk_control.game_profiles import (
    GameCandidate,
    GameProfileService,
    GameProfileStore,
    identity_diagnosis,
    identity_from_device,
    pairing_token_status,
)
from atk_control.protocol import DeviceInfo
from atk_control.state import MouseState
from atk_control.worker import DeviceWorker


def receiver_state(rf_id: str = "") -> MouseState:
    return MouseState(
        vendor_id=0x373B,
        product_id=0x1040,
        cid=2,
        mid=54,
        model_name="MAD R +",
        via_receiver=True,
        receiver_pid=0x1040,
        rf_id=rf_id,
        protocol="v1",
        profile=2,
    )


def receiver_info() -> DeviceInfo:
    return DeviceInfo(
        path="/dev/hidraw-test",
        vendor_id=0x373B,
        product_id=0x1040,
        product_name="MAD R + receiver",
        unique_id="",
    )


def wired_state() -> MouseState:
    return MouseState(
        vendor_id=0x373B,
        product_id=0x0002,
        cid=2,
        mid=54,
        model_name="MAD R +",
        via_receiver=False,
        wired=True,
        rf_id="",
        protocol="v1",
        profile=2,
    )


def wired_info(unique_id: str = "WIRED-1") -> DeviceInfo:
    return DeviceInfo(
        path="/dev/hidraw-test",
        vendor_id=0x373B,
        product_id=0x0002,
        product_name="MAD R +",
        unique_id=unique_id,
    )


class ProfileIdentityRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "game-profiles.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def service(self) -> GameProfileService:
        return GameProfileService(GameProfileStore.load(self.path))

    def test_profile_change_keeps_confirmation_but_advances_edit_generation(self) -> None:
        ctl = session("v1", (2, 54))
        ctl.transport.profile = 1
        ctl.transport.receiver_online = lambda: {"online": True, "rf_id": ""}
        ctl.read_full()
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker._controller = ctl
        worker._generation = 1
        worker._connection_generation = 1
        worker._store_state(ctl.state)

        service = self.service()
        service.observe(
            worker.state, ctl.info, generation=worker.connection_generation
        )
        created = service.create_new()
        self.assertIsNotNone(created)
        self.assertEqual(service.active_id, created)

        # An onboard profile-button press changes the bank, not the connection
        # or the mouse identity.
        ctl.transport.profile = 2
        with patch("atk_control.worker.os.path.exists", return_value=True):
            worker._poll(force_full=True)

        self.assertEqual(worker.generation, 2)
        self.assertEqual(worker.connection_generation, 1)
        self.assertIsNotNone(service.identity)
        service.observe(
            worker.state, ctl.info, generation=worker.connection_generation
        )
        self.assertEqual(service.active_id, created)
        self.assertEqual(service.names, ("Profile 1", "Profile 2", "Profile 3", "Profile 4"))

        # A real reconnect still invalidates the per-connection confirmation.
        worker._disconnect()
        self.assertEqual(worker.connection_generation, 2)
        service.disconnect()
        service.observe(
            receiver_state(""), receiver_info(),
            generation=worker.connection_generation,
        )
        self.assertIsNone(service.active_id)
        self.assertEqual(len(service.view.candidates), 1)

    def test_create_new_refuses_a_second_record_while_a_record_is_active(self) -> None:
        service = self.service()
        state = receiver_state("")
        info = receiver_info()
        service.observe(state, info, generation=1)
        self.assertTrue(service.view.can_create)
        first = service.create_new()
        self.assertIsNotNone(first)
        self.assertEqual(service.active_id, first)
        self.assertFalse(service.view.can_create)
        self.assertEqual(len(service.store.enrollments), 1)

        second = service.create_new()
        self.assertIsNone(second)
        self.assertEqual(service.active_id, first)
        self.assertEqual(len(service.store.enrollments), 1)
        self.assertIn("already selected", service.store.error or "")

        # A later connection may still choose Start fresh deliberately.
        service.observe(state, info, generation=2)
        self.assertIsNone(service.active_id)
        self.assertTrue(service.view.can_create)
        third = service.create_new()
        self.assertIsNotNone(third)
        self.assertNotEqual(third, first)
        self.assertEqual(len(service.store.enrollments), 2)

    def test_same_name_and_save_time_are_distinguished_by_link_count(self) -> None:
        store = GameProfileStore.load(self.path)
        identity = identity_from_device(receiver_state(""), receiver_info())
        assert identity is not None
        first = store.create_enrollment(identity, now=1_760_000_000)
        second = store.create_enrollment(identity, now=1_760_000_000)
        assert first is not None and second is not None
        names = ["Desktop", "Profile 2", "Profile 3", "Profile 4"]
        self.assertTrue(store.set_names(first, names))
        self.assertTrue(store.set_names(second, names))
        game = store.add_manual_game("Orbit")
        assert game is not None
        self.assertTrue(store.set_game_links(first, 2, [game]))

        resolution = store.resolve(identity)
        self.assertIsNone(resolution.automatic)
        by_id = {candidate.id: candidate for candidate in resolution.candidates}
        self.assertEqual(set(by_id), {first, second})
        self.assertTrue(by_id[first].matched_weak)
        self.assertFalse(by_id[first].matched_strong)
        self.assertEqual(by_id[first].link_count, 1)
        self.assertEqual(by_id[second].link_count, 0)
        self.assertIn("1 linked game", by_id[first].label)
        self.assertIn("no linked games", by_id[second].label)
        self.assertIn("model/receiver match", by_id[first].label)
        self.assertNotEqual(by_id[first].label, by_id[second].label)

        offline = {summary.id: summary for summary in store.summaries()}
        self.assertEqual(offline[first].link_count, 1)
        self.assertIn("1 linked game", offline[first].label)
        self.assertNotIn("match", offline[first].label)

    def test_strong_candidates_report_pairing_match_and_weak_only_records_do_not(self) -> None:
        store = GameProfileStore.load(self.path)
        weak = identity_from_device(receiver_state(""), receiver_info())
        strong = identity_from_device(receiver_state("A4 19 7C"), receiver_info())
        assert weak is not None and strong is not None
        weak_id = store.create_enrollment(weak)
        assert weak_id is not None

        resolution = store.resolve(strong)
        self.assertIsNone(resolution.automatic)
        self.assertEqual([candidate.id for candidate in resolution.candidates], [weak_id])
        candidate = resolution.candidates[0]
        self.assertFalse(candidate.matched_strong)
        self.assertTrue(candidate.matched_weak)
        self.assertIn("model/receiver match", candidate.label)

        duplicate = store.create_enrollment(strong)
        duplicate_again = store.create_enrollment(strong)
        assert duplicate is not None and duplicate_again is not None
        ambiguous = store.resolve(strong)
        self.assertIsNone(ambiguous.automatic)
        strong_candidates = {
            candidate.id: candidate for candidate in ambiguous.candidates
            if candidate.matched_strong
        }
        self.assertEqual(set(strong_candidates), {duplicate, duplicate_again})
        self.assertIn("pairing match", strong_candidates[duplicate].label)

    def test_pairing_token_classification_never_echoes_the_value(self) -> None:
        cases = {
            None: "missing",
            "": "missing",
            "   ": "missing",
            "000000": "placeholder",
            "FFFFFF": "placeholder",
            "00 00 00": "placeholder",
            "A4 19": "malformed",
            "GG 11 22": "malformed",
            "A4 19 7C": "usable",
            "a4197c": "usable",
        }
        store = GameProfileStore.load(self.path)
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(pairing_token_status(raw), expected)
                state = replace(receiver_state(""), rf_id=raw)
                identity = identity_from_device(state, receiver_info())
                assert identity is not None
                diagnosis = identity_diagnosis(
                    state, receiver_info(), resolution=store.resolve(identity)
                )
                self.assertEqual(diagnosis["receiver_pairing_token"], expected)
                self.assertEqual(diagnosis["strong_identity"], expected == "usable")
                self.assertEqual(
                    diagnosis["automatic_identity_eligible"], expected == "usable"
                )
                rendered = repr(diagnosis)
                for value in ("A4 19 7C", "a4197c", "A4197C", "000000", "FFFFFF"):
                    self.assertNotIn(value, rendered)

    def test_wired_diagnostic_uses_hid_identity_and_marks_token_not_applicable(self) -> None:
        state = wired_state()
        for unique_id, expected in (("WIRED-1", True), ("unknown", False), ("", False)):
            with self.subTest(unique_id=unique_id):
                info = wired_info(unique_id)
                identity = identity_from_device(state, info)
                assert identity is not None
                diagnosis = identity_diagnosis(state, info)
                self.assertEqual(diagnosis["link"], "wired")
                self.assertEqual(diagnosis["receiver_pairing_token"], "not applicable")
                self.assertEqual(diagnosis["strong_identity"], expected)
                self.assertNotIn(unique_id or "<none>", repr(diagnosis))

    def test_unknown_state_has_safe_diagnosis(self) -> None:
        diagnosis = identity_diagnosis(MouseState())
        self.assertFalse(diagnosis["identity_available"])
        self.assertFalse(diagnosis["strong_identity"])
        self.assertFalse(diagnosis["automatic_identity_eligible"])
        self.assertEqual(diagnosis["candidate_count"], 0)

    def test_fixed_rf_is_limited_to_tested_mouse_and_receiver_revision(self):
        for vid, pid, bcd, mid, expected in (
            (0x373B, 0x1040, "0215", 54, True),
            (0x373B, 0x1040, "0216", 54, False),
            (0x373B, 0x1040, "0215", 8, False),
            (0x373B, 0x11D9, "0215", 54, False),
            (0x3554, 0x1040, "0215", 54, False),
        ):
            with self.subTest(vid=vid, pid=pid, bcd=bcd, mid=mid):
                ctl = session("v1", (2, mid))
                ctl.info = replace(ctl.info, vendor_id=vid, product_id=pid, bcd_device=bcd)
                ctl.read_full()
                self.assertEqual(ctl.transport.fixed_status_rf, expected)

    def test_live_read_drops_stale_pairing_token_when_receiver_stops_answering(self) -> None:
        ctl = session("v1", (2, 54))
        ctl.transport.profile = 1
        ctl.transport.receiver_online = lambda: {"online": True, "rf_id": "A4 19 7C"}
        state = ctl.read_full()
        self.assertEqual(state.rf_id, "A4 19 7C")

        ctl.transport.receiver_online = lambda: None
        # A short miss streak keeps the last observation to avoid flapping.
        for _ in range(2):
            self.assertEqual(ctl.read_live().rf_id, "A4 19 7C")
        # Once the receiver stops answering the pairing command, a previous
        # token must not make a same-model re-pair look like the old mouse.
        self.assertEqual(ctl.read_live().rf_id, "")
        self.assertEqual(ctl.read_live().rf_id, "")
        self.assertEqual(ctl.read_full().rf_id, "")

        ctl.transport.receiver_online = lambda: {"online": True, "rf_id": "AA BB CC"}
        self.assertEqual(ctl.read_live().rf_id, "")
        with patch("atk_control.controller.time.monotonic", return_value=ctl._receiver_retry_at + 1):
            self.assertEqual(ctl.read_full().rf_id, "AA BB CC")

    def test_defaults_require_consent_and_only_add_new_ids(self) -> None:
        service = self.service()
        service.observe(receiver_state("AA BB CC"), receiver_info())
        key = service.active_id
        assert key
        old = service.add_manual_game("Already unlinked")
        game = GameCandidate("steam:smoke:730", "CS2", "Steam", "steam", "730")
        future = GameCandidate("steam:smoke:2073850", "The Finals", "Steam", "steam", "2073850")
        self.assertTrue(service.merge_scan([game]))
        self.assertTrue(service.assign_game(game.id, 3, key))
        self.assertTrue(service.set_game_default(key, 2))
        self.assertTrue(service.merge_scan([game, future]))
        self.assertEqual(service.links(), {game.id: 3, future.id: 2})
        self.assertNotIn(old, service.links())
        self.assertFalse(service.detection_enabled())
        self.assertIn(("steam", "2073850", "The Finals", 2), service.detection_links())
        self.assertTrue(service.set_game_default(key, 4))
        self.assertEqual(service.links(), {game.id: 3, future.id: 4})
        self.assertTrue(service.assign_game(future.id, 0, key))
        self.assertTrue(service.merge_scan([game, future]))
        self.assertEqual(service.links(), {game.id: 3})
        self.assertEqual(self.service().store.links(key), service.links())

    def test_bulk_opt_in_overrides_and_disable(self) -> None:
        service = self.service()
        service.observe(receiver_state("AA BB CC"), receiver_info())
        key = service.active_id
        game = service.add_manual_game("Library entry")
        assert key and game
        self.assertFalse(service.set_game_default(key, True))
        self.assertFalse(service.set_game_default(key, 5))
        self.assertFalse(service.assign_game_for(key, game, 0, inherit=True))
        self.assertTrue(service.set_game_default(key, 2, include_existing=True))
        self.assertEqual(service.links(), {game: 2})
        self.assertTrue(service.assign_game(game, 2, key))
        self.assertTrue(service.set_game_default(key, 3))
        self.assertEqual(service.links(), {game: 2})
        self.assertTrue(service.assign_game_for(key, game, 0, inherit=True))
        self.assertEqual(service.links(), {game: 3})
        self.assertTrue(service.set_game_default(key, None))
        self.assertEqual(service.links(), {})
        self.assertEqual(service.store.followers(key), set())

    def test_default_is_scoped_to_setup_and_removed_games_are_forgotten(self) -> None:
        service = self.service()
        service.observe(receiver_state("AA BB CC"), receiver_info())
        key = service.active_id
        assert key
        self.assertTrue(service.set_game_default(key, 2))
        service.observe(receiver_state("11 22 33"), receiver_info())
        self.assertIsNone(service.active_id)
        other = service.create_new()
        assert other
        game = service.add_manual_game("New game")
        assert game
        self.assertEqual(service.store.links(key), {game: 2})
        self.assertFalse(service.set_game_default(key, 4))
        self.assertEqual(service.links(), {})
        self.assertTrue(service.remove_game(game))
        self.assertEqual(service.store.links(key), {})

    def test_start_fresh_does_not_copy_links_or_detection_consent(self) -> None:
        store = GameProfileStore.load(self.path)
        service = GameProfileService(store)
        state = receiver_state("")
        info = receiver_info()
        service.observe(state, info, generation=1)
        first = service.create_new()
        assert first is not None
        game = service.add_manual_game("Orbit")
        assert game is not None
        self.assertTrue(service.assign_game(game, 2, first))
        self.assertTrue(service.set_launch_mode(1, consent=True))
        self.assertTrue(store.detection(first)["consent"])
        self.assertEqual(store.links(first), {game: 2})

        service.observe(state, info, generation=2)
        second = service.create_new()
        assert second is not None
        self.assertNotEqual(first, second)
        self.assertEqual(store.links(second), {})
        self.assertEqual(
            store.detection(second),
            {"enabled": False, "consent": False, "files": False,
             "asked": False, "automatic": False, "hints": False},
        )
        self.assertEqual(store.links(first), {game: 2})
        self.assertTrue(store.detection(first)["consent"])


if __name__ == "__main__":
    unittest.main()
