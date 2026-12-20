"""Regression cases for profile isolation, whole-record writes and strict readback."""

import unittest
from unittest.mock import Mock, patch

from test_capabilities import session

from atk_control import protocol
from atk_control.controller import V2_BUTTON_ACTIONS, LeftClickLockout, StaleSession
from atk_control.protocol import ProtocolError
from atk_control.worker import DeviceWorker


class ProfileSafetyTests(unittest.TestCase):
    def test_new_bank_preserves_only_left_click(self):
        ctl = session("v2")
        ctl.read_full()
        t = ctl.transport
        t.config[0] = 1
        t.set_button(0, V2_BUTTON_ACTIONS["right"])
        t.set_button(1, V2_BUTTON_ACTIONS["left"])
        t.set_button = Mock()
        self.assertEqual(ctl.read_live().profile, 2)
        with self.assertRaises(LeftClickLockout):
            ctl.set_button_action(1, "disabled")
        t.set_button.assert_not_called()

    def test_new_bank_refreshes_records_at_same_active_index(self):
        ctl = session("v2")
        ctl.read_full()
        t = ctl.transport
        t.config[0] = 1
        t._put_stage(1, 800, 800, "#123456")
        t.sensor = 4
        t.light = bytes((0, 0, 0))
        before = t.read_dpi()[10:18]
        state = ctl.read_live()
        self.assertEqual((state.profile, state.sensor_mode, state.led_mode), (2, 1, 0))
        ctl.set_active_stage(1)
        self.assertEqual(t.read_dpi()[10:18], before)

    def test_compx_bank_change_reloads_stages(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.profile = 0
        addr = protocol.ADDR_DPI_BASE
        ctl.transport.mem[addr:addr+4] = protocol.pack_dpi_stage(600, 600, "step50")
        state = ctl.read_live()
        self.assertEqual(state.profile, 1)
        self.assertEqual(state.stages[0], (600, 600))
        self.assertFalse(ctl.transport.writes)

    def test_bank_change_during_refresh_does_not_publish_mixed_rows(self):
        for family in ("v1", "v2"):
            with self.subTest(family=family):
                ctl = session(family)
                ctl.read_full()
                if family == "v1":
                    ctl.transport.read_profile = Mock(side_effect=[0, 1])
                else:
                    ctl.transport.read_config = Mock(side_effect=[bytes(18), b"\1" + bytes(17)])
                with self.assertRaises(StaleSession):
                    ctl.read_full()
                self.assertFalse(ctl.state.can_write("buttons"))

    def test_direct_profile_switch_needs_new_snapshot(self):
        for family in ("v1", "v2"):
            ctl = session(family)
            ctl.read_full()
            ctl.set_profile(3)
            self.assertFalse(ctl.state.can_write("dpi"))
            with self.assertRaises(ProtocolError):
                ctl.set_active_stage(1)
            self.assertTrue(ctl.read_live().can_write("dpi"))

    def test_profile_switch_after_enqueue_cancels_entire_batch(self):
        for family in ("v1", "v2"):
            ctl = session(family)
            ctl.read_full()
            notices = []
            worker = DeviceWorker(lambda *_: None, lambda *_: None, notices.append)
            worker._controller = ctl
            worker._store_state(ctl.state)
            worker.submit("polling", 500)
            worker.submit("debounce", 8)
            if family == "v1":
                ctl.transport.profile = 0
            else:
                ctl.transport.config[0] = 1
                ctl.transport.set_rate = Mock()
                ctl.transport.set_debounce = Mock()
            worker._apply_pending()
            self.assertTrue(any("cancelled" in notice for notice in notices))
            self.assertEqual(worker.generation, 1)
            if family == "v1":
                self.assertFalse(ctl.transport.writes)
            else:
                ctl.transport.set_rate.assert_not_called()
                ctl.transport.set_debounce.assert_not_called()

    def test_external_change_during_worker_poll_discards_pending_edits(self):
        ctl = session("v2")
        ctl.read_full()
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        worker._controller = ctl
        worker._store_state(ctl.state)
        worker.submit("debounce", 8)
        ctl.transport.config[0] = 1
        ctl.transport.set_debounce = Mock()
        with patch("atk_control.worker.os.path.exists", return_value=True):
            self.assertTrue(worker._poll(force_full=True))
        worker._apply_pending()
        self.assertEqual(worker.state.profile, 2)
        ctl.transport.set_debounce.assert_not_called()

    def test_reset_stops_if_bank_changes_without_rolling_back_other_bank(self):
        ctl = session("v2")
        ctl.read_full()
        t = ctl.transport
        t.set_button = Mock(side_effect=lambda *_: t.set_profile(2))
        with self.assertRaises(StaleSession):
            ctl.reset_buttons()
        self.assertEqual(t.set_button.call_count, 1)
        self.assertFalse(ctl.state.can_write("buttons"))

    def test_probe_does_not_restore_stale_permissions(self):
        ctl = session("v2")
        ctl.read_full()
        ctl.transport.read_features = Mock(return_value=protocol.feature_bits(1))
        ctl.transport.config[0] = 1
        with self.assertRaises(StaleSession):
            ctl.probe_features()
        self.assertFalse(ctl.state.can_write("polling"))


class DpiSafetyTests(unittest.TestCase):
    def test_add_stage_refuses_to_clone_split_axes(self):
        for mid in (31, 32, 67):
            ctl = session("v1", (2, mid))
            addr = protocol.ADDR_DPI_BASE + 12
            ctl.transport.mem[addr:addr+4] = protocol.pack_dpi_stage(800, 1600, "step50")
            self.assertFalse(ctl.read_full().can_write("xy_dpi"))
            with self.assertRaisesRegex(ProtocolError, "Separate X/Y"):
                ctl.add_stage()
            self.assertFalse(ctl.transport.writes)

    def test_activation_cannot_resend_split_axes(self):
        ctl = session("v2", (2, 22))
        ctl.transport._put_stage(1, 800, 1600, "#123456")
        ctl.read_full()
        with patch.object(ctl.transport, "set_dpi") as send:
            with self.assertRaisesRegex(ProtocolError, "Separate X/Y"):
                ctl.set_active_stage(1)
            send.assert_not_called()
        self.assertEqual(ctl.set_stage_dpi(1, 800), (800, 800))

    def test_dpi_change_confirms_color_too(self):
        ctl = session("v2")
        ctl.read_full()
        t = ctl.transport
        t.set_dpi = lambda idx, x, y, *args: t._put_stage(idx, x, y, "#abcdef")
        with self.assertRaisesRegex(ProtocolError, "complete DPI stage"):
            ctl.set_stage_dpi(0, 800)

    def test_invalid_color_does_not_default_to_white(self):
        t = protocol.V2Transport("/fake")
        t._command = Mock()
        with self.assertRaises(ProtocolError):
            t.set_dpi(0, 800, 800, "#xyz123", False)
        t._command.assert_not_called()


class ConfirmationTests(unittest.TestCase):
    def test_invalid_rate_never_echoes_requested_value(self):
        t = protocol.V2Transport("/fake")
        t._command = Mock(return_value=b"")
        for reply in (b"", bytes([0, 0, 255]) + bytes(15)):
            t.read_config = Mock(return_value=reply)
            with self.assertRaises(ProtocolError):
                t.set_rate(500)

    def test_compx_rate_requires_checksum(self):
        ctl = session()
        ctl.read_full()
        ctl.transport.read_eeprom = Mock(return_value=bytes([protocol.POLLING_TO_CODE[500], 0]))
        with self.assertRaises(ProtocolError):
            ctl.set_polling(500)

    def test_unknown_sensor_mode_is_not_basic(self):
        ctl = session("v2")
        ctl.read_full()
        ctl.transport.read_sensor_mode = Mock(return_value=255)
        with self.assertRaises(ProtocolError):
            ctl.set_sensor_mode(0)

    def test_unknown_lighting_mode_is_not_off(self):
        ctl = session("v2")
        ctl.read_full()
        for raw in (b"", bytes((255, 0, 0))):
            ctl.transport.read_lighting = Mock(return_value=raw)
            with self.assertRaises(ProtocolError):
                ctl.set_led_mode(0, 0, 0)

    def test_flags_must_be_exactly_zero_or_one(self):
        ctl = session("v2")
        ctl.read_full()
        for offset, setter in ((6, ctl.set_motion_sync), (7, ctl.set_straight_line),
                               (8, ctl.set_ripple)):
            bad = bytearray(18)
            bad[offset] = 255
            ctl.transport.read_config = Mock(side_effect=[bytes(18), bytes(bad)])
            with self.assertRaises(ProtocolError):
                setter(True)

    def test_confirmation_from_a_different_bank_is_rejected(self):
        ctl = session("v2")
        ctl.read_full()
        other = bytearray(18)
        other[0] = other[6] = 1
        ctl.transport.read_config = Mock(side_effect=[bytes(18), bytes(other)])
        with self.assertRaises(StaleSession):
            ctl.set_motion_sync(True)
        self.assertFalse(ctl.state.can_write("motion_sync"))

    def test_failed_reset_readback_never_uses_cached_defaults(self):
        for failure in (ProtocolError("timeout"), bytes(25)):
            ctl = session("v2")
            ctl.read_full()
            t = ctl.transport
            original = t.read_buttons()
            t.read_buttons = Mock(side_effect=[original, failure, original])
            with self.assertRaisesRegex(ProtocolError, "reset stopped"):
                ctl.reset_buttons()
            self.assertEqual(t.read_buttons.call_count, 3)

    def test_unrestorable_mapping_blocks_reset_but_not_other_slots(self):
        ctl = session("v2")
        ctl.transport.buttons[10:15] = bytes.fromhex("55 01 01 01 00")
        state = ctl.read_full()
        self.assertTrue(state.can_write("buttons"))
        self.assertFalse(state.can_write("buttons_reset"))
        with patch.object(ctl.transport, "set_button") as send:
            with self.assertRaises(ProtocolError):
                ctl.reset_buttons()
            send.assert_not_called()
