from __future__ import annotations

import json
import stat
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from atk_control.game_profiles import (
    DeviceIdentity,
    GameCandidate,
    GameProfileService,
    GameProfileStore,
    _game_text,
    _valid_game_id,
    default_profile_names,
    effective_target_slot,
    identity_from_device,
    identity_keys,
    names_for_device,
    normalize_profile_names,
    profile_choice_label,
    profile_name,
)
from atk_control.protocol import DeviceInfo
from atk_control.state import MouseState


def state_for(
    *,
    via_receiver: bool = True,
    wired: bool = False,
    rf_id: str = "A4 19 7C",
    cid: int = 2,
    mid: int = 0x54,
    vendor_id: int = 0x373B,
    product_id: int = 0x1040,
    profile: int = 2,
) -> MouseState:
    return MouseState(
        vendor_id=vendor_id,
        product_id=product_id,
        cid=cid,
        mid=mid,
        model_name="MAD R +",
        via_receiver=via_receiver,
        wired=wired,
        rf_id=rf_id,
        receiver_pid=0x1040 if via_receiver else None,
        protocol="v1",
        profile=profile,
    )


def info_for(unique_id: str = "") -> DeviceInfo:
    return DeviceInfo(
        path="/dev/hidraw-test",
        vendor_id=0x373B,
        product_id=0x1040,
        product_name="MAD R + receiver",
        unique_id=unique_id,
    )


def wired_info_for(unique_id: str = "") -> DeviceInfo:
    return DeviceInfo(
        path="/dev/hidraw-test",
        vendor_id=0x373B,
        product_id=0x0002,
        product_name="MAD R +",
        unique_id=unique_id,
    )


class NameTests(unittest.TestCase):
    def test_empty_fields_and_trimming_restore_defaults(self) -> None:
        self.assertEqual(
            normalize_profile_names(["  Play ", "", "  ", "Last"]),
            ("Play", "Profile 2", "Profile 3", "Last"),
        )

    def test_duplicate_names_are_rejected_case_insensitively(self) -> None:
        for values in (
            ("Profile 2", "", "Profile 3", "Profile 4"),
            ("É", "e\u0301", "Profile 3", "Profile 4"),
            ("Play", " play ", "Profile 3", "Profile 4"),
        ):
            with self.assertRaises(ValueError):
                normalize_profile_names(values)

    def test_invalid_names_and_length_are_rejected(self) -> None:
        for values in (
            ("a" * 25, "B", "C", "D"),
            ("a\nb", "B", "C", "D"),
            ("a\u202eb", "B", "C", "D"),
        ):
            with self.assertRaises(ValueError):
                normalize_profile_names(values)
        with self.assertRaises(ValueError):
            normalize_profile_names(["one", "two"])

    def test_unicode_normalization_is_applied(self) -> None:
        self.assertEqual(
            normalize_profile_names(["e\u0301", "Profile 2", "Profile 3", "Profile 4"])[0],
            "é",
        )

    def test_display_labels_keep_defaults_short_and_show_custom_slots(self) -> None:
        names = ("Everyday", "Competitive", "Profile 3", "Creative")
        self.assertEqual(profile_name(names, 1), "Everyday")
        self.assertEqual(profile_choice_label(names, 2), "2 · Competitive")
        self.assertEqual(profile_choice_label(names, 3), "Profile 3")
        self.assertEqual(profile_choice_label(default_profile_names(), 4), "Profile 4")

    def test_defaults(self) -> None:
        self.assertEqual(
            default_profile_names(),
            ("Profile 1", "Profile 2", "Profile 3", "Profile 4"),
        )


