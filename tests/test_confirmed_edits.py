"""Simulate pairing and bank changes at edit confirmation boundaries."""

import unittest
from unittest.mock import Mock, patch

from test_capabilities import session

from atk_control.cli import _PersistingController
from atk_control.controller import StaleSession
from atk_control.worker import DeviceWorker


@patch("atk_control.controller.time.sleep", lambda _: None)
class ConfirmationTests(unittest.TestCase):
    def test_replacement_after_command_cannot_confirm_or_commit(self):
        for family in ("v1", "v2"):
            with self.subTest(family=family):
                ctl = session(family)
                previous = ctl.read_full()
                rate = previous.polling_rate
                t = ctl.transport
                method = "write_eeprom" if family == "v1" else "set_rate"
                send = getattr(t, method)

                def swap(*args):
                    result = send(*args)
                    t.read_identity = Mock(return_value=(9, 9))
                    return result

                ctl.commit_settings = Mock()
                with patch.object(t, method, side_effect=swap) as command:
                    with self.assertRaises(StaleSession):
                        _PersistingController(ctl).set_polling(500)
                    self.assertEqual(command.call_count, 1)
                ctl.commit_settings.assert_not_called()
                self.assertEqual(previous.polling_rate, rate)
                self.assertEqual(ctl.state.polling_rate, rate)
                self.assertFalse(ctl.state.feature_access)

    def test_bank_move_at_last_identity_read_reports_uncertain_write(self):
        for family in ("v1", "v2"):
            with self.subTest(family=family):
                ctl = session(family)
                ctl.read_full()
                t = ctl.transport
                identity = t.read_identity()

                def identify():
                    if t.read_identity.call_count == 2:
                        if family == "v1":
                            t.profile = 2
                        else:
                            t.config[0] = 1
                    return identity

                t.read_identity = Mock(side_effect=identify)
                with self.assertRaisesRegex(StaleSession, "may have"):
                    ctl.set_polling(500)
                self.assertFalse(ctl.state.feature_access)

    def test_worker_drops_stale_saves_switches_and_verification_reads(self):
        for switch in (False, True):
            for verification in (False, True):
                with self.subTest(switch=switch, verification=verification):
                    ctl = session()
                    ctl.read_full()
                    worker = DeviceWorker(lambda *_: None, lambda *_: None)
                    worker._controller = ctl
                    worker._store_state(ctl.state)
                    method = "set_profile" if switch else "commit_settings"
                    if verification:
                        method = "read_full"

                    def fail(*args):
                        worker.submit("debounce", 5)
                        raise StaleSession("pairing changed")

                    setattr(ctl, method, Mock(side_effect=fail))
                    if not switch:
                        worker.submit("polling", 500)
                    worker.submit("profile", 3)
                    worker.submit("debounce", 6)
                    ctl.set_debounce = Mock()
                    worker._apply_pending()
                    ctl.set_debounce.assert_not_called()
                    self.assertIsNone(worker._controller)
                    self.assertFalse(worker._pending)
                    self.assertEqual(worker.generation, 1)
                    self.assertFalse(worker.state.feature_access)

    def test_successful_refresh_must_match_the_edited_target(self):
        for switch in (False, True):
            for change in ("profile", "identity"):
                with self.subTest(switch=switch, change=change):
                    ctl = session()
                    ctl.read_full()
                    worker = DeviceWorker(lambda *_: None, lambda *_: None)
                    worker._controller = ctl
                    worker._store_state(ctl.state)
                    refresh = ctl.read_full

                    def changed():
                        if change == "profile":
                            ctl.transport.profile = 0
                        else:
                            ctl.transport.read_identity = Mock(return_value=(9, 9))
                        return refresh()

                    ctl.read_full = changed
                    if not switch:
                        worker.submit("polling", 500)
                    worker.submit("profile", 3)
                    worker.submit("debounce", 6)
                    ctl.set_debounce = Mock()
                    worker._apply_pending()
                    ctl.set_debounce.assert_not_called()
                    self.assertIsNone(worker._controller)
                    self.assertEqual(worker.generation, 1)

    def test_rate_confirmation_read_budget(self):
        for family, method in (("v1", "read_profile"), ("v2", "read_config")):
            with self.subTest(family=family):
                ctl = session(family)
                ctl.read_full()
                t = ctl.transport
                with patch.object(t, "read_identity", wraps=t.read_identity) as identity, \
                        patch.object(t, method, wraps=getattr(t, method)) as bank:
                    self.assertEqual(ctl.set_polling(500), 500)
                self.assertEqual(identity.call_count, 3)
                self.assertEqual(bank.call_count, 2)
