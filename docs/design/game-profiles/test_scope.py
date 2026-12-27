import unittest

from scope_study import summarize


class ScopeTests(unittest.TestCase):
    def test_overlaps_counted_without_disclosing_ids(self):
        units = [
            (f"app-steam-app{app}-{pid}.scope", "", "loaded", "active", "running")
            for app, pid in ((123, 11), (123, 12), (789, 13))
        ]
        self.assertEqual(
            summarize(units),
            {"possible_titles": 2, "multiple_scopes": 1, "ignored": 0},
        )

    def test_reject_inactive_or_ambiguous(self):
        units = [
            ("app-steam-app123-11.scope", "", "loaded", "inactive", "dead"),
            ("app-steam-app123.scope", "", "loaded", "active", "running"),
            ("app-steam-app123-0.scope", "", "loaded", "active", "running"),
            ("app-steam-app123-11.scope.bak", "", "loaded", "active", "running"),
        ]
        self.assertEqual(summarize(units)["ignored"], 4)
