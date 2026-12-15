"""Application-level tray lifecycle tests."""

from __future__ import annotations

import unittest

try:
    from atk_control.app import AtkApplication
except (ImportError, ValueError) as exc:  # GTK/Adwaita not installed
    AtkApplication = None
    _IMPORT_ERROR = exc


class _FakeTray:
    def __init__(self) -> None:
        self.visible = False
        self.starts = 0
        self.stops = 0
        self.updates: list[tuple] = []

    def start(self) -> bool:
        self.starts += 1
        self.visible = True
        return True

    def update(self, state, connected, message=None, caps=None) -> None:
        self.updates.append((state, connected, message, caps))

    def stop(self) -> None:
        self.stops += 1
        self.visible = False


class _FakeWorker:
    permission_denied = False
    capabilities = None
    state = None


class _FailingTray(_FakeTray):
    def start(self) -> bool:
        self.starts += 1
        return False


@unittest.skipIf(AtkApplication is None, "GTK/Adwaita unavailable")
class TrayLifecycleTests(unittest.TestCase):
    def _app(self, tray: _FakeTray):
        app = AtkApplication.__new__(AtkApplication)
        app.tray = tray
        app.window = None
        app.worker = _FakeWorker()
        app._permission_prompted = False
        app._tray_fallback_shown = False
        app._latest_state = None
        app._latest_link = (False, None)
        return app

    def test_tray_is_registered_before_any_mouse_is_present(self) -> None:
        tray = _FakeTray()
        app = self._app(tray)
        app._tray_unavailable = lambda: self.fail("unexpected fallback")
        app._start_tray(tray)
        self.assertEqual(tray.starts, 1)
        self.assertTrue(tray.visible)
        self.assertEqual(tray.updates, [])

    def test_missing_tray_host_uses_the_fallback_window(self) -> None:
        tray = _FailingTray()
        app = self._app(tray)
        fallback = []
        app._tray_unavailable = lambda: fallback.append(True)
        app._start_tray(tray)
        self.assertEqual(tray.starts, 1)
        self.assertEqual(fallback, [True])

    def test_disconnect_keeps_the_tray_item_registered(self) -> None:
        tray = _FakeTray()
        app = self._app(tray)
        app._apply_link(True, None)
        self.assertTrue(tray.visible)
        app._apply_link(False, "the paired mouse is offline")
        self.assertTrue(tray.visible)
        self.assertEqual(tray.stops, 0)
        self.assertIsNone(tray.updates[-1][0])
        self.assertFalse(tray.updates[-1][1])
        app._apply_link(True, None)
        self.assertEqual(tray.starts, 1)
        self.assertEqual(tray.stops, 0)


if __name__ == "__main__":
    unittest.main()