class IdentityTests(unittest.TestCase):
    def test_strong_identity_uses_pairing_or_hid_identifier(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = GameProfileStore.load(Path(folder) / "store.json")
            identity = identity_from_device(state_for(), info_for("USB-1"))
            assert identity is not None
            strong, weak = identity_keys(identity, store.salt)
            self.assertIsNotNone(strong)
            self.assertRegex(strong or "", r"^[0-9a-f]{64}$")
            self.assertRegex(weak, r"^[0-9a-f]{64}$")

            other = DeviceIdentity(
                protocol=identity.protocol,
                vendor_id=identity.vendor_id,
                product_id=identity.product_id,
                cid=identity.cid,
                mid=identity.mid,
                link=identity.link,
                receiver_pid=identity.receiver_pid,
                rf_id="FF EE DD",
                hid_unique="USB-1",
            )
            other_strong, other_weak = identity_keys(other, store.salt)
            self.assertNotEqual(strong, other_strong)
            self.assertEqual(weak, other_weak)

    def test_only_strong_changes_with_salt_and_tokens(self) -> None:
        identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        self.assertFalse(repr(identity).count("AA BB CC"))
        strong, weak = identity_keys(identity, "00" * 16)
        strong2, weak2 = identity_keys(identity, "11" * 16)
        self.assertNotEqual(strong, strong2)
        self.assertNotEqual(weak, weak2)
        self.assertTrue(identity.has_strong)

    def test_weak_identity_has_no_strong_key(self) -> None:
        identity = DeviceIdentity(
            protocol="v2", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2,
        )
        strong, weak = identity_keys(identity, "00" * 16)
        self.assertIsNone(strong)
        self.assertRegex(weak, r"^[0-9a-f]{64}$")
        self.assertFalse(identity.has_strong)

    def test_receiver_serial_alone_cannot_identify_a_paired_mouse(self):
        for pairing in ("", "00 00 00", "FF FF FF"):
            identity = identity_from_device(state_for(rf_id=pairing), info_for("USB-1"))
            self.assertFalse(identity.has_strong)

    def test_receiver_strong_key_ignores_the_dongle_serial(self):
        first = identity_from_device(state_for(), info_for("USB-1"))
        second = identity_from_device(state_for(), info_for("USB-2"))
        assert first is not None and second is not None
        self.assertEqual(first, second)
        self.assertEqual(
            identity_keys(first, "00" * 16),
            identity_keys(second, "00" * 16),
        )

    def test_rf_pairing_is_case_and_space_normalised(self):
        identities = [
            identity_from_device(state_for(rf_id=pairing), info_for())
            for pairing in ("A4 19 7C", "a4197c", "a4  19\t7c")
        ]
        self.assertTrue(all(identity is not None for identity in identities))
        self.assertEqual(len(set(identities)), 1)
        assert identities[0] is not None
        self.assertEqual(identities[0].rf_id, "A4 19 7C")

    def test_incomplete_state_cannot_treat_a_receiver_serial_as_a_mouse(self):
        identity = identity_from_device(
            state_for(via_receiver=False, wired=False, rf_id=""),
            info_for("USB-1"),
        )
        assert identity is not None
        self.assertEqual(identity.link, "receiver")
        self.assertEqual(identity.hid_unique, "")
        self.assertFalse(identity.has_strong)

    def test_wired_hid_identifier_is_strong_and_placeholder_serials_are_not(self):
        first = identity_from_device(
            state_for(
                via_receiver=False, wired=True, rf_id="", product_id=0x0002
            ),
            wired_info_for("WIRED-1"),
        )
        second = identity_from_device(
            state_for(
                via_receiver=False, wired=True, rf_id="", product_id=0x0002
            ),
            wired_info_for("WIRED-2"),
        )
        assert first is not None and second is not None
        self.assertTrue(first.has_strong)
        self.assertNotEqual(identity_keys(first, "00" * 16), identity_keys(second, "00" * 16))
        for placeholder in (
            "",
            "0",
            "0000",
            "000000000000",
            "FFFF-FFFF-FFFF",
            "0000:0000:0000.0000",
            "unknown",
            "none",
        ):
            identity = identity_from_device(
                state_for(
                    via_receiver=False, wired=True, rf_id="", product_id=0x0002
                ),
                wired_info_for(placeholder),
            )
            assert identity is not None
            self.assertFalse(identity.has_strong, placeholder)

    def test_raw_pairing_identifier_is_not_in_repr(self) -> None:
        identity = identity_from_device(state_for(), info_for("USB-RAW"))
        assert identity is not None
        rendered = repr(identity)
        self.assertNotIn("A4 19 7C", rendered)
        self.assertNotIn("USB-RAW", rendered)

    def test_empty_state_has_no_identity(self) -> None:
        self.assertIsNone(identity_from_device(MouseState()))


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "game-profiles.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_game_text_preserves_unicode_rules_and_ascii_controls(self) -> None:
        for char in [*map(chr, range(128)), "é", "神", "\x85", "\u200b", "\ud800"]:
            text = f"A{char}B"
            with self.subTest(char=repr(char)):
                if unicodedata.category(char) in {"Cc", "Cs", "Cf"}:
                    with self.assertRaises(ValueError):
                        _game_text(text, 20, required=True)
                else:
                    self.assertEqual(_game_text(text, 20, required=True), text)
                if char.isascii():
                    self.assertEqual(_valid_game_id(text), char not in "\r\n\t\x00")
        self.assertEqual(_game_text(" Cafe\u0301 ", 4, required=True), "Café")

    def test_missing_file_is_empty_and_creates_no_file(self) -> None:
        store = GameProfileStore.load(self.path)
        self.assertTrue(store.writable)
        self.assertIsNone(store.error)
        self.assertEqual(store.summaries(), ())
        self.assertFalse(self.path.exists())

    def test_create_enrollment_persists_private_data_without_raw_identity(self) -> None:
        store = GameProfileStore.load(self.path)
        identity = identity_from_device(state_for(), info_for("USB-RAW"))
        assert identity is not None
        enrollment_id = store.create_enrollment(identity, ["Everyday", "", "Profile 3", "Creative"])
        self.assertIsNotNone(enrollment_id)
        assert enrollment_id is not None
        self.assertEqual(
            store.names(enrollment_id),
            ("Everyday", "Profile 2", "Profile 3", "Creative"),
        )
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn("A4 19 7C", raw)
        self.assertNotIn("USB-RAW", raw)
        loaded = GameProfileStore.load(self.path)
        self.assertTrue(loaded.writable)
        self.assertEqual(loaded.names(enrollment_id), store.names(enrollment_id))

    def test_strong_match_is_automatic_and_weak_match_is_a_candidate(self) -> None:
        store = GameProfileStore.load(self.path)
        strong_identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        first = store.create_enrollment(strong_identity)
        assert first is not None
        resolution = store.resolve(strong_identity)
        self.assertEqual(resolution.automatic, first)
        self.assertEqual(resolution.candidates, ())
        self.assertTrue(resolution.strong)

        weak_identity = DeviceIdentity(
            protocol="v2", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2,
        )
        weak_id = store.create_enrollment(weak_identity)
        assert weak_id is not None
        resolution = store.resolve(weak_identity)
        self.assertIsNone(resolution.automatic)
        self.assertEqual([candidate.id for candidate in resolution.candidates], [weak_id])
        self.assertTrue(resolution.candidates[0].matched_strong is False)
        self.assertFalse(resolution.strong)

    def test_two_strong_units_with_the_same_model_keep_separate_names(self) -> None:
        store = GameProfileStore.load(self.path)
        first_identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        second_identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="DD EE FF",
        )
        first = store.create_enrollment(first_identity)
        second = store.create_enrollment(second_identity)
        assert first is not None and second is not None
        self.assertTrue(store.set_names(first, ["First", "Profile 2", "Profile 3", "Profile 4"]))
        self.assertTrue(store.set_names(second, ["Second", "Profile 2", "Profile 3", "Profile 4"]))
        reloaded = GameProfileStore.load(self.path)
        self.assertEqual(reloaded.resolve(first_identity).automatic, first)
        self.assertEqual(reloaded.resolve(second_identity).automatic, second)
        self.assertEqual(reloaded.names(first)[0], "First")
        self.assertEqual(reloaded.names(second)[0], "Second")

    def test_duplicate_strong_keys_are_ambiguous(self) -> None:
        store = GameProfileStore.load(self.path)
        identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        first = store.create_enrollment(identity)
        second = store.create_enrollment(identity)
        assert first is not None and second is not None
        resolution = store.resolve(identity)
        self.assertIsNone(resolution.automatic)
        self.assertEqual({candidate.id for candidate in resolution.candidates}, {first, second})
        self.assertTrue(all(candidate.matched_strong for candidate in resolution.candidates))

    def test_new_strong_mouse_matching_weak_record_requires_confirmation(self) -> None:
        store = GameProfileStore.load(self.path)
        weak = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2,
        )
        old_id = store.create_enrollment(weak)
        assert old_id is not None
        strong = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        resolution = store.resolve(strong)
        self.assertIsNone(resolution.automatic)
        self.assertEqual([candidate.id for candidate in resolution.candidates], [old_id])
        self.assertTrue(resolution.strong)
        self.assertFalse(resolution.candidates[0].matched_strong)

    def test_rename_preserves_enrollment_and_other_data(self) -> None:
        store = GameProfileStore.load(self.path)
        identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        enrollment_id = store.create_enrollment(identity)
        assert enrollment_id is not None
        self.assertTrue(store.set_names(enrollment_id, ["Arena", "Profile 2", "Profile 3", "Profile 4"]))
        self.assertEqual(store.names(enrollment_id)[0], "Arena")
        reloaded = GameProfileStore.load(self.path)
        self.assertEqual(reloaded.names(enrollment_id)[0], "Arena")

    def test_invalid_names_are_rejected_without_changing_the_file(self) -> None:
        store = GameProfileStore.load(self.path)
        identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        enrollment_id = store.create_enrollment(identity)
        assert enrollment_id is not None
        before = self.path.read_bytes()
        self.assertFalse(store.set_names(enrollment_id, ["Play", " play ", "Profile 3", "Profile 4"]))
        self.assertIn("different", store.error or "")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(store.names(enrollment_id), default_profile_names())

    def test_write_failure_rolls_back_in_memory_names(self) -> None:
        store = GameProfileStore.load(self.path)
        identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        enrollment_id = store.create_enrollment(identity)
        assert enrollment_id is not None
        before = self.path.read_bytes()
        with mock.patch(
            "atk_control.game_profiles._atomic_write_json",
            side_effect=OSError("disk full"),
        ):
            self.assertFalse(store.set_names(enrollment_id, ["New", "Profile 2", "Profile 3", "Profile 4"]))
        self.assertEqual(store.names(enrollment_id), default_profile_names())
        self.assertEqual(self.path.read_bytes(), before)

    def test_malformed_file_is_kept_and_store_becomes_read_only(self) -> None:
        self.path.write_text('{"version": 1, "salt": "broken"', encoding="utf-8")
        before = self.path.read_bytes()
        store = GameProfileStore.load(self.path)
        self.assertFalse(store.writable)
        self.assertIn("Could not read", store.error or "")
        self.assertFalse(store.create_enrollment(state_identity()))
        self.assertEqual(self.path.read_bytes(), before)

    def test_newer_schema_is_not_overwritten(self) -> None:
        self.path.write_text(
            json.dumps({
                "version": 2,
                "salt": "00" * 16,
                "enrollments": {},
                "games": {},
            }),
            encoding="utf-8",
        )
        before = self.path.read_bytes()
        store = GameProfileStore.load(self.path)
        self.assertFalse(store.writable)
        self.assertIn("newer", store.error or "")
        self.assertFalse(store.create_enrollment(state_identity()))
        self.assertEqual(self.path.read_bytes(), before)

    def test_loaded_invalid_names_disable_the_store(self) -> None:
        self.path.write_text(
            json.dumps({
                "version": 1,
                "salt": "00" * 16,
                "enrollments": {
                    "abc": {
                        "created": 1.0,
                        "strong": None,
                        "weak": "00" * 32,
                        "names": ["one", "two"],
                        "snapshots": {},
                        "links": {},
                        "automation": {
                            "enabled": False,
                            "source": "gamemode",
                            "target": None,
                        },
                    }
                },
                "games": {},
            }),
            encoding="utf-8",
        )
        store = GameProfileStore.load(self.path)
        self.assertFalse(store.writable)
        self.assertIn("Could not read", store.error or "")

    def test_enrollment_label_uses_custom_name(self) -> None:
        summary = store_summary = GameProfileStore.load(self.path)
        identity = DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="AA BB CC",
        )
        enrollment_id = store_summary.create_enrollment(identity)
        assert enrollment_id is not None
        assert summary.set_names(enrollment_id, ["Everyday", "Competitive", "Profile 3", "Profile 4"])
        selected = summary.summaries()[0]
        self.assertTrue(selected.label.startswith("Everyday · created "))
        self.assertEqual(selected.names[1], "Competitive")

    def test_scan_merge_preserves_user_overrides_and_never_touches_manuals(self) -> None:
        store = GameProfileStore.load(self.path)
        first = GameCandidate(
            id="steam:ctx:100",
            title="Game One",
            source="Steam",
            provider="steam",
            provider_id="100",
            context="ctx",
        )
        self.assertTrue(store.merge_scan([first], scanned_at=100.0))
        self.assertTrue(store.edit_game("steam:ctx:100", title="My Name"))
        self.assertTrue(store.edit_game("steam:ctx:100", icon={"kind": "theme", "value": "custom"}))
        replacement = GameCandidate(
            id="steam:ctx:100",
            title="Game One Updated",
            source="Steam",
            provider="steam",
            provider_id="100",
            context="ctx",
        )
        self.assertTrue(store.merge_scan([replacement], scanned_at=200.0))
        game = store.game("steam:ctx:100")
        assert game is not None
        self.assertEqual(game.title, "My Name")
        self.assertEqual(game.icon, {"kind": "theme", "value": "custom"})
        self.assertEqual(game.added, 100.0)  # rescans preserve the original added time

        manual_id = store.add_manual_game("Manual Game", context_path="/tmp/game")
        assert manual_id is not None
        self.assertTrue(store.merge_scan([first], scanned_at=300.0))
        manual = store.game(manual_id)
        assert manual is not None
        self.assertTrue(manual.manual)
        self.assertEqual(manual.title, "Manual Game")
        self.assertEqual(manual.context_path, "/tmp/game")

    def test_complete_rescan_marks_absent_auto_entries_without_dropping_links(self) -> None:
        store = GameProfileStore.load(self.path)
        one = GameCandidate("steam:ctx:100", "One", "Steam", "steam", "100", "ctx")
        two = GameCandidate("steam:ctx:200", "Two", "Steam", "steam", "200", "ctx")
        manual = store.add_manual_game("Manual")
        assert manual is not None
        identity = state_identity()
        enrollment = store.create_enrollment(identity)
        assert enrollment is not None
        self.assertTrue(store.merge_scan([one, two]))
        self.assertTrue(store.set_game_links(enrollment, 2, [two.id]))

        self.assertTrue(store.merge_scan([one], complete=False))
        self.assertFalse(store.game(two.id).missing)
        self.assertTrue(store.merge_scan([one]))
        self.assertFalse(store.game(one.id).missing)
        self.assertTrue(store.game(two.id).missing)
        self.assertEqual(store.links(enrollment), {two.id: 2})
        self.assertFalse(store.game(manual).missing)

        # A partial scan leaves an existing marker alone.
        self.assertTrue(store.merge_scan([one], complete=False))
        self.assertTrue(store.game(two.id).missing)
        self.assertTrue(store.merge_scan([one, two]))
        self.assertFalse(store.game(two.id).missing)

    def test_moved_steam_game_keeps_local_edits_links_and_exclusions(self) -> None:
        store = GameProfileStore.load(self.path)
        key = store.create_enrollment(state_identity())
        assert key
        old = GameCandidate("steam:a:100", "One", "Steam", "steam", "100", "a")
        new = GameCandidate("steam:b:100", "One", "Steam", "steam", "100", "b")
        self.assertTrue(store.merge_scan([old], scanned_at=10))
        self.assertTrue(store.edit_game(old.id, title="Mine"))
        self.assertTrue(store.set_game_links(key, 3, [old.id]))
        self.assertTrue(store.merge_scan([new], complete=False))
        self.assertEqual(store.game_count(), 2)
        self.assertTrue(store.merge_scan([new]))
        store = GameProfileStore.load(self.path)
        self.assertEqual(store.game_count(), 1)
        self.assertEqual(store.links(key), {new.id: 3})
        self.assertEqual(store.game(new.id).title, "Mine")
        self.assertEqual(store.game(new.id).added, 10)
        self.assertFalse(store.game(new.id).missing)
        self.assertTrue(store.set_game_links(key, 3, []))
        self.assertTrue(store.set_game_default(key, 2))
        self.assertTrue(store.merge_scan([old]))
        self.assertEqual(store.links(key), {})

    def test_launcher_move_requires_same_store_and_keeps_executable_consent(self) -> None:
        store = GameProfileStore.load(self.path)
        key = store.create_enrollment(state_identity())
        assert key
        def game(root, path, storefront="GOG"):
            return GameCandidate(f"launcher:heroic:{root}:123", "One", "Heroic", "desktop",
                                 "123", root, context_path=path, storefront=storefront)

        old = game("a", "/old/game")
        new = game("b", "/new/game")
        other = game("c", "/games/other", "Epic Games Store")
        self.assertTrue(store.merge_scan([old, other]))
        self.assertTrue(store.set_game_links(key, 2, [old.id]))
        self.assertTrue(store.merge_scan([new, other]))
        self.assertEqual(store.links(key), {old.id: 2})
        self.assertTrue(store.game(old.id).missing)
        self.assertTrue(store.merge_scan([game("b", "/old/game"), other]))
        self.assertEqual(store.links(key), {new.id: 2})
        self.assertEqual(store.game_count(), 2)
        self.assertIsNone(store.game(old.id))

    def test_moved_launcher_game_keeps_a_default_profile_exclusion(self) -> None:
        store = GameProfileStore.load(self.path)
        key = store.create_enrollment(state_identity())
        assert key
        old = GameCandidate(
            "launcher:heroic:oldroot:abc", "Example", "Heroic", "desktop",
            "example-123", "oldroot", context_path="/old/Example.exe",
            storefront="Epic Games Store",
        )
        new = GameCandidate(
            "launcher:heroic:newroot:abc", "Example", "Heroic", "desktop",
            "example-123", "newroot", context_path="/new/Example.exe",
            storefront="Epic Games Store",
        )
        self.assertTrue(store.merge_scan([old], scanned_at=100.0))
        self.assertTrue(store.set_game_default(key, 2))
        self.assertTrue(store.assign_one(key, old.id, 0, inherit=False))
        self.assertTrue(store.merge_scan([new], scanned_at=200.0))
        self.assertEqual(store.game_count(), 1)
        self.assertEqual(store.game_default(key), 2)
        self.assertEqual(store.followers(key), set())
        self.assertEqual(store.links(key), {})
        moved = store.game(new.id)
        assert moved is not None
        self.assertFalse(moved.missing)
        self.assertEqual(moved.context_path, "/new/Example.exe")

    def test_partial_rescan_does_not_default_enroll_a_possible_moved_game(self) -> None:
        store = GameProfileStore.load(self.path)
        key = store.create_enrollment(state_identity())
        assert key
        old = GameCandidate(
            "launcher:heroic:oldroot:abc", "Example", "Heroic", "desktop",
            "example-123", "oldroot", context_path="/old/Example.exe",
            storefront="Epic Games Store",
        )
        new = GameCandidate(
            "launcher:heroic:newroot:abc", "Example", "Heroic", "desktop",
            "example-123", "newroot", context_path="/new/Example.exe",
            storefront="Epic Games Store",
        )
        self.assertTrue(store.merge_scan([old], scanned_at=100.0))
        self.assertTrue(store.set_game_default(key, 2))
        self.assertTrue(store.assign_one(key, old.id, 0, inherit=False))
        self.assertTrue(store.merge_scan([new], scanned_at=150.0, complete=False))
        self.assertEqual(store.followers(key), set())
        self.assertEqual(store.links(key), {})
        self.assertTrue(store.merge_scan([new], scanned_at=200.0))
        self.assertEqual(store.game_count(), 1)
        self.assertEqual(store.followers(key), set())
        self.assertEqual(store.links(key), {})

    def test_two_live_installs_and_conflicting_assignments_stay_separate(self) -> None:
        store = GameProfileStore.load(self.path)
        key = store.create_enrollment(state_identity())
        assert key
        a = GameCandidate("steam:a:100", "One", "Steam", "steam", "100", "a")
        b = GameCandidate("steam:b:100", "One", "Steam", "steam", "100", "b")
        self.assertTrue(store.merge_scan([a, b]))
        self.assertEqual(store.game_count(), 2)
        self.assertTrue(store.set_game_links(key, 2, [a.id]))
        self.assertTrue(store.set_game_links(key, 3, [b.id]))
        self.assertTrue(store.merge_scan([b]))
        self.assertEqual(store.links(key), {a.id: 2, b.id: 3})

    def test_scanned_context_paths_refresh_until_the_user_sets_one(self) -> None:
        store = GameProfileStore.load(self.path)
        old = GameCandidate("desktop:item", "One", "Lutris", "desktop", "item",
                            context_path="/games/old")
        new = GameCandidate("desktop:item", "One", "Lutris", "desktop", "item",
                            context_path="/games/new")
        self.assertTrue(store.merge_scan([old]))
        self.assertTrue(store.merge_scan([new]))
        game = store.game(old.id)
        assert game is not None
        self.assertEqual(game.context_path, "/games/new")
        self.assertFalse(game.context_custom)

        self.assertTrue(store.edit_game(old.id, context_path=""))
        self.assertTrue(store.merge_scan([new]))
        game = store.game(old.id)
        assert game is not None
        self.assertEqual(game.context_path, "")
        self.assertTrue(game.context_custom)

    def test_game_links_move_remove_and_validate(self) -> None:
        store = GameProfileStore.load(self.path)
        identity = state_identity()
        enrollment = store.create_enrollment(identity)
        assert enrollment is not None
        ids = []
        for title in ("One", "Two", "Three"):
            game_id = store.add_manual_game(title)
            assert game_id is not None
            ids.append(game_id)
        self.assertTrue(store.set_game_links(enrollment, 2, [ids[0], ids[1]]))
        self.assertTrue(store.set_game_links(enrollment, 3, [ids[1]]))
        self.assertEqual(store.links(enrollment), {ids[0]: 2, ids[1]: 3})
        self.assertTrue(store.set_game_links(enrollment, 2, [ids[2]]))
        self.assertEqual(store.links(enrollment), {ids[1]: 3, ids[2]: 2})
        self.assertTrue(store.remove_game(ids[1]))
        self.assertEqual(store.links(enrollment), {ids[2]: 2})
        self.assertFalse(store.set_game_links(enrollment, 2, ["missing-game"]))
        self.assertTrue(store.writable)

    def test_invalid_links_disable_loading(self) -> None:
        store = GameProfileStore.load(self.path)
        enrollment = store.create_enrollment(state_identity())
        assert enrollment is not None
        game_id = store.add_manual_game("One")
        assert game_id is not None
        self.assertTrue(store.set_game_links(enrollment, 2, [game_id]))
        document = json.loads(self.path.read_text(encoding="utf-8"))
        document["games"] = {}
        self.path.write_text(json.dumps(document), encoding="utf-8")
        broken = GameProfileStore.load(self.path)
        self.assertFalse(broken.writable)
        self.assertIn("Could not read", broken.error or "")

    def test_automation_target_persists(self) -> None:
        store = GameProfileStore.load(self.path)
        enrollment = store.create_enrollment(state_identity())
        assert enrollment is not None
        self.assertTrue(store.set_automation(enrollment, target=3))
        self.assertEqual(store.automation(enrollment)["target"], 3)
        self.assertFalse(store.automation(enrollment)["enabled"])
        reloaded = GameProfileStore.load(self.path)
        self.assertEqual(reloaded.automation(enrollment)["target"], 3)
        self.assertFalse(reloaded.set_automation(enrollment, target=5))

    def test_effective_target_uses_stored_value_or_avoids_current(self) -> None:
        self.assertEqual(effective_target_slot(3, 1), 3)
        self.assertEqual(effective_target_slot(None, 1), 2)
        self.assertEqual(effective_target_slot(None, 2), 1)
        self.assertEqual(effective_target_slot(None, None), 1)
        self.assertEqual(effective_target_slot(True, 1), 2)
        self.assertEqual(effective_target_slot(5, 2), 1)

    def test_snapshot_capture_is_local_and_validated(self) -> None:
        store = GameProfileStore.load(self.path)
        enrollment = store.create_enrollment(state_identity())
        assert enrollment is not None
        state = state_for()
        self.assertTrue(store.capture_snapshot(enrollment, state, now=100.0))
        first = store.snapshot(enrollment, 2)
        assert first is not None
        self.assertEqual(first["captured_at"], 100.0)
        self.assertEqual(first["profile"], 2)
        self.assertNotIn("battery", first["values"])
        # Re-observing identical values does not rewrite the age.
        self.assertTrue(store.capture_snapshot(enrollment, state, now=200.0))
        self.assertEqual(store.snapshot(enrollment, 2)["captured_at"], 100.0)
        state.dpi = 1600
        self.assertTrue(store.capture_snapshot(enrollment, state, now=300.0))
        self.assertEqual(store.snapshot(enrollment, 2)["captured_at"], 300.0)
        reloaded = GameProfileStore.load(self.path)
        self.assertEqual(reloaded.snapshot(enrollment, 2)["values"]["dpi"], 1600)

    def test_snapshot_is_not_captured_for_telemetry_or_missing_profile(self) -> None:
        store = GameProfileStore.load(self.path)
        enrollment = store.create_enrollment(state_identity())
        assert enrollment is not None
        state = state_for()
        state.telemetry_only = True
        self.assertFalse(store.capture_snapshot(enrollment, state))
        state = state_for()
        state.profile = None
        self.assertFalse(store.capture_snapshot(enrollment, state))
        self.assertIsNone(store.snapshot(enrollment, 2))


