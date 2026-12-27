"""Independent core write-safety regressions for the round-3 review.

These fixtures use only the existing synthetic transports.  They cover gaps
left by the stock hardware-safety suites: an unacknowledged first profile
bounce, stale stage-layout reads, stale V2 stage records and blind write
retries.
"""

import unittest
from unittest.mock import Mock

from test_capabilities import session
from test_controller import FakeTransport

from atk_control import protocol, worker
from atk_control.controller import StaleSession
from atk_control.protocol import CompxTransport, ProtocolError, V2Transport


class _AckLostFirstSwitch(FakeTransport):
    """Apply the first profile switch, then lose its acknowledgement."""

    def __init__(self) -> None:
        super().__init__()
        self.profile = 0
        self.calls = []

    def set_profile(self, profile):
        self.calls.append(profile)
        self.profile = profile
        if len(self.calls) == 1:
            raise ProtocolError("ack lost after the first switch")


class _AckLostBeforeSwitch(FakeTransport):
    """Fail before the first profile switch reaches the mouse."""

    def __init__(self) -> None:
        super().__init__()
        self.profile = 0
        self.calls = []

    def set_profile(self, profile):
        self.calls.append(profile)
        raise ProtocolError("switch not applied")


class CommitRecoveryCoreTests(unittest.TestCase):
    def test_unacknowledged_first_switch_restores_the_original_profile(self):
        ctl = session("v1")
        transport = _AckLostFirstSwitch()
        ctl.transport = transport
        self.assertEqual(ctl.read_full().profile, 1)

        with self.assertRaises(ProtocolError):
            ctl.commit_settings()

        self.assertEqual(transport.calls, [1, 0])
        self.assertEqual(transport.profile, 0)
        self.assertEqual(ctl.state.profile, 1)

    def test_failed_switch_before_apply_does_not_bounce_back(self):
        ctl = session("v1")
        transport = _AckLostBeforeSwitch()
        ctl.transport = transport
        self.assertEqual(ctl.read_full().profile, 1)

        with self.assertRaises(ProtocolError):
            ctl.commit_settings()

        self.assertEqual(transport.calls, [1])
        self.assertEqual(transport.profile, 0)
        self.assertEqual(ctl.state.profile, 1)


class StageLayoutCoreTests(unittest.TestCase):
    def test_add_stage_rejects_an_external_count_change(self):
        ctl = session("v1")
        ctl.read_full()
        ctl.transport.mem[2:4] = protocol.pack_pair(5)
        writes = list(ctl.transport.writes)

        with self.assertRaises(StaleSession):
            ctl.add_stage()

        self.assertEqual(ctl.transport.writes, writes)
        self.assertEqual(ctl.state.stage_count, 4)

    def test_remove_last_stage_rejects_an_external_count_change(self):
        ctl = session("v1")
        ctl.read_full()
        ctl.transport.mem[2:4] = protocol.pack_pair(2)
        writes = list(ctl.transport.writes)

        with self.assertRaises(StaleSession):
            ctl.remove_last_stage()

        self.assertEqual(ctl.transport.writes, writes)
        self.assertEqual(ctl.state.stage_count, 4)

    def test_unreadable_stage_count_blocks_layout_changes(self):
        for action in ("add_stage", "remove_last_stage"):
            with self.subTest(action=action):
                ctl = session("v1")
                ctl.read_full()
                ctl.transport.mem[3] ^= 0x01
                writes = list(ctl.transport.writes)
                with self.assertRaises(ProtocolError):
                    getattr(ctl, action)()
                self.assertEqual(ctl.transport.writes, writes)

    def test_invalid_active_stage_blocks_layout_writes(self):
        for action in ("add_stage", "remove_last_stage"):
            with self.subTest(action=action):
                ctl = session("v1")
                ctl.read_full()
                ctl.transport.mem[4:6] = protocol.pack_pair(ctl.state.stage_count)
                writes = list(ctl.transport.writes)
                with self.assertRaises(ProtocolError):
                    getattr(ctl, action)()
                self.assertEqual(ctl.transport.writes, writes)

    def test_remove_last_stage_preserves_the_live_active_stage(self):
        ctl = session("v1")
        ctl.read_full()
        ctl.transport.mem[4:6] = protocol.pack_pair(0)
        self.assertEqual(ctl.remove_last_stage(), 3)
        self.assertEqual(
            protocol.decode_pair(*ctl.transport.mem[4:6]), 0
        )
        self.assertEqual(ctl.state.active_stage, 0)

    def test_remove_last_stage_clamps_a_live_removed_active_stage(self):
        ctl = session("v1")
        ctl.read_full()
        ctl.transport.mem[4:6] = protocol.pack_pair(3)
        self.assertEqual(ctl.remove_last_stage(), 3)
        self.assertEqual(
            protocol.decode_pair(*ctl.transport.mem[4:6]), 2
        )
        self.assertEqual(ctl.state.active_stage, 2)


