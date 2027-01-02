"""Offline integration tests, including the write boundary on both transports."""

import contextlib
import io
import json
import unittest
from unittest.mock import Mock, patch

from test_controller import FakeTransport, _FakeV2Transport

from atk_control import capabilities, cli, controller, devices, diagnostics, protocol
from atk_control.hub_data import HUB, V1_ANGLE_MINIMUM, V1_XY_DPI_SENSORS
from atk_control.protocol import DeviceInfo, ProtocolError, pack_pair
from atk_control.state import MouseState


def session(family="v1", identity=None):
    v2 = family == "v2"
    info = DeviceInfo("/fake", 0x373B, 0x11DC if v2 else 0x1040, "ATK dongle", protocol=family)
    ctl = controller.controller_for(info)
    ctl.transport = _FakeV2Transport() if v2 else FakeTransport()
    if identity:
        ctl.transport.read_identity = Mock(return_value=identity)
    return ctl


class IdentityTests(unittest.TestCase):
    def test_all_vendor_only_identities_are_locked(self):
        extra = 0
        for (family, cid, mid), (name, sensor, _) in HUB.items():
            with self.subTest(family=family, cid=cid, mid=mid):
                self.assertNotEqual(name, "Mouse")
                ctl = session(family, (cid, mid))
                table = (devices.V2_MODEL_BY_CIDMID if family == "v2"
                         else devices.MODEL_BY_CIDMID)
                local = table.get((cid, mid))
                if local and local.usb_ids:
                    ctl.info.product_id = local.usb_ids[0][1]
                state = ctl.read_full()
                if ctl.model:
                    self.assertEqual(state.support, ctl.model.support)
                    self.assertEqual(state.read_only, ctl.model.read_only)
                    continue
                extra += 1
                self.assertEqual((state.model_name, state.sensor), (name, sensor))
                self.assertEqual(state.support, devices.SUPPORT_RECOGNISED)
                self.assertTrue(state.telemetry_only and state.read_only)
                self.assertNotIn("writable", state.feature_access.values())
                self.assertFalse(state.stages or ctl.caps.dpi_options)
                ctl.transport = Mock()
                for method in controller._WRITE_METHODS:
                    with self.assertRaises(ProtocolError):
                        getattr(ctl, method)()
                self.assertFalse(ctl.transport.mock_calls)
        self.assertEqual(extra, 162)

    def test_f1_ultimate_8k_verified_writes(self):
        ctl = session("v1", (2, 42))
        ctl.info.product_id = 0x1031
        ctl.transport.read_firmware = Mock(return_value="3.01")
        ctl.transport.mem[2:6] = pack_pair(2) + pack_pair(1)
        for offset, dpi in ((12, 800), (16, 1600)):
            ctl.transport.mem[offset:offset + 4] = protocol.pack_dpi_stage(dpi, dpi, "ultra")
        ctl.transport.read_far_distance = Mock(return_value=(False, 10))
        ctl.read_full()
        ctl.probe_features()
        state = ctl.state
        self.assertEqual(state.support, devices.SUPPORT_VERIFIED)
        self.assertEqual(state.stages, [(800, 800), (1600, 1600)])
        self.assertEqual(len(state.buttons), 5)
        for feature in ("sensor_max", "buttons", "xy_dpi", "polling", "ultra_long_range"):
            self.assertEqual(state.feature_access[feature], "writable", feature)
        for feature in ("lighting", "stage_colors"):
            self.assertNotEqual(state.feature_access[feature], "writable")
        self.assertEqual(ctl.set_stage_dpi(1, 1600, 1500), (1600, 1500))
        self.assertEqual(ctl.read_full().stages[1], (1600, 1500))
        self.assertEqual(ctl.set_sensor_mode(2), 2)
        self.assertEqual(ctl.set_button_action(4, "back"), "Back")
        self.assertTrue(session("v2", (2, 42)).read_full().read_only)

    def test_f1_ultimate_20_inspects_only_valid_compx_settings(self):
        ctl = session("v1", (1, 8))
        ctl.transport.mem[12:16] = protocol.pack_dpi_stage(400, 400, "ultra")
        state = ctl.read_full()
        self.assertEqual(state.model_name, "ATK F1 Ultimate 2.0")
        self.assertEqual(state.stages[0], (400, 400))
        self.assertFalse(state.telemetry_only)
        self.assertTrue(state.read_only)
        self.assertNotIn("writable", state.feature_access.values())
        with self.assertRaises(ProtocolError):
            ctl.set_lift_off_code(4)
        self.assertFalse(ctl.transport.writes)
        ctl.transport.mem[15] ^= 1
        state = ctl.read_full()
        self.assertTrue(state.telemetry_only)
        self.assertEqual(state.battery, 76)
        self.assertFalse(state.stages)
        other = session("v2", (1, 8)).read_full()
        self.assertTrue(other.telemetry_only)
        self.assertIn("ZERO", other.model_name)

    def test_a9_mini_plus_reads_master_rows_only_on_compx_1_52(self):
        ctl = session("v1", (1, 52))
        mem = ctl.transport.mem
        for index, dpi in enumerate((400, 800, 1600, 3200)):
            data = (dpi - 1).to_bytes(2, "little") * 2 + b"\x00"
            addr = 0x1B00 + index * 6
            mem[addr:addr + 6] = data + bytes([(0x55 - sum(data)) & 255])
        state = ctl.read_full()
        self.assertEqual(state.model_name, "ATK A9 Mini+")
        self.assertTrue(state.read_only)
        self.assertFalse(state.telemetry_only)
        self.assertEqual(state.stages, [(400, 400), (800, 800), (1600, 1600), (3200, 3200)])
        self.assertEqual(state.dpi, 1600)
        self.assertNotIn("writable", state.feature_access.values())
        with self.assertRaises(ProtocolError):
            ctl.set_stage_dpi(0, 800)
        self.assertFalse(ctl.transport.writes)
        mem[0x1B05] ^= 1
        state = ctl.read_full()
        self.assertTrue(state.telemetry_only)
        self.assertFalse(state.stages)
        self.assertEqual(state.battery, 76)
        self.assertTrue(session("v1", (1, 31)).read_full().telemetry_only)

    def test_duplicate_ids_are_family_specific(self):
        self.assertNotEqual(session("v1", (2, 8)).read_full().model_name,
                            session("v2", (2, 8)).read_full().model_name)
        self.assertEqual(session("v2", (2, 9)).read_full().model_name, "VXE R1 S NK")
        self.assertEqual(session("v1", (1, 86)).read_full().support, "unknown")

    def test_partial_identity_and_usb_fallback_never_grant_permission(self):
        for identity in ((None, None), (2, None), (9, 99)):
            ctl = session("v1", identity)
            ctl.info.product_id = 0x104B
            ctl.info.product_name = "MAD R +"
            state = ctl.read_full()
            self.assertTrue(state.read_only)
            with self.assertRaises(ProtocolError):
                ctl.set_polling(500)
            self.assertFalse(ctl.transport.writes)

    def test_unrelated_vid_cannot_grant_permission(self):
        ctl = session()
        ctl.info.vendor_id = 0xFFFF
        self.assertTrue(ctl.read_full().read_only)

    def test_every_public_mutator_is_guarded(self):
        for family in ("v1", "v2"):
            ctl = session(family)
            methods = {name for name in dir(ctl)
                       if name.startswith(("set_", "reset_", "commit_", "add_", "remove_"))}
            self.assertEqual(methods, set(capabilities.WRITE_FEATURE))
            state = ctl.read_full()
            state.feature_access = {}
            ctl.transport = Mock()
            for method in methods:
                with self.assertRaises(ProtocolError):
                    getattr(ctl, method)()
            self.assertFalse(ctl.transport.mock_calls)

    def test_repaired_receiver_stops_a_queued_write(self):
        for family in ("v1", "v2"):
            ctl = session(family)
            ctl.read_full()
            ctl.transport = Mock()
            ctl.transport.read_identity.return_value = (9, 99)
            with self.assertRaisesRegex(ProtocolError, "Paired mouse changed"):
                ctl.set_polling(500)
            self.assertFalse(ctl.state.can_write("polling"))
            self.assertEqual(len(ctl.transport.mock_calls), 1)

    def test_lost_identity_revokes_cached_permissions(self):
        for family in ("v1", "v2"):
            ctl = session(family)
            ctl.read_full()
            ctl.transport.read_identity = Mock(side_effect=ProtocolError("asleep"))
            with self.assertRaises(ProtocolError):
                ctl.read_full()
            with self.assertRaises(ProtocolError):
                ctl.set_polling(500)