def state_identity() -> DeviceIdentity:
    return DeviceIdentity(
        protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
        link="receiver", receiver_pid=2, rf_id="AA BB CC",
    )


class ServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "game-profiles.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def service(self) -> GameProfileService:
        return GameProfileService(GameProfileStore.load(self.path))

    def test_scan_cannot_enable_file_detection_for_existing_link(self):
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        item = GameCandidate("desktop:item", "One", "Lutris", "desktop", "item")
        self.assertTrue(service.merge_scan([item]))
        self.assertTrue(service.assign_game(item.id, 2, service.active_id))
        updated = GameCandidate("desktop:item", "One", "Lutris", "desktop", "item",
                                context_path="/games/new")
        self.assertTrue(service.merge_scan([updated]))
        self.assertFalse(service.game(item.id).context_path)
        self.assertTrue(service.assign_game(item.id, 0, service.active_id))
        self.assertTrue(service.merge_scan([updated]))
        self.assertEqual(service.game(item.id).context_path, "/games/new")

    def test_inline_assignment_preserves_peers_and_rejects_stale_mouse(self):
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        first = service.active_id
        a = service.add_manual_game("One")
        b = service.add_manual_game("Two")
        self.assertTrue(service.assign_game(a, 1, first))
        self.assertTrue(service.assign_game(b, 1, first))
        self.assertTrue(service.assign_game(a, 4, first))
        self.assertEqual(service.links(), {a: 4, b: 1})
        for invalid in (True, -1, 5):
            self.assertFalse(service.assign_game(b, invalid, first))
        self.assertFalse(service.assign_game("unknown", 1, first))
        self.assertTrue(service.assign_game(b, 0, first))
        self.assertEqual(service.links(), {a: 4})
        service.disconnect()
        self.assertFalse(service.assign_game(a, 3, first))
        service.observe(state_for(rf_id="A4 19 7D"), info_for("USB-2"), generation=2)
        self.assertFalse(service.assign_game(a, 3, first))
        self.assertEqual(service.links(), {})
        self.assertEqual(self.service().store.links(first), {a: 4})

    def test_offline_local_links_use_an_explicit_saved_mouse(self):
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        first = service.active_id
        assert first is not None
        game = service.add_manual_game("One")
        self.assertTrue(service.save_names(["Everyday", "", "", ""]) and game)
        service.disconnect()
        self.assertIsNone(service.active_id)
        self.assertFalse(service.assign_game(game, 2, first))
        self.assertTrue(service.assign_game_for(first, game, 2))
        self.assertEqual(service.store.links(first), {game: 2})
        self.assertEqual(service.links(), {})
        self.assertEqual(service.names, default_profile_names())
        self.assertFalse(service.assign_game_for("missing", game, 3))
        self.assertFalse(service.assign_game_for(first, game, 5))

    def test_strong_mouse_is_auto_enrolled_and_names_persist(self) -> None:
        service = self.service()
        callbacks: list[bool] = []
        service.on_change = lambda: callbacks.append(True)
        state = state_for()
        info = info_for("USB-1")
        self.assertTrue(service.observe(state, info, generation=1))
        self.assertEqual(callbacks, [])
        self.assertIsNotNone(service.active_id)
        self.assertIsNotNone(service.view.active_id)
        self.assertTrue(service.view.automatic)
        self.assertTrue(self.path.exists())
        self.assertEqual(service.names, default_profile_names())
        self.assertTrue(service.save_names(["Everyday", "Competitive", "", "Creative"]))
        self.assertEqual(service.names[:2], ("Everyday", "Competitive"))
        self.assertEqual(service.names[2], "Profile 3")
        self.assertTrue(callbacks)
        reloaded = GameProfileService(GameProfileStore.load(self.path))
        self.assertTrue(reloaded.observe(state, info, generation=7))
        self.assertEqual(reloaded.names, service.names)
        self.assertTrue(reloaded.view.automatic)

    def test_firmware_change_does_not_invalidate_local_names(self) -> None:
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        active = service.active_id
        assert active is not None
        self.assertTrue(service.save_names(["Everyday", "Profile 2", "Profile 3", "Profile 4"]))
        changed = state_for()
        changed.firmware = "3.01"
        service.observe(changed, info_for("USB-1"), generation=1)
        self.assertEqual(service.active_id, active)
        self.assertEqual(service.names[0], "Everyday")

    def test_weak_mouse_requires_confirmation_each_connection(self) -> None:
        service = self.service()
        state = state_for(rf_id="")
        info = info_for()
        service.observe(state, info, generation=1)
        self.assertIsNone(service.active_id)
        self.assertTrue(service.view.can_create)
        created = service.create_new()
        self.assertIsNotNone(created)
        self.assertEqual(service.active_id, created)
        self.assertTrue(service.save_names(["Everyday", "Profile 2", "Profile 3", "Profile 4"]))
        service.observe(state, info, generation=2)
        self.assertIsNone(service.active_id)
        self.assertTrue(service.view.candidates)
        self.assertEqual(service.view.candidates[0].id, created)
        self.assertTrue(service.confirm(created or ""))
        self.assertEqual(service.active_id, created)

    def test_ambiguous_strong_mouse_is_not_auto_selected(self) -> None:
        store = GameProfileStore.load(self.path)
        identity = identity_from_device(state_for(), info_for())
        assert identity is not None
        first = store.create_enrollment(identity)
        second = store.create_enrollment(identity)
        assert first is not None and second is not None
        store.set_names(first, ["First", "Profile 2", "Profile 3", "Profile 4"])
        store.set_names(second, ["Second", "Profile 2", "Profile 3", "Profile 4"])
        service = GameProfileService(GameProfileStore.load(self.path))
        service.observe(state_for(), info_for(), generation=3)
        self.assertIsNone(service.active_id)
        self.assertEqual(len(service.view.candidates), 2)
        self.assertTrue(service.confirm(first))
        self.assertEqual(service.active_id, first)

    def test_new_strong_device_without_weak_matches_is_auto_enrolled(self) -> None:
        service = self.service()
        weak_state = state_for(rf_id="")
        service.observe(weak_state, info_for(), generation=1)
        self.assertIsNone(service.active_id)
        service.observe(state_for(rf_id="AA BB CC"), info_for(), generation=1)
        self.assertIsNotNone(service.active_id)
        self.assertTrue(service.view.automatic)
        self.assertEqual(service.names, default_profile_names())

    def test_saving_without_a_selected_identity_fails(self) -> None:
        service = self.service()
        service.observe(state_for(rf_id=""), info_for(), generation=1)
        self.assertFalse(service.save_names(["Everyday", "Profile 2", "Profile 3", "Profile 4"]))
        self.assertIsNotNone(service.view.error)
        self.assertFalse(self.path.exists())

    def test_reload_error_exposes_no_names_and_never_writes(self) -> None:
        self.path.write_text("not json", encoding="utf-8")
        service = self.service()
        service.observe(state_for(), info_for(), generation=1)
        self.assertFalse(service.store.writable)
        self.assertIsNone(service.active_id)
        self.assertIsNotNone(service.view.error)
        self.assertFalse(service.save_names(["A", "B", "C", "D"]))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "not json")

    def test_name_formatting_for_service_uses_space(self) -> None:
        self.assertEqual(profile_choice_label(("Everyday", "Profile 2", "Profile 3", "Profile 4"), 1),
                         "1 · Everyday")

    def test_names_for_device_does_not_create_or_confirm_weak_records(self) -> None:
        store = GameProfileStore.load(self.path)
        state = state_for(rf_id="")
        info = info_for()
        self.assertIsNone(names_for_device(store, state, info))
        self.assertFalse(self.path.exists())
        strong_identity = identity_from_device(state_for(), info)
        assert strong_identity is not None
        store.create_enrollment(strong_identity)
        self.assertEqual(
            names_for_device(store, state_for(), info),
            default_profile_names(),
        )

    def test_service_manages_library_links_target_and_snapshot(self) -> None:
        service = self.service()
        callbacks: list[bool] = []
        service.on_change = lambda: callbacks.append(True)
        service.observe(state_for(), info_for("USB-1"), generation=1)
        self.assertIsNotNone(service.active_id)
        self.assertTrue(
            service.merge_scan(
                [
                    GameCandidate(
                        id="steam:ctx:100",
                        title="Game One",
                        source="Steam",
                        provider="steam",
                        provider_id="100",
                        context="ctx",
                    )
                ],
                scanned_at=50.0,
            )
        )
        manual = service.add_manual_game("Manual", context_path="/tmp/game")
        assert manual is not None
        self.assertEqual({game.id for game in service.games()}, {"steam:ctx:100", manual})
        self.assertTrue(service.set_target_slot(3))
        self.assertEqual(service.target_slot(), 3)
        self.assertTrue(service.set_game_links(3, ["steam:ctx:100"]))
        self.assertEqual(service.links(), {"steam:ctx:100": 3})
        self.assertTrue(service.capture_snapshot(state_for(), now=60.0))
        self.assertIsNotNone(service.snapshot(2))
        self.assertTrue(callbacks)
        self.assertTrue(service.edit_game("steam:ctx:100", title="Custom"))
        self.assertTrue(service.remove_game(manual))
        self.assertEqual(service.links(), {"steam:ctx:100": 3})
        self.assertEqual(service.games()[0].title, "Custom")

    def test_automation_is_off_by_default_and_opt_in_persists(self) -> None:
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        self.assertIsNotNone(service.active_id)
        self.assertFalse(service.automation_enabled())
        self.assertEqual(service.automation()["source"], "gamemode")
        self.assertFalse(service.automation()["enabled"])
        self.assertTrue(service.set_automation_enabled(True))
        self.assertTrue(service.automation_enabled())
        reloaded = GameProfileService(GameProfileStore.load(self.path))
        reloaded.observe(state_for(), info_for("USB-1"), generation=1)
        self.assertTrue(reloaded.automation_enabled())
        self.assertTrue(reloaded.set_automation_enabled(False))
        self.assertFalse(reloaded.automation_enabled())

    def test_persisted_enabled_flag_cannot_bypass_consent(self) -> None:
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        raw = json.loads(self.path.read_text())
        raw["enrollments"][service.active_id]["detection"] = {"enabled": True}
        self.path.write_text(json.dumps(raw))
        reloaded = self.service()
        reloaded.observe(state_for(), info_for("USB-1"), generation=1)
        self.assertFalse(reloaded.detection_enabled())
        self.assertTrue(reloaded.store.writable)

    def test_detection_requires_consent_and_persists(self) -> None:
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        self.assertIsNotNone(service.active_id)
        self.assertFalse(service.detection_enabled())
        self.assertFalse(service.detection_consent())
        self.assertFalse(service.set_detection_enabled(True))
        self.assertFalse(service.detection_enabled())
        self.assertTrue(service.set_detection_enabled(True, consent=True))
        self.assertTrue(service.detection_enabled())
        self.assertTrue(service.detection_consent())
        reloaded = GameProfileService(GameProfileStore.load(self.path))
        reloaded.observe(state_for(), info_for("USB-1"), generation=1)
        self.assertTrue(reloaded.detection_enabled())
        self.assertTrue(reloaded.detection_consent())
        self.assertTrue(reloaded.set_detection_enabled(False))
        self.assertFalse(reloaded.detection_enabled())
        self.assertTrue(reloaded.detection_consent())
        self.assertTrue(reloaded.set_detection_enabled(True))
        self.assertTrue(reloaded.detection_enabled())

    def test_old_steam_consent_never_grants_file_or_switch_permission(self):
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        game = service.add_manual_game("Test", context_path="/game")
        self.assertTrue(service.set_game_links(3, [game]))
        self.assertTrue(service.set_detection_enabled(True, consent=True))
        self.assertEqual(service.launch_mode(), 1)
        self.assertEqual(service.detection_links()[0][0], "manual")
        self.assertFalse(service.store.detection(service.active_id).get("hints", False))
        self.assertFalse(service.set_launch_mode(2))
        self.assertTrue(service.set_launch_mode(1, consent=True))
        self.assertEqual(service.detection_links()[0][:2], ("file", "file:/game"))
        self.assertTrue(service.store.detection(service.active_id)["hints"])
        self.assertFalse(service.set_launch_mode(2))
        self.assertTrue(service.set_launch_mode(2, consent=True))
        self.assertFalse(service.set_automation_enabled(True))
        reloaded = GameProfileService(GameProfileStore.load(self.path))
        reloaded.observe(state_for(), info_for("USB-1"), generation=1)
        self.assertEqual(reloaded.launch_mode(), 2)
        self.assertTrue(reloaded.set_launch_mode(0))
        self.assertFalse(reloaded.detection_enabled())
        self.assertTrue(reloaded.store.detection(reloaded.active_id)["asked"])

    def test_detection_links_include_the_linked_title_and_target(self) -> None:
        service = self.service()
        service.observe(state_for(), info_for("USB-1"), generation=1)
        self.assertTrue(
            service.merge_scan(
                [
                    GameCandidate(
                        id="steam:ctx:730",
                        title="Counter-Strike 2",
                        source="Steam",
                        provider="steam",
                        provider_id="730",
                        context="ctx",
                    )
                ]
            )
        )
        manual = service.add_manual_game("Manual")
        assert manual is not None
        self.assertTrue(service.set_game_links(2, ["steam:ctx:730", manual]))
        self.assertEqual(
            service.detection_links(),
            (
                ("steam", "730", "Counter-Strike 2", 2),
                ("manual", manual.split(":")[-1], "Manual", 2),
            ),
        )


