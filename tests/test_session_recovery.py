from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from unittest.mock import patch

from atk_control import session_recovery


class SessionRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.temp.name})
        environment.start()
        self.addCleanup(environment.stop)

    def test_record_is_private_and_round_trips(self) -> None:
        self.assertTrue(session_recovery.write_record(
            session_id="s1",
            enrollment_id="e1",
            source="gamemode",
            baseline=2,
            target=4,
            generation=3,
            created_at=123.5,
        ))
        path = session_recovery.recovery_path()
        self.assertTrue(path.exists())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        record = session_recovery.load_record()
        self.assertEqual(record["session_id"], "s1")
        self.assertEqual(record["enrollment_id"], "e1")
        self.assertEqual(record["source"], "gamemode")
        self.assertEqual((record["baseline"], record["target"]), (2, 4))
        self.assertEqual(record["generation"], 3)
        self.assertEqual(record["created_at"], 123.5)

    def test_corrupt_or_invalid_records_never_become_actions(self) -> None:
        path = session_recovery.recovery_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        for raw in (
            "not json",
            json.dumps({"version": 1, "session_id": "s", "baseline": 1, "target": 1, "created_at": 1}),
            json.dumps({"version": 1, "session_id": "", "baseline": 1, "target": 2, "created_at": 1}),
            json.dumps({"version": 9, "session_id": "s", "baseline": 1, "target": 2, "created_at": 1}),
        ):
            path.write_text(raw, encoding="utf-8")
            self.assertIsNone(session_recovery.load_record())

    def test_clear_only_removes_the_matching_session(self) -> None:
        session_recovery.write_record(
            session_id="s1",
            enrollment_id=None,
            source="manual",
            baseline=1,
            target=2,
            generation=0,
        )
        self.assertFalse(session_recovery.clear_if_session("other"))
        self.assertIsNotNone(session_recovery.load_record())
        self.assertTrue(session_recovery.clear_if_session("s1"))
        self.assertIsNone(session_recovery.load_record())
        self.assertIsNone(session_recovery.load_record())

    def test_missing_record_clear_is_idempotent(self) -> None:
        self.assertTrue(session_recovery.clear_if_session("missing"))
        self.assertTrue(session_recovery.clear_record())

    def test_session_scoped_clear_keeps_an_unreadable_record(self) -> None:
        path = session_recovery.recovery_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"version": 1, "session_id": "s1"', encoding="utf-8")
        self.assertFalse(session_recovery.clear_if_session("s1"))
        self.assertTrue(path.exists())
        self.assertTrue(session_recovery.clear_record())
        self.assertFalse(path.exists())

    def test_write_failure_is_reported(self) -> None:
        with patch("atk_control.session_recovery.os.replace", side_effect=OSError("full")):
            self.assertFalse(session_recovery.write_record(
                session_id="s1",
                enrollment_id=None,
                source="manual",
                baseline=1,
                target=2,
                generation=0,
            ))
        self.assertTrue(session_recovery.recovery_error())

    def test_record_write_syncs_its_parent_directory(self) -> None:
        opened: list[tuple[object, int, int]] = []
        synced: list[int] = []
        real_open = os.open
        real_fsync = os.fsync

        def track_open(target, flags, *args, **kwargs):
            fd = real_open(target, flags, *args, **kwargs)
            opened.append((target, flags, fd))
            return fd

        def track_fsync(fd):
            synced.append(fd)
            real_fsync(fd)

        with (
            patch("atk_control.session_recovery.os.open", side_effect=track_open),
            patch("atk_control.session_recovery.os.fsync", side_effect=track_fsync),
        ):
            self.assertTrue(session_recovery.write_record(
                session_id="durable",
                enrollment_id=None,
                source="manual",
                baseline=1,
                target=2,
                generation=0,
            ))
        directory_fds = [fd for _target, flags, fd in opened if flags & os.O_DIRECTORY]
        self.assertTrue(directory_fds)
        self.assertIn(directory_fds[0], synced)


if __name__ == "__main__":
    unittest.main()