class CompxTests(unittest.TestCase):
    def test_firmware_minimum_and_unknown_version(self):
        self.assertEqual(V1_ANGLE_MINIMUM[2, 83], (1, 30))
        for version, allowed in (("1.24", False), ("2.99", False), ("3.00", True),
                                 ("10.00", True), ("", False), ("3.ff", False)):
            ctl = session()
            ctl.transport.read_firmware = Mock(return_value=version)
            state = ctl.read_full()
            self.assertEqual(state.can_write("angle"), allowed)
            if not allowed:
                with self.assertRaises(ProtocolError):
                    ctl.set_angle(5, True)
                self.assertFalse(ctl.transport.writes)

    def test_firmware_gated_wheel(self):
        for mid in (134, 135):
            for version, delay in (("0.99", None), ("1.00", 100), ("", None)):
                ctl = session("v1", (2, mid))
                ctl.transport.read_firmware = Mock(return_value=version)
                ctl.transport.mem[6:8] = pack_pair(10)
                self.assertEqual(ctl.read_full().wheel_guard_ms, delay)

    def test_catalog_identity_survives_missing_settings(self):
        ctl = session("v1", (1, 63))
        ctl.transport.read_eeprom = Mock(side_effect=ProtocolError("no row"))
        state = ctl.read_full()
        self.assertEqual(state.support, "recognised")
        self.assertTrue(state.read_only)
        self.assertIsNone(state.fast_trigger)
        self.assertEqual(ctl.transport.read_eeprom.call_count, 1)

    def test_fast_trigger_and_toggle_are_independent(self):
        ctl = session("v1", (1, 63))
        for value in (0, 1, 2, 3, 128, 129, 130, 131):
            ctl.transport.mem[8:10] = pack_pair(value)
            state = ctl.read_full()
            self.assertEqual(state.fast_trigger, (bool(value & 1), bool(value & 2)))
            self.assertEqual(state.dpi_toggle_enabled, bool(value & 128))
            self.assertEqual(state.feature_access["fast_trigger"], "read-only")
        ctl.transport.mem[9] ^= 1
        self.assertIsNone(ctl.read_live().fast_trigger)
        self.assertFalse(ctl.transport.writes)

    def test_invalid_optional_pair_locks_just_that_control(self):
        ctl = session()
        ctl.transport.mem[protocol.ADDR_ADVANCED + 3] ^= 1
        state = ctl.read_full()
        self.assertTrue(state.can_write("debounce"))
        with self.assertRaises(ProtocolError):
            ctl.set_motion_sync(True)
        self.assertFalse(ctl.transport.writes)

    def test_live_bad_system_checksum_locks_dpi_and_rate(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.mem[1] ^= 1
        ctl.transport.mem[3] ^= 1
        state = ctl.read_live()
        self.assertFalse(state.can_write("polling") or state.dpi_writable)
        with self.assertRaises(ProtocolError):
            ctl.set_active_stage(0)
        self.assertFalse(ctl.transport.writes)

    def test_mad_sensor_sleep_zero_is_checked(self):
        ctl = session()
        addr = protocol.ADDR_SENSOR_MODE
        ctl.transport.mem[addr:addr + 6] = bytes.fromhex("00 55 00 55 01 54")
        self.assertEqual(ctl.read_full().sensor_mode, 1)
        ctl.transport.mem[addr + 3] ^= 1
        with self.assertRaises(ProtocolError):
            ctl.set_sensor_mode(0)
        self.assertFalse(ctl.transport.writes)
        self.assertFalse(ctl.read_full().supports_performance_mode)

    def test_vendor_bottom_exclusion_preserves_other_buttons(self):
        ctl = session("v1", (1, 62))
        state = ctl.read_full()
        self.assertTrue(state.can_write("buttons"))
        self.assertEqual(len(state.buttons), 5)
        with self.assertRaises(ProtocolError):
            ctl.set_button_action(5, "back")
        self.assertFalse(ctl.transport.writes)

    def test_compx_sensor_list_controls_split_axis_dpi(self):
        self.assertEqual(
            V1_XY_DPI_SENSORS,
            frozenset({"PAW3395", "PAW3395Ultra", "PAW3950", "PAW3950DM",
                       "PAW3950Ultra", "PAW3955MASTER"}),
        )
        for identity, allowed in (((2, 54), True), ((1, 62), True),
                                  ((2, 31), False), ((2, 32), False), ((2, 67), False)):
            with self.subTest(identity=identity):
                ctl = session("v1", identity)
                state = ctl.read_full()
                self.assertEqual(state.can_write("xy_dpi"), allowed)
                if not allowed:
                    with self.assertRaisesRegex(ProtocolError, "Separate X/Y DPI"):
                        ctl.set_stage_dpi(0, 800, 1600)
                self.assertFalse(ctl.transport.writes)


class GuardBudgetTests(unittest.TestCase):
    def test_performance_mode_does_not_repeat_the_outer_target_check(self) -> None:
        for family, bank in (("v1", "read_profile"), ("v2", "read_config")):
            with self.subTest(family=family):
                ctl = session(family)
                ctl.read_full()
                t = ctl.transport
                with patch.object(t, "read_identity", wraps=t.read_identity) as identity, \
                        patch.object(t, bank, wraps=getattr(t, bank)) as bank_read:
                    self.assertTrue(ctl.set_performance_mode(True))
                self.assertEqual(identity.call_count, 5 if family == "v1" else 3)
                self.assertEqual(bank_read.call_count, 3 if family == "v1" else 2)


class BitmouseTests(unittest.TestCase):
    def test_identity_requires_full_width_mid_and_zero_operation(self):
        transport = protocol.V2Transport("/fake")
        transport._command = Mock(return_value=bytes.fromhex("00 02 01 01 00 00"))
        self.assertEqual(transport.read_identity(), (2, 257))
        for payload in (b"\0\2", b"\0\2\1", b"\0\2\1\0", b"\0\2\1\0\0",
                        bytes.fromhex("01 02 01 00 00 00"),
                        bytes.fromhex("01 02 01")):
            transport._command.return_value = payload
            with self.assertRaises(ProtocolError):
                transport.read_identity()

    def test_probe_skips_wrong_target_status_and_length(self):
        transport = protocol.V2Transport("/fake", wireless=True)
        transport.drain = Mock()
        transport._write_report = Mock()
        transport._read_report = Mock(side_effect=[bytes.fromhex(raw) for raw in (
            "08 72 00 03 00 b1 01 ff", "08 72 01 03 01 b1 01 ff",
            "08 72 00 03 01 b1 02 ff", "08 72 00 03 01 b1 01 82")])
        self.assertEqual(transport.read_features(), protocol.feature_bits(0x82))
        transport._write_report.assert_called_once_with(
            protocol.build_v2_frame(0xB1, 3, 1, target=1))

    def test_probe_is_opt_in_and_never_grants_writes(self):
        ctl = session("v2")
        ctl.transport.read_features = Mock(return_value=protocol.feature_bits(255))
        state = ctl.read_full()
        ctl.transport.read_features.assert_not_called()
        previous = state.feature_access.copy()
        ctl.probe_features()
        self.assertIs(state.dpi_toggle_enabled, False)
        self.assertEqual(state.feature_access, {**previous, "dpi_toggle": "read-only"})
        ctl.transport.read_features.side_effect = ProtocolError("timeout")
        with self.assertRaises(ProtocolError):
            ctl.probe_features()
        self.assertFalse(state.advertised)
        self.assertIsNone(state.dpi_toggle_enabled)

    def test_vendor_only_identity_never_uses_settings_or_probe(self):
        ctl = session("v2", (2, 31))
        ctl.transport.read_features = Mock()
        ctl.transport.read_config = Mock()
        ctl.read_full()
        ctl.read_live()
        with self.assertRaises(ProtocolError):
            ctl.probe_features()
        ctl.transport.read_config.assert_not_called()
        ctl.transport.read_features.assert_not_called()

    def test_invalid_replies_never_enable_controls(self):
        ctl = session("v2")
        ctl.transport.read_config = Mock(return_value=bytes(12))
        ctl.transport.read_dpi = Mock(return_value=bytes([0, 4]) + bytes(8))
        ctl.transport.sensor = 255
        ctl.transport.light = bytes([255, 0, 0])
        state = ctl.read_full()
        for key in ("dpi", "lighting", "sensor_mode", "polling", "debounce", "profile"):
            self.assertFalse(state.can_write(key), key)

    def test_config_timeout_revokes_permissions_and_can_recover(self):
        ctl = session("v2")
        ctl.read_full()
        with patch.object(ctl.transport, "read_config", side_effect=ProtocolError("timeout")):
            self.assertFalse(ctl.read_live().can_write("polling"))
        self.assertTrue(ctl.read_live().can_write("polling"))

    def test_axis_and_debounce_restrictions(self):
        ctl = session("v2", (2, 22))
        state = ctl.read_full()
        self.assertTrue(state.dpi_writable)
        self.assertNotIn(0, ctl.caps.debounce_options)
        ctl.transport.set_dpi = Mock()
        with self.assertRaises(ProtocolError):
            ctl.set_stage_dpi(0, 800, 1600)
        ctl.transport.set_dpi.assert_not_called()


class UltraLongRangeTests(unittest.TestCase):
    @staticmethod
    def _range_state(model, protocol, vendor_flags=None):
        return MouseState(
            protocol=protocol,
            cid=model.cid if model else 1,
            mid=model.mid if model else 1,
            vendor_id=0x373B,
            vendor_flags=dict(vendor_flags or {}),
        )

    def test_local_v1_feature_map_is_data_driven(self):
        allowed = []
        excluded = []
        for model in devices.MODELS + devices.EXPERIMENTAL_MODELS:
            with self.subTest(cid=model.cid, mid=model.mid):
                hub = HUB[("v1", model.cid, model.mid)]
                state = self._range_state(model, "v1")
                available, _reason = capabilities.ultra_long_range_availability(state, model)
                expected = hub[2].get("FarDistance") is not False
                self.assertEqual(available, expected)
                (allowed if available else excluded).append((model.cid, model.mid))
        self.assertEqual(len(allowed), 47)
        self.assertEqual(set(excluded), {(2, 67), (2, 72), (2, 73), (2, 77), (2, 83)})
        self.assertIn((2, 54), allowed)
        self.assertIn((1, 3), allowed)
        self.assertIn((2, 8), allowed)

    def test_v2_profiles_are_all_explicitly_excluded(self):
        for model in devices.V2_MODELS:
            with self.subTest(cid=model.cid, mid=model.mid):
                hub = HUB[("v2", model.cid, model.mid)]
                state = self._range_state(model, "v2")
                available, reason = capabilities.ultra_long_range_availability(state, model)
                self.assertFalse(available)
                if hub[2].get("FarDistance") is False:
                    self.assertIn("HUB excludes", reason)
                else:
                    self.assertIn("not been independently verified", reason)

    def test_protocol_collision_and_label_only_rows_do_not_grant_access(self):
        v1_model = devices.MODEL_BY_CIDMID[(2, 8)]
        v2_model = devices.V2_MODEL_BY_CIDMID[(2, 8)]
        v1_state = self._range_state(v1_model, "v1")
        v2_state = self._range_state(v2_model, "v2")
        self.assertTrue(capabilities.ultra_long_range_availability(v1_state, v1_model)[0])
        self.assertFalse(capabilities.ultra_long_range_availability(v2_state, v2_model)[0])

        label_only = MouseState(
            protocol="v1", cid=1, mid=21, vendor_id=0x373B,
            vendor_flags=dict(HUB[("v1", 1, 21)][2]),
        )
        available, reason = capabilities.ultra_long_range_availability(label_only, None)
        self.assertFalse(available)
        self.assertIn("local model profile", reason)

        anonymous_v2 = MouseState(
            protocol="v2", cid=2, mid=37, vendor_id=0x373B,
            vendor_flags={"FarDistance": True},
        )
        available, reason = capabilities.ultra_long_range_availability(anonymous_v2, None)
        self.assertFalse(available)
        self.assertIn("no matching HUB identity", reason)

    def test_range_is_not_probed_during_full_refresh(self):
        ctl = session()
        state = ctl.read_full()
        self.assertEqual(state.feature_access["ultra_long_range"], "unavailable")
        self.assertEqual(state.feature_reasons["ultra_long_range"], "not probed yet")
        self.assertEqual(ctl.transport.far_distance_reads, 0)
        self.assertFalse(ctl.transport.writes)

    def test_full_refresh_preserves_a_same_target_observation(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.ultra_long_range = True
        ctl.probe_features()
        reads = ctl.transport.far_distance_reads
        state = ctl.read_full()
        self.assertTrue(state.ultra_long_range)
        self.assertTrue(state.ultra_long_range_checked)
        self.assertEqual(state.ultra_long_range_reply_length, 1)
        self.assertEqual(state.feature_access["ultra_long_range"], "writable")
        self.assertEqual(ctl.transport.far_distance_reads, reads)

    def test_full_refresh_clears_the_observation_on_identity_change(self):
        ctl = session()
        ctl.read_full()
        ctl.probe_features()
        ctl.transport.read_identity = Mock(return_value=(2, 36))
        state = ctl.read_full()
        self.assertIsNone(state.ultra_long_range)
        self.assertFalse(state.ultra_long_range_checked)

    def test_full_refresh_clears_the_observation_on_pairing_change(self):
        ctl = session()
        before = ctl.read_full()
        ctl.transport.ultra_long_range = True
        ctl.probe_features()
        ctl.transport.receiver_online = Mock(return_value={
            "online": True, "status": 1, "rf_id": "DD EE FF",
        })
        state = ctl.read_full()
        self.assertNotEqual(state.rf_id, before.rf_id)
        self.assertIsNone(state.ultra_long_range)
        self.assertFalse(state.ultra_long_range_checked)
        self.assertEqual(state.feature_access["ultra_long_range"], "unavailable")

    def test_live_poll_clears_the_observation_on_pairing_change(self):
        ctl = session()
        before = ctl.read_full()
        ctl.transport.ultra_long_range = True
        ctl.probe_features()
        ctl.transport.receiver_online = Mock(return_value={
            "online": True, "status": 1, "rf_id": "DD EE FF",
        })
        state = ctl.read_live()
        self.assertNotEqual(state.rf_id, before.rf_id)
        self.assertIsNone(state.ultra_long_range)
        self.assertFalse(state.ultra_long_range_checked)
        self.assertEqual(state.feature_reasons["ultra_long_range"], "not probed yet")

    def test_probe_is_read_only_and_records_reply_width(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.ultra_long_range = True
        ctl.probe_features()
        self.assertTrue(ctl.state.ultra_long_range)
        self.assertTrue(ctl.state.ultra_long_range_checked)
        self.assertEqual(ctl.state.ultra_long_range_reply_length, 1)
        self.assertEqual(ctl.state.feature_access["ultra_long_range"], "writable")
        self.assertEqual(ctl.transport.far_distance_reads, 1)
        self.assertFalse(ctl.transport.writes)
        self.assertEqual(ctl.transport.profile, 1)

    def test_probe_failure_leaves_unknown_without_writing(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.read_far_distance = Mock(
            side_effect=protocol.ProtocolError("simulated invalid range reply")
        )
        with self.assertRaises(protocol.ProtocolError):
            ctl.probe_features()
        self.assertIsNone(ctl.state.ultra_long_range)
        self.assertTrue(ctl.state.ultra_long_range_checked)
        self.assertEqual(ctl.state.feature_access["ultra_long_range"], "unavailable")
        self.assertEqual(ctl.state.feature_reasons["ultra_long_range"], "no valid response")
        self.assertFalse(ctl.transport.writes)
        self.assertEqual(ctl.transport.profile, 1)

    def test_worker_probe_failure_returns_unknown_without_raising(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.read_far_distance = Mock(
            side_effect=protocol.ProtocolError("simulated short range reply")
        )
        self.assertFalse(ctl.probe_features(strict=False))
        self.assertIsNone(ctl.state.ultra_long_range)
        self.assertTrue(ctl.state.ultra_long_range_checked)
        self.assertEqual(
            ctl.state.feature_reasons["ultra_long_range"], "no valid response"
        )
        self.assertFalse(ctl.transport.writes)

    def test_probe_discards_value_when_receiver_changes(self):
        ctl = session()
        ctl.read_full()
        original = ctl.transport.read_far_distance

        def read_then_swap():
            result = original()
            ctl.transport.read_identity = Mock(return_value=(9, 99))
            return result

        ctl.transport.read_far_distance = read_then_swap
        with self.assertRaises(controller.StaleSession):
            ctl.probe_features()
        self.assertIsNone(ctl.state.ultra_long_range)
        self.assertFalse(ctl.state.ultra_long_range_checked)
        self.assertFalse(ctl.transport.writes)

    def test_profile_change_clears_range_observation(self):
        ctl = session()
        ctl.read_full()
        ctl.probe_features()
        self.assertTrue(ctl.state.ultra_long_range_checked)
        ctl.set_profile(2)
        self.assertIsNone(ctl.state.ultra_long_range)
        self.assertFalse(ctl.state.ultra_long_range_checked)

    def test_toggle_requires_observation_and_verifies_readback(self):
        ctl = session()
        ctl.read_full()
        with self.assertRaises(ProtocolError):
            ctl.set_ultra_long_range(True)
        ctl.probe_features()
        self.assertTrue(ctl.set_ultra_long_range(True))
        self.assertTrue(ctl.state.ultra_long_range)
        self.assertEqual(ctl.transport.far_distance_writes, [True])
        self.assertTrue(ctl.state.feature_access["ultra_long_range"] == "writable")
        self.assertNotIn("set_ultra_long_range", cli._PersistingController.WRITE_METHODS)

    def test_failed_readback_restores_the_previous_snapshot(self):
        ctl = session()
        ctl.read_full()
        ctl.probe_features()
        ctl.transport.read_far_distance = Mock(return_value=(False, 1))
        with self.assertRaises(ProtocolError):
            ctl.set_ultra_long_range(True)
        self.assertFalse(ctl.state.ultra_long_range)
        self.assertTrue(ctl.state.ultra_long_range_checked)
        self.assertEqual(ctl.transport.far_distance_writes, [True])

    def test_excluded_and_v2_models_reject_the_toggle(self):
        for cid, mid in ((2, 67), (2, 83)):
            with self.subTest(cid=cid, mid=mid):
                ctl = session("v1", (cid, mid))
                ctl.read_full()
                with self.assertRaises(ProtocolError):
                    ctl.probe_features()
                with self.assertRaises(ProtocolError):
                    ctl.set_ultra_long_range(True)
                self.assertFalse(ctl.transport.far_distance_writes)
        ctl = session("v2")
        ctl.read_full()
        with self.assertRaises(ProtocolError):
            ctl.set_ultra_long_range(True)

    def test_recognised_model_is_detected_but_never_writable(self):
        ctl = session("v1", (2, 36))
        state = ctl.read_full()
        self.assertTrue(state.read_only)
        ctl.probe_features()
        self.assertEqual(ctl.state.feature_access["ultra_long_range"], "read-only")
        with self.assertRaises(ProtocolError):
            ctl.set_ultra_long_range(True)
        self.assertFalse(ctl.transport.far_distance_writes)

    def test_cli_caps_probe_exposes_v1_range(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.ultra_long_range = False
        ctl = cli._PersistingController(ctl)
        out = io.StringIO()
        with patch.object(cli, "_open", return_value=ctl), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["caps", "--probe"]), 0)
        text = out.getvalue()
        self.assertIn("Ultra Long Range Mode: off", text)
        self.assertIn("ultra_long_range: writable", text)

    def test_cli_toggle_probes_and_does_not_commit(self):
        ctl = session()
        ctl.read_full()
        ctl.commit_settings = Mock()
        out = io.StringIO()
        with patch.object(cli, "_open", return_value=cli._PersistingController(ctl)), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["ultra-long-range", "on"]), 0)
        self.assertTrue(ctl.state.ultra_long_range)
        self.assertIn("Ultra Long Range Mode: on", out.getvalue())
        ctl.commit_settings.assert_not_called()

    def test_cli_toggle_rejects_v2_before_probing(self):
        ctl = session("v2")
        ctl.read_full()
        ctl.probe_features = Mock()
        with patch.object(cli, "_open", return_value=cli._PersistingController(ctl)), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["ultra-long-range", "on"]), 1)
        ctl.probe_features.assert_not_called()

    def test_cli_report_probes_the_range_for_diagnostics(self):
        ctl = session()
        ctl.transport.ultra_long_range = True
        out = io.StringIO()
        with patch.object(cli, "_open", return_value=cli._PersistingController(ctl)), \
                patch.object(diagnostics, "_interface_lines", return_value=[]), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["report"]), 0)
        text = out.getvalue()
        self.assertIn("Ultra Long Range Mode: on", text)
        self.assertIn("Ultra Long Range reply length: 1", text)
        self.assertEqual(ctl.transport.far_distance_reads, 1)
        self.assertFalse(ctl.transport.writes)

    def test_diagnostics_include_range_value_width_and_exclusion(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.ultra_long_range = True
        ctl.probe_features()
        with patch.object(diagnostics, "_interface_lines", return_value=[]):
            report = diagnostics.report_text(ctl.state, caps=ctl.caps)
        self.assertIn("Ultra Long Range Mode: on", report)
        self.assertIn("Ultra Long Range reply length: 1", report)
        self.assertIn("ultra_long_range: writable", report)

        excluded = session("v1", (2, 67))
        excluded.read_full()
        with patch.object(diagnostics, "_interface_lines", return_value=[]):
            report = diagnostics.report_text(excluded.state, caps=excluded.caps)
        self.assertIn("Ultra Long Range Mode: unknown", report)
        self.assertIn("HUB excludes this feature for this model", report)


class SurfaceTests(unittest.TestCase):
    def test_compx_fine_scale_roundtrip(self):
        for identity in ((1, 3), (1, 62)):
            ctl = session("v1", identity)
            ctl.transport.mem[10:12] = pack_pair(6)
            self.assertEqual(ctl.read_full().lod_mm, 1.2)
            self.assertFalse(ctl.transport.writes)
            for code in range(1, 12):
                with self.subTest(identity=identity, code=code):
                    mm = (code + 6) / 10
                    self.assertEqual(ctl.caps.lift_off_choices[code - 1], (code, mm))
                    with contextlib.redirect_stdout(io.StringIO()):
                        cli._set_lod(ctl, str(mm))
                    self.assertEqual(ctl.transport.mem[10:12], pack_pair(code))
                    self.assertEqual(ctl.state.lod_mm, mm)
                    self.assertEqual(ctl.read_full().lod_mm, mm)

    def test_fine_scale_rejects_invalid_targets_and_bad_readback(self):
        ctl = session("v1", (1, 3))
        ctl.read_full()
        with self.assertRaises(ProtocolError):
            cli._set_lod(ctl, "2")
        with self.assertRaises(ProtocolError):
            ctl.set_lift_off_code(12)
        self.assertFalse(ctl.transport.writes)
        for raw in (pack_pair(3), b"\x06", b"\x06\x00"):
            ctl = session("v1", (1, 3))
            ctl.read_full()
            with patch.object(ctl.transport, "read_eeprom", return_value=raw):
                with self.assertRaises(ProtocolError):
                    ctl.set_lift_off_code(6)
            self.assertNotEqual(ctl.state.lod_mm, 1.2)

    def test_stable_live_poll_does_not_reread_lift_off_or_stages(self):
        for identity in ((1, 3), (1, 8), (1, 62)):
            ctl = session("v1", identity)
            ctl.read_full()
            with patch.object(ctl.transport, "read_eeprom", wraps=ctl.transport.read_eeprom) as read:
                ctl.read_live()
                read.assert_called_once_with(protocol.ADDR_SYSTEM, 10)
            self.assertFalse(ctl.transport.writes)

    def test_compx_fine_scale_unknown_and_corrupt_values_stay_locked(self):
        for raw in (pack_pair(0), pack_pair(12), bytes((6, 0))):
            ctl = session("v1", (1, 3))
            ctl.transport.mem[10:12] = raw
            state = ctl.read_full()
            self.assertIsNone(state.lod_mm)
            with self.assertRaises(ProtocolError):
                ctl.set_lift_off_code(4)
            self.assertFalse(ctl.transport.writes)

    def test_unmapped_lift_off_level_cannot_be_overwritten(self):
        ctl = session("v2")
        ctl.transport.config[5] = 5
        self.assertEqual(ctl.read_full().feature_access["lift_off"], "read-only")
        with self.assertRaises(ProtocolError):
            ctl.set_lift_off_code(1)
        self.assertEqual(ctl.transport.config[5], 5)

    def test_rgb_exclusion_is_separate_from_stage_colors(self):
        ctl = session("v1", (2, 115))
        state = ctl.read_full()
        self.assertTrue(state.can_write("stage_colors"))
        self.assertFalse(state.can_write("lighting"))
        with self.assertRaises(ProtocolError):
            ctl.set_led_mode(1, 1, 1)
        self.assertFalse(ctl.transport.writes)

    def test_no_profile_blocks_uncommittable_changes(self):
        ctl = session()
        ctl.transport.read_profile = Mock(return_value=None)
        self.assertNotIn("writable", ctl.read_full().feature_access.values())
        with self.assertRaises(ProtocolError):
            ctl.set_debounce(4)
        self.assertFalse(ctl.transport.writes)

    def test_offline_receiver_blocks_pending_actions(self):
        ctl = session("v2")
        ctl.transport.read_online = Mock(return_value=False)
        self.assertNotIn("writable", ctl.read_full().feature_access.values())
        with self.assertRaises(ProtocolError):
            ctl.set_polling(500)

    def test_link_ceiling_is_hard(self):
        caps = devices.capabilities_for(model=devices.MODEL_BY_CIDMID[2, 54],
                                       receiver=devices.Receiver(1, "1K", 1000),
                                       active_polling=8000)
        self.assertEqual(max(caps.polling_rates), 1000)

    def test_consistent_outputs(self):
        ctl = session("v2")
        state = ctl.read_full()
        self.assertEqual(ctl.caps, capabilities.snapshot_ranges(state))
        out = io.StringIO()
        with patch.object(cli, "_open", return_value=ctl), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["caps"]), 0)
        with patch.object(diagnostics, "_interface_lines", return_value=[]):
            report = diagnostics.report_text(state, caps=ctl.caps)
        for line in capabilities.summary(state):
            self.assertIn(line, out.getvalue())
            self.assertIn(line, report)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._status(ctl, True)
        self.assertEqual(json.loads(out.getvalue())["feature_access"], state.feature_access)

    def test_cli_probe_displays_advertisement_and_actual_toggle(self):
        ctl = session("v2")
        ctl.read_full()
        ctl.transport.read_features = Mock(return_value=protocol.feature_bits(3))
        out = io.StringIO()
        wrapped = cli._PersistingController(ctl)
        with patch.object(cli, "_open", return_value=wrapped), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["caps", "--probe"]), 0)
        self.assertIn("Reverse scrolling: advertised", out.getvalue())
        self.assertIn("DPI toggle : off", out.getvalue())

    def test_catalog_json_does_not_invent_settings(self):
        ctl = session("v2", (2, 31))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._status(ctl, True)
        data = json.loads(out.getvalue())
        for key in ("dpi", "dpi_max", "polling_rate", "link_ceiling"):
            self.assertIsNone(data[key])

    def test_blank_snapshot_cannot_write(self):
        self.assertFalse(MouseState().can_write("polling"))