class CopyOnWriteCommitTests(unittest.TestCase):
    """The commit path reuses validated records copy-on-write.

    These tests pin the invariants that make that safe: a failed or rejected
    commit leaves games, links, snapshots and revisions exactly as before,
    and untouched library data is never rewritten by unrelated edits.
    """

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "game-profiles.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _seed(self) -> tuple[GameProfileStore, str, GameCandidate, GameCandidate]:
        store = GameProfileStore.load(self.path)
        enrollment = store.create_enrollment(state_identity())
        assert enrollment is not None
        one = GameCandidate("steam:ctx:100", "One", "Steam", "steam", "100", "ctx")
        two = GameCandidate("steam:ctx:200", "Two", "Steam", "steam", "200", "ctx",
                            context_path="/games/two")
        self.assertTrue(store.merge_scan([one, two], scanned_at=100.0), store.error)
        return store, enrollment, one, two

    def test_failed_write_rolls_back_games_links_and_revision(self) -> None:
        store, enrollment, one, two = self._seed()
        before_bytes = self.path.read_bytes()
        before_doc = store.data
        revision = store.library_revision
        with mock.patch(
            "atk_control.game_profiles._atomic_write_json",
            side_effect=OSError("disk full"),
        ):
            self.assertFalse(store.merge_scan(
                [one, GameCandidate(two.id, "Changed", "Steam", "steam", "200", "ctx")],
                scanned_at=200.0,
            ))
        self.assertEqual(self.path.read_bytes(), before_bytes)
        self.assertEqual(store.library_revision, revision)
        self.assertEqual(store.data, before_doc)
        self.assertEqual(store.game(two.id).title, "Two")
        with mock.patch(
            "atk_control.game_profiles._atomic_write_json",
            side_effect=OSError("disk full"),
        ):
            self.assertFalse(store.edit_game(one.id, title="Nope"))
        self.assertEqual(store.game(one.id).title, "One")
        with mock.patch(
            "atk_control.game_profiles._atomic_write_json",
            side_effect=OSError("disk full"),
        ):
            self.assertFalse(store.set_game_links(enrollment, 2, [one.id]))
        self.assertEqual(store.links(enrollment), {})
        self.assertEqual(store.data, before_doc)

    def test_rejected_candidate_keeps_the_whole_batch_out(self) -> None:
        store, enrollment, one, two = self._seed()
        before_bytes = self.path.read_bytes()
        revision = store.library_revision
        self.assertFalse(store.merge_scan(
            [one,
             GameCandidate("steam:ctx:300", "Three", "Steam", "steam", "300", "ctx"),
             GameCandidate("steam:ctx:400", "Four", "Steam", "nope", "400", "ctx")],
            scanned_at=200.0,
        ))
        self.assertIn("invalid data", store.error or "")
        self.assertEqual(self.path.read_bytes(), before_bytes)
        self.assertEqual(store.library_revision, revision)
        self.assertIsNone(store.game("steam:ctx:300"))
        self.assertIsNone(store.game("steam:ctx:400"))

    def test_unchanged_rescan_keeps_revision_and_values(self) -> None:
        store, enrollment, one, two = self._seed()
        self.assertTrue(store.set_game_links(enrollment, 2, [two.id]))
        revision = store.library_revision
        for scanned_at in (200.0, 300.0):
            self.assertTrue(store.merge_scan([one, two], scanned_at=scanned_at))
            self.assertEqual(store.library_revision, revision)
        self.assertFalse(store.game(one.id).missing)
        self.assertFalse(store.game(two.id).missing)
        self.assertEqual(store.game(two.id).context_path, "/games/two")
        self.assertEqual(store.links(enrollment), {two.id: 2})

    def test_single_changed_item_bumps_revision_exactly_once(self) -> None:
        store, enrollment, one, two = self._seed()
        revision = store.library_revision
        renamed = GameCandidate(one.id, "One Renamed", "Steam", "steam", "100", "ctx")
        self.assertTrue(store.merge_scan([renamed, two], scanned_at=200.0))
        self.assertEqual(store.library_revision, revision + 1)
        self.assertEqual(store.game(one.id).title, "One Renamed")
        self.assertEqual(store.game(two.id).title, "Two")

    def test_non_library_edits_never_bump_the_library_revision(self) -> None:
        store, enrollment, one, two = self._seed()
        revision = store.library_revision
        self.assertTrue(store.set_game_links(enrollment, 2, [one.id]))
        self.assertEqual(store.library_revision, revision)
        self.assertTrue(store.set_automation(enrollment, target=3))
        self.assertEqual(store.library_revision, revision)
        self.assertTrue(store.capture_snapshot(enrollment, state_for(), now=150.0))
        self.assertEqual(store.library_revision, revision)
        self.assertTrue(store.set_names(enrollment, ["A", "B", "C", "D"]))
        self.assertEqual(store.library_revision, revision)
        self.assertTrue(store.edit_game(one.id, title="Custom"))
        self.assertEqual(store.library_revision, revision + 1)
        manual = store.add_manual_game("Manual")
        self.assertEqual(store.library_revision, revision + 2)
        self.assertTrue(store.remove_game(manual))
        self.assertEqual(store.library_revision, revision + 3)

    def test_context_refresh_respects_links_from_every_enrollment(self) -> None:
        store = GameProfileStore.load(self.path)
        first = store.create_enrollment(state_identity())
        assert first is not None
        second = store.create_enrollment(DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="DD EE FF",
        ))
        assert second is not None
        item = GameCandidate("desktop:item", "One", "Lutris", "desktop", "item",
                             context_path="/games/old")
        self.assertTrue(store.merge_scan([item], scanned_at=100.0, complete=False))
        self.assertTrue(store.set_game_links(second, 3, [item.id]))
        newer = GameCandidate("desktop:item", "One", "Lutris", "desktop", "item",
                              context_path="/games/new")
        self.assertTrue(store.merge_scan([newer], scanned_at=200.0, complete=False))
        self.assertEqual(store.game(item.id).context_path, "/games/old")
        self.assertTrue(store.set_game_links(second, 3, []))
        self.assertTrue(store.merge_scan([newer], scanned_at=300.0, complete=False))
        self.assertEqual(store.game(item.id).context_path, "/games/new")

    def test_removal_drops_links_of_every_enrollment(self) -> None:
        store = GameProfileStore.load(self.path)
        first = store.create_enrollment(state_identity())
        assert first is not None
        second = store.create_enrollment(DeviceIdentity(
            protocol="v1", vendor_id=1, product_id=2, cid=3, mid=4,
            link="receiver", receiver_pid=2, rf_id="DD EE FF",
        ))
        assert second is not None
        item = GameCandidate("steam:ctx:100", "One", "Steam", "steam", "100", "ctx")
        self.assertTrue(store.merge_scan([item], scanned_at=100.0, complete=False))
        self.assertTrue(store.set_game_links(first, 2, [item.id]))
        self.assertTrue(store.set_game_links(second, 4, [item.id]))
        self.assertTrue(store.remove_game(item.id))
        self.assertEqual(store.links(first), {})
        self.assertEqual(store.links(second), {})
        self.assertTrue(store.merge_scan([item], scanned_at=200.0, complete=False))
        self.assertEqual(store.links(first), {})
        self.assertEqual(store.links(second), {})

    def test_returned_records_and_snapshots_are_copies(self) -> None:
        store, enrollment, one, two = self._seed()
        themed = GameCandidate(one.id, "One", "Steam", "steam", "100", "ctx",
                               icon={"kind": "theme", "value": "steam_icon"})
        self.assertTrue(store.merge_scan([themed], scanned_at=200.0, complete=False))
        record = store.game(one.id)
        assert record is not None and record.icon is not None
        record.icon["value"] = "mutated"
        self.assertEqual(store.game(one.id).icon, {"kind": "theme", "value": "steam_icon"})
        snapshot = store.snapshot(enrollment, 2)
        self.assertIsNone(snapshot)
        self.assertTrue(store.capture_snapshot(enrollment, state_for(), now=150.0))
        snapshot = store.snapshot(enrollment, 2)
        assert snapshot is not None
        snapshot["values"]["dpi"] = 1
        self.assertEqual(store.snapshot(enrollment, 2)["values"]["dpi"], 800)


