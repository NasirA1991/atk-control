"""Local fixtures only, no Steam files or real games."""

import os
import select
import subprocess
import sys
import unittest

from steam_study import summarize

PREFIX = b"[2026-12-01 12:00:00] "


class SteamTests(unittest.TestCase):
    def test_handoff_and_disagreement(self):
        stats = summarize(
            PREFIX + line
            for line in [
                b"AppID 82 adding PID 7 as a tracked process",
                b"AppID 82 adding PID 7 as a tracked process",
                b"AppID 82 adding PID 8 as a tracked process",
                b"AppID 82 no longer tracking PID 7, exit code 0",
                b"Remove 82 from running list",
                b"AppID 82 no longer tracking PID 8, exit code 0",
            ]
        )
        self.assertEqual(stats["duplicate"], 1)
        self.assertEqual(stats["empty_to_busy"], 1)
        self.assertEqual(stats["end_with_tracked_pids"], 1)
        self.assertEqual(stats["busy_to_empty"], 1)

    def test_two_games_and_partial_tracking(self):
        stats = summarize(
            PREFIX + line
            for line in [
                b"AppID 82 adding PID 7",
                b"AppID 90 adding PID 8",
                b"AppID 82 no longer tracking PID 7",
                b"AppID 90 no longer tracking PID 17",
                b"AppID 8 adding PID 0",
                b"not an event",
            ]
        )
        self.assertEqual(stats["still_tracked"], 1)
        self.assertEqual(stats["unseen"], 1)
        self.assertEqual(stats["invalid"], 1)

    @unittest.skipUnless(hasattr(os, "pidfd_open"), "needs Linux pidfds")
    def test_kernel_exit_signal_for_two_known_children(self):
        # Proves only local process exit, not an arbitrary Steam PID's identity.
        with self.child() as one, self.child() as two:
            poll = select.poll()
            fds = []
            try:
                for proc in (one, two):
                    fd = os.pidfd_open(proc.pid)
                    fds.append(fd)
                    poll.register(fd, select.POLLIN)
                self.assertFalse(poll.poll(0))
                for proc, fd in zip((two, one), reversed(fds)):
                    proc.stdin.close()
                    events = poll.poll(2500)
                    self.assertEqual([key for key, mask in events if mask & select.POLLIN], [fd])
                    poll.unregister(fd)
            finally:
                for fd in fds:
                    os.close(fd)

    def child(self):
        return subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE
        )


if __name__ == "__main__":
    unittest.main()
