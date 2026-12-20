"""Failure handling for queued edits and transport-level confirmations."""

import unittest
from unittest.mock import Mock, patch

from test_capabilities import session

from atk_control import protocol
from atk_control.controller import StaleSession
from atk_control.worker import DeviceWorker


def queued_controller(family):
    ctl = session(family)
    ctl.read_full()
    notices = []
    worker = DeviceWorker(lambda *_: None, lambda *_: None, notices.append)
    worker._controller = ctl
    worker._store_state(ctl.state)
    return worker, ctl, notices


@patch("atk_control.controller.time.sleep", lambda _: None)
class RecoveryTests(unittest.TestCase):
    def test_failed_switch_with_changed_bank_only_reports_cancellation(self):
        for family in ("v1", "v2"):
            with self.subTest(family=family):
                worker, ctl, notices = queued_controller(family)

                def fail(profile):
                    if family == "v1":
                        ctl.transport.profile = 3
                    else:
                        ctl.transport.config[0] = 3
                    raise protocol.ProtocolError("lost confirmation")

                ctl.transport.set_profile = fail
                worker.submit("profile", 3)
                worker.submit("polling", 500)
                worker._apply_pending()
                self.assertIsNone(worker._controller)
                self.assertEqual(len(notices), 1, notices)
                self.assertIn("cancelled", notices[0])

    def test_failed_active_stage_edit_discards_tentative_values(self):
        for family in ("v1", "v2"):
            with self.subTest(family=family):
                ctl = session(family)
                state = ctl.read_full()
                original = state.active_stage
                moved = (original + 1) % state.stage_count
                if family == "v1":
                    ctl.transport.mem[4:6] = protocol.pack_pair(moved)
                else:
                    ctl.transport.dpi[0] = moved
                with self.assertRaises(protocol.ProtocolError):
                    ctl.set_active_stage_dpi(-1)
                self.assertIs(ctl.state, state)
                self.assertEqual(ctl.state.active_stage, original)

    def test_failed_v2_table_reload_restores_capabilities(self):
        ctl = session("v2")
        state = ctl.read_full()
        caps = ctl.caps
        ctl.transport.read_dpi = Mock(return_value=b"")
        with self.assertRaises(protocol.ProtocolError):
            ctl.set_stage_dpi(0, 800)
        self.assertIs(ctl.state, state)
        self.assertIs(ctl.caps, caps)

    def test_delegated_edits_and_profile_selection_check_final_identity(self):
        for family in ("v1", "v2"):
            for method, value, send in (
                ("set_active_stage_dpi", 800, "set_dpi"),
                ("set_performance_mode", True, "set_sensor_mode"),
                ("set_profile", 3, "set_profile"),
            ):
                with self.subTest(family=family, method=method):
                    ctl = session(family)
                    ctl.read_full()
                    t = ctl.transport
                    if family == "v1" and method != "set_profile":
                        send = "write_eeprom"
                    original = getattr(t, send)

                    def swap(*args):
                        result = original(*args)
                        t.read_identity = Mock(return_value=(9, 9))
                        return result

                    with patch.object(t, send, side_effect=swap) as command:
                        with self.assertRaises(StaleSession):
                            getattr(ctl, method)(value)
                        self.assertEqual(command.call_count, 1)
                    self.assertFalse(ctl.state.feature_access)

    def test_stage_refresh_rejects_another_target_before_next_edit(self):
        worker, ctl, notices = queued_controller("v1")
        ctl.add_stage = Mock()
        ctl.transport.read_identity = Mock(return_value=(9, 9))
        ctl.set_polling = Mock()
        worker.submit("add_stage")
        worker.submit("polling", 500)
        worker._apply_pending()
        ctl.add_stage.assert_called_once()
        ctl.set_polling.assert_not_called()
        self.assertIsNone(worker._controller)
        self.assertIn("cancelled", notices[0])

    def test_v2_rate_transport_includes_its_own_config_read(self):
        ctl = session("v2")
        state = ctl.read_full()
        config = bytearray(ctl.transport.read_config())
        transport = protocol.V2Transport("/fake", wireless=True)
        ctl.transport = transport

        def reply(command, *args):
            if command == protocol.V2_CMD_READ_IDENTITY:
                return bytes((0, state.cid)) + state.mid.to_bytes(4, "little")
            if command == protocol.V2_CMD_READ_CONFIG:
                return bytes(config)
            self.assertEqual(command, protocol.V2_CMD_SET_RATE)
            config[2] = args[-1][0]
            return b""

        with patch.object(transport, "_command", side_effect=reply) as command:
            self.assertEqual(ctl.set_polling(500), 500)
        identity = protocol.V2_CMD_READ_IDENTITY
        read = protocol.V2_CMD_READ_CONFIG
        self.assertEqual([c.args[0] for c in command.call_args_list], [
            identity, read, identity, protocol.V2_CMD_SET_RATE, read, read, identity,
        ])