class StoreSizeBoundaryTests(unittest.TestCase):
    """The persisted byte bound can bind before the game-count bound.

    Records with context paths need roughly 470 bytes each, so a mixed
    20 000-game library exceeds MAX_STORE_BYTES even though it is below
    MAX_GAMES.  That rejection must name its cause, leave the previous
    library untouched and stay loadable.
    """

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "game-profiles.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _candidates(self, count: int) -> list[GameCandidate]:
        return [
            GameCandidate(
                f"steam:ctx:{index}",
                f"Scan Game {index}",
                "Steam",
                "steam",
                str(100000 + index),
                "ctx",
                context_path=f"/games/scan/game-{index}.exe",
            )
            for index in range(count)
        ]

    def test_oversized_library_reports_size_not_generic_failure(self) -> None:
        from atk_control.game_profiles import MAX_GAMES

        store = GameProfileStore.load(self.path)
        enrollment = store.create_enrollment(state_identity())
        assert enrollment is not None
        small = self._candidates(10)
        self.assertTrue(store.merge_scan(small, scanned_at=100.0), store.error)
        before = store.data
        revision = store.library_revision

        # A library that is legal by game count but too large to persist.
        games = self._candidates(MAX_GAMES)
        self.assertGreater(len(games), len(small))
        self.assertFalse(store.merge_scan(games, scanned_at=200.0))
        self.assertEqual(
            store.error, "The local profile file is too large for this game library."
        )
        # The previous library is untouched and still loads from disk.
        self.assertEqual(store.data, before)
        self.assertEqual(store.library_revision, revision)
        reloaded = GameProfileStore.load(self.path)
        self.assertIsNone(reloaded.error)
        self.assertEqual(reloaded.game_count(), 10)

    def test_size_bound_is_reproducible_for_context_path_records(self) -> None:
        # Pin the measured boundary: mixed records with context paths stay
        # under the byte bound at 10 000 games but exceed it at 20 000.
        from atk_control.game_profiles import MAX_STORE_BYTES

        for count, expected_saved in ((10_000, True), (20_000, False)):
            with tempfile.TemporaryDirectory() as work:
                path = Path(work) / "game-profiles.json"
                store = GameProfileStore.load(path)
                store.create_enrollment(state_identity())
                saved = store.merge_scan(self._candidates(count), scanned_at=100.0)
                self.assertEqual(saved, expected_saved, store.error)
                if saved:
                    self.assertLess(path.stat().st_size, MAX_STORE_BYTES)
                else:
                    self.assertEqual(
                        store.error,
                        "The local profile file is too large for this game library.",
                    )


if __name__ == "__main__":
    unittest.main()
