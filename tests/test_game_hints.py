"""Read-only shared gaming hints with synthetic status reports and bus properties."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gi.repository import Gio, GLib

from atk_control.game_hints import (
    HOLD_REASON,
    POWER_PATH,
    GameHints,
    falcon_active,
    game_performance_active,
)


def hold(**overrides):
    return {"Profile": "performance", "Reason": HOLD_REASON, "ApplicationId": "game", **overrides}


class SystemHintsTests(unittest.TestCase):
    def test_only_specific_wrapper_hold_matches(self):
        for invalid in (None, False, hold(), [], [{}], [hold(Reason="benchmark")],
                        [hold(Profile="balanced")], [hold(ApplicationId=" ")],
                        [hold(Reason=HOLD_REASON + " extra")]):
            with self.subTest(invalid=invalid):
                self.assertFalse(game_performance_active(invalid))
        self.assertTrue(game_performance_active([hold(Reason="other"), hold()]))

    def test_owner_loss_and_disabled_callbacks_clear_hints(self):
        changed = Mock()
        hints = GameHints(changed)
        hints.pending = Gio.Cancellable()
        proxy = Mock()
        proxy.get_object_path.return_value = POWER_PATH
        hints.proxies[POWER_PATH] = proxy
        proxy.get_cached_property.return_value = GLib.Variant(
            "aa{sv}", [{key: GLib.Variant("s", val) for key, val in hold().items()}]
        )
        hints._refresh(proxy)
        hints._refresh(proxy)
        self.assertEqual(hints.sources, {"game-performance"})
        changed.assert_called_once()
        proxy.get_name_owner.return_value = None
        hints._refresh(proxy)
        self.assertFalse(hints.sources)
        hints.stop()
        proxy.get_name_owner.return_value = ":1.123"
        hints._refresh(proxy)
        self.assertFalse(hints.sources)

    def test_observers_are_opt_in_and_never_activate_services(self):
        hints = GameHints(Mock())
        with patch.object(hints.portal, "start") as portal, patch.object(
            Gio.DBusProxy, "new_for_bus"
        ) as connect, patch.object(Path, "is_dir", return_value=False):
            connect.assert_not_called()
            hints.start()
            hints.start()
            portal.assert_called_once()
            connect.assert_called_once()
            self.assertEqual(connect.call_args.args[1], Gio.DBusProxyFlags.DO_NOT_AUTO_START)
            token = hints.pending
            hints.stop()
            self.assertTrue(token.is_cancelled())
            hints._ready(None, None, token)
            self.assertFalse(hints.proxies)

    def test_falcond_requires_current_service_and_complete_report(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "status"
            for data in (b"", b"ACTIVE_PROFILE: None\nCURRENT_STATUS:\n",
                         b"ACTIVE_PROFILE: game\n", b"x" * 65537,
                         b"ACTIVE_PROFILE: a\nACTIVE_PROFILE: b\nCURRENT_STATUS:\n"):
                path.write_bytes(data)
                self.assertFalse(falcon_active(path, "active", 1))
            path.write_text("ACTIVE_PROFILE: example.exe\n\nCURRENT_STATUS:\n")
            self.assertTrue(falcon_active(path, "active", 1))
            self.assertFalse(falcon_active(path, "inactive", 1))
            self.assertFalse(falcon_active(path, "active", 0))
            self.assertFalse(falcon_active(path, "active", path.stat().st_mtime_ns // 1000 + 1))
            link = path.with_name("symlink")
            link.symlink_to(path)
            self.assertFalse(falcon_active(link, "active", 1))
            fifo = path.with_name("fifo")
            os.mkfifo(fifo)
            self.assertFalse(falcon_active(fifo, "active", 1))
