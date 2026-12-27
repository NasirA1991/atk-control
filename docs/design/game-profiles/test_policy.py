"""Run as a standalone script inside the design folder."""

import unittest

from session_policy import Decision, Session


class IntentTests(unittest.TestCase):
    def setUp(self):
        self.policy = Session()

    def enter(self):
        self.policy.observe(False, 0)
        self.policy.observe(True, 1)
        self.policy.observe(True, 1.5)
        self.assertIsNone(self.policy.tick(1.99))
        self.assertEqual(self.policy.tick(2), Decision.START)
        self.assertIsNone(self.policy.tick(3))

    def test_active_at_start_is_not_a_launch(self):
        self.policy.observe(True, 0)
        self.assertIsNone(self.policy.tick(20))

    def test_transient_launch(self):
        self.policy.observe(False, 0)
        self.policy.observe(True, 1)
        self.policy.observe(False, 1.5)
        self.assertIsNone(self.policy.tick(2))

    def test_handoff_and_duplicate_end(self):
        self.enter()
        self.policy.observe(False, 4)
        self.policy.observe(True, 6)
        self.assertIsNone(self.policy.tick(9))
        self.policy.observe(False, 11)
        self.policy.observe(False, 13)
        self.assertIsNone(self.policy.tick(15))
        self.assertEqual(self.policy.tick(16), Decision.END)
        self.assertIsNone(self.policy.tick(17))

    def test_unavailable_or_malformed_is_never_an_exit(self):
        for value in (None, "false", 0, 1):
            self.policy = Session()
            self.enter()
            self.policy.observe(False, 4)
            self.assertEqual(self.policy.observe(value, 5), Decision.REVIEW)
            self.assertIsNone(self.policy.tick(10))
            self.policy.observe(True, 11)
            self.assertIsNone(self.policy.tick(20))

    def test_manual_change_preempts_and_disarms(self):
        self.enter()
        self.assertEqual(self.policy.interrupt(), Decision.REVIEW)
        self.policy.observe(True, 5)
        self.assertIsNone(self.policy.tick(7))
        self.policy.observe(False, 8)
        self.assertIsNone(self.policy.tick(15))
        self.policy.observe(True, 16)
        self.assertEqual(self.policy.tick(17), Decision.START)

    def test_repeated_cycles(self):
        for n in range(100):
            t = 10 * n
            self.policy.observe(False, t)
            self.policy.observe(True, t + 1)
            self.assertEqual(self.policy.tick(t + 2), Decision.START)
            self.policy.observe(False, t + 3)
            self.assertEqual(self.policy.tick(t + 8), Decision.END)


if __name__ == "__main__":
    unittest.main()
