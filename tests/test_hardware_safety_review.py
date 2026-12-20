"""Independent review cases for the hardware-safety follow-up.

These scenarios deliberately change a simulated bank or paired identity at
points that the original safety tests did not interleave with a read or a
write.
"""

import unittest
from unittest.mock import Mock

from test_capabilities import session
from test_controller import FakeTransport, _FakeV2Transport

from atk_control import protocol
from atk_control.controller import (
    LeftClickLockout,
    StaleSession,
    pack_button_record,
)
from atk_control.protocol import ProtocolError


class _SwitchProfileDuringSystemRead(FakeTransport):
    def __init__(self) -> None:
        super().__init__()
        self.armed = False

    def read_eeprom(self, addr: int, length: int) -> bytes:
        data = super().read_eeprom(addr, length)
        if self.armed and addr == protocol.ADDR_SYSTEM and length == 10:
            self.profile = 2
            self.armed = False
        return data


class _SwitchProfileDuringStageRead(_FakeV2Transport):
    def __init__(self) -> None:
        super().__init__()
        self.armed = False

    def read_memory(self, address: int, length: int) -> bytes:
        data = super().read_memory(address, length)
        if self.armed and address == 1 and length == 1:
            self.config[0] = 1
            self.armed = False
        return data


class _TemporaryProfileReadFailure(FakeTransport):
    def __init__(self) -> None:
        super().__init__()
        self.armed = False
        self.return_none = False
        self.calls = 0

    def read_profile(self):
        self.calls += 1
        if self.armed and self.calls in (2, 3):
            if self.return_none:
                return None
            raise ProtocolError("temporary profile confirmation failed")
        return self.profile


class _IgnoredReturnSwitch(FakeTransport):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def set_profile(self, profile):
        self.calls += 1
        if self.calls == 2:
            return
        super().set_profile(profile)


class LiveProfileIsolationReviewTests(unittest.TestCase):
    def test_compx_live_read_detects_switch_after_the_initial_check(self):
        ctl = session("v1")
        transport = _SwitchProfileDuringSystemRead()
        ctl.transport = transport
        initial = ctl.read_full()
        self.assertEqual(initial.profile, 2)
        transport.armed = True
        state = ctl.read_live()
        self.assertEqual(state.profile, 3)
        self.assertEqual(transport.profile, 2)

    def test_bitmouse_live_read_detects_switch_during_the_stage_read(self):
        ctl = session("v2")
        transport = _SwitchProfileDuringStageRead()
        ctl.transport = transport
        initial = ctl.read_full()
        self.assertEqual(initial.profile, 1)
        transport.armed = True
        state = ctl.read_live()
        self.assertEqual(state.profile, 2)
        self.assertEqual(transport.config[0], 1)


class ProbeTargetReviewTests(unittest.TestCase):
    def test_probe_rechecks_a_changed_profile_even_without_dpi_toggle(self):
        ctl = session("v2")
        ctl.read_full()
        transport = ctl.transport
        transport.read_features = Mock(return_value=protocol.feature_bits(0))
        transport.config[0] = 1
        with self.assertRaises(StaleSession):
            ctl.probe_features()
        self.assertFalse(ctl.state.can_write("polling"))

    def test_probe_rechecks_a_switch_after_the_feature_read(self):
        ctl = session("v2")
        ctl.read_full()
        transport = ctl.transport

        def read_features():
            transport.config[0] = 1
            return protocol.feature_bits(0)

        transport.read_features = Mock(side_effect=read_features)
        with self.assertRaises(StaleSession):
            ctl.probe_features()
        self.assertFalse(ctl.state.can_write("polling"))


class CommitRecoveryReviewTests(unittest.TestCase):
    def test_temporary_profile_read_failure_restores_the_original_bank(self):
        ctl = session("v1")
        transport = _TemporaryProfileReadFailure()
        ctl.transport = transport
        ctl.read_full()
        transport.calls = 0
        transport.armed = True
        with self.assertRaises(ProtocolError):
            ctl.commit_settings()
        self.assertEqual(transport.profile, 1)
        self.assertEqual(ctl.state.profile, 2)

    def test_temporary_profile_absent_reply_restores_the_original_bank(self):
        ctl = session("v1")
        transport = _TemporaryProfileReadFailure()
        transport.return_none = True
        ctl.transport = transport
        ctl.read_full()
        transport.calls = 0
        transport.armed = True
        with self.assertRaises(ProtocolError):
            ctl.commit_settings()
        self.assertEqual(transport.profile, 1)
        self.assertEqual(ctl.state.profile, 2)

    def test_commit_retries_when_the_return_switch_is_ignored(self):
        ctl = session("v1")
        transport = _IgnoredReturnSwitch()
        ctl.transport = transport
        ctl.read_full()
        with self.assertRaises(ProtocolError):
            ctl.commit_settings()
        self.assertEqual(transport.profile, 1)
        self.assertEqual(ctl.state.profile, 2)


class TargetRevalidationReviewTests(unittest.TestCase):
    def test_bitmouse_button_remap_rechecks_after_the_fresh_button_read(self):
        ctl = session("v2")
        ctl.read_full()
        transport = ctl.transport
        original = transport.read_buttons
        transport.set_button = Mock()

        def read_buttons():
            data = original()
            transport.identity = (9, 99)
            return data

        transport.read_buttons = read_buttons
        with self.assertRaises(StaleSession):
            ctl.set_button_action(2, "middle")
        transport.set_button.assert_not_called()

    def test_compx_advanced_write_rechecks_after_reading_the_settings_row(self):
        ctl = session("v1")
        ctl.read_full()
        transport = ctl.transport
        original = transport.read_eeprom

        def read_eeprom(addr, length):
            data = original(addr, length)
            if addr == protocol.ADDR_ADVANCED and length == 10:
                transport.read_identity = lambda: (9, 99)
            return data

        transport.read_eeprom = read_eeprom
        with self.assertRaises(StaleSession):
            ctl.set_motion_sync(True)
        self.assertFalse(transport.writes)


class DpiAndButtonReviewTests(unittest.TestCase):
    def test_compx_left_click_check_uses_the_fresh_button_map(self):
        ctl = session("v1")
        ctl.read_full()
        transport = ctl.transport
        transport.mem[0x60:0x64] = pack_button_record(1, 2, 0)  # right
        transport.mem[0x64:0x68] = pack_button_record(1, 1, 0)  # left
        with self.assertRaises(LeftClickLockout):
            ctl.set_button_action(1, "disabled")
        self.assertFalse(transport.writes)

    def test_bitmouse_colour_write_refuses_split_axes(self):
        ctl = session("v2", (2, 22))
        ctl.read_full()
        transport = ctl.transport
        transport._put_stage(1, 800, 1600, "#123456")
        ctl.read_full()
        transport.set_dpi = Mock()
        with self.assertRaises(ProtocolError):
            ctl.set_stage_color(1, "#123456")
        transport.set_dpi.assert_not_called()

    def test_compx_typed_dpi_keeps_linked_sensor_axes_together(self):
        ctl = session("v1", (2, 67))
        ctl.read_full()
        transport = ctl.transport
        transport.write_eeprom = Mock()
        with self.assertRaises(ProtocolError):
            ctl.set_stage_dpi(0, 800, 1600)
        transport.write_eeprom.assert_not_called()


if __name__ == "__main__":
    unittest.main()
