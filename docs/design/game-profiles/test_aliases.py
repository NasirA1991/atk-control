import unittest

from aliases import labels


class AliasTests(unittest.TestCase):
    def test_empty_and_trim(self):
        self.assertEqual(labels(["  Play ", "  "]), ["Play", "Profile 2"])

    def test_ambiguous(self):
        for pair in [("Profile 2", ""), ("É", "e\u0301"), ("Play", " play ")]:
            with self.assertRaises(ValueError):
                labels(pair)

    def test_invalid(self):
        for name in ["a" * 25, "a\nb", "a\u202eb"]:
            with self.assertRaises(ValueError):
                labels([name])