class V2StageFreshnessCoreTests(unittest.TestCase):
    def test_v1_range_probe_rejects_a_v2_target(self):
        ctl = session("v2")
        with self.assertRaises(ProtocolError):
            worker.OPERATIONS["probe_ultra_long_range"](ctl)

    def test_activation_does_not_restore_a_stale_stage_record(self):
        ctl = session("v2")
        ctl.read_full()
        transport = ctl.transport
        transport._put_stage(0, 800, 800, "#00ff00")
        external = bytes(transport.dpi[2:10])

        self.assertEqual(ctl.set_active_stage(0), 0)

        self.assertEqual(bytes(transport.dpi[2:10]), external)
        self.assertEqual(ctl.state.stages[0], (800, 800))
        self.assertEqual(ctl.state.stage_colors[0], "#00ff00")

    def test_stage_dpi_change_preserves_a_fresh_external_colour(self):
        ctl = session("v2")
        ctl.read_full()
        transport = ctl.transport
        transport._put_stage(0, 1600, 1600, "#00ff00")

        self.assertEqual(ctl.set_stage_dpi(0, 1200), (1200, 1200))

        self.assertEqual(ctl.state.stage_colors[0], "#00ff00")

    def test_stage_colour_change_preserves_fresh_external_dpi(self):
        ctl = session("v2")
        ctl.read_full()
        transport = ctl.transport
        transport._put_stage(0, 800, 800, "#00ff00")

        self.assertEqual(ctl.set_stage_color(0, "#112233"), "#112233")

        self.assertEqual(ctl.state.stages[0], (800, 800))

    def test_stage_dpi_uses_the_fresh_active_stage(self):
        ctl = session("v2")
        ctl.read_full()
        transport = ctl.transport
        transport.dpi[0] = 1  # another tool selected stage 2

        self.assertEqual(ctl.set_stage_dpi(0, 1200), (1200, 1200))

        self.assertEqual(ctl.state.active_stage, 1)
        self.assertEqual(transport.dpi[0], 1)


class WriteRetryCoreTests(unittest.TestCase):
    def test_v2_write_command_is_sent_once_after_a_timeout(self):
        transport = V2Transport("/fake", wireless=True, timeout=0.005)
        transport._write_report = Mock()
        transport._read_report = Mock(return_value=None)

        with self.assertRaises(ProtocolError):
            transport._command(protocol.V2_CMD_SET_RATE, 3, 1, b"\x01")

        self.assertEqual(transport._write_report.call_count, 1)

    def test_v2_read_command_still_retries_after_a_timeout(self):
        transport = V2Transport("/fake", wireless=True, timeout=0.005)
        transport._write_report = Mock()
        transport._read_report = Mock(return_value=None)

        with self.assertRaises(ProtocolError):
            transport._command(protocol.V2_CMD_READ_CONFIG, 20, 18)

        self.assertEqual(transport._write_report.call_count, 3)

    def test_v1_profile_switch_is_sent_once_after_a_timeout(self):
        transport = CompxTransport("/fake", timeout=0.005)
        transport.drain = Mock()
        transport._write = Mock()
        transport._read_report = Mock(return_value=None)

        with self.assertRaises(ProtocolError):
            transport.set_profile(0)

        self.assertEqual(transport._write.call_count, 1)


if __name__ == "__main__":
    unittest.main()
