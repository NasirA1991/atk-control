"""Fault injection for pairing changes between HID transactions."""

import unittest
from unittest.mock import Mock, call, patch

from test_capabilities import session

from atk_control.controller import StaleSession
from atk_control.protocol import ProtocolError
from atk_control.worker import DeviceWorker


def change_during_read(transport, method, at=1, *, missing=False, retry=False):
    original = getattr(transport, method)

    def read(*args, **kwargs):
        value = original(*args, **kwargs)
        if retry and hook.call_count == 2:
            raise ProtocolError("temporary bank unreadable")
        if hook.call_count == at:
            transport.read_identity = Mock(return_value=(9, 9))
            if missing:
                transport.read_identity.side_effect = ProtocolError("no identity")
        return value

    hook = Mock(side_effect=read)
    setattr(transport, method, hook)


class ReceiverIdentityTests(unittest.TestCase):
    def test_rate_edit_requires_same_identity_after_bank_read(self):
        for family, read, write in (("v1", "read_profile", "write_eeprom"),
                                    ("v2", "read_config", "set_rate")):
            for missing in (True, False):
                with self.subTest(family=family, missing=missing):
                    ctl = session(family)
                    ctl.read_full()
                    change_during_read(ctl.transport, read, missing=missing)
                    with patch.object(ctl.transport, write) as send:
                        with self.assertRaises(StaleSession):
                            ctl.set_polling(500)
                        send.assert_not_called()
                    self.assertFalse(ctl.state.feature_access)

    @patch("atk_control.controller.time.sleep")
    def test_save_stops_at_each_bank_read_including_recovery(self, _sleep):
        for at, retry, expected in ((1, False, []), (2, False, [call(0)]),
                                    (3, False, [call(0), call(1)]), (3, True, [call(0)])):
            with self.subTest(at=at, retry=retry):
                ctl = session()
                ctl.read_full()
                t = ctl.transport
                t.set_profile = Mock(wraps=t.set_profile)
                change_during_read(t, "read_profile", at, retry=retry)
                with self.assertRaises(StaleSession):
                    ctl.commit_settings()
                self.assertEqual(t.set_profile.call_args_list, expected)
                self.assertFalse(ctl.state.feature_access)

    def test_refresh_discards_mixed_snapshot(self):
        for family in ("v1", "v2"):
            for action in ("read_full", "read_live"):
                with self.subTest(family=family, action=action):
                    ctl = session(family)
                    published = ctl.read_full()
                    published.battery = 11
                    change_during_read(ctl.transport, "read_battery")
                    with self.assertRaises(StaleSession):
                        getattr(ctl, action)()
                    self.assertFalse(ctl.state.feature_access)
                    self.assertEqual(published.battery, 11)
                    self.assertFalse(ctl.read_live().can_write("polling"))

    def test_worker_drops_pending_edits_immediately(self):
        worker = DeviceWorker(lambda *_: None, lambda *_: None)
        ctl = Mock(path="/fake")
        ctl.read_full.side_effect = StaleSession("changed")
        worker._controller = ctl
        worker.submit("polling", 500)
        self.assertTrue(worker._pending)
        with patch("atk_control.worker.os.path.exists", return_value=True):
            self.assertFalse(worker._poll(force_full=True))
        self.assertFalse(worker._pending)
        self.assertIsNone(worker._controller)
        ctl.close.assert_called_once()
