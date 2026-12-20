from __future__ import annotations

import unittest

from atk_control.game_mode import (
    GAMEMODE_ACTIVE,
    GAMEMODE_INACTIVE,
    GAMEMODE_UNAVAILABLE,
    interpret_properties,
)


class GameModeInterpretationTests(unittest.TestCase):
    def test_version_four_boolean_active_is_usable(self) -> None:
        self.assertEqual(
            interpret_properties({"version": 4, "Active": True}).state,
            GAMEMODE_ACTIVE,
        )
        self.assertEqual(
            interpret_properties({"version": 4, "Active": False}).state,
            GAMEMODE_INACTIVE,
        )

    def test_older_or_missing_version_is_unavailable(self) -> None:
        for properties in (
            {"version": 3, "Active": True},
            {"Active": True},
            {"version": "4", "Active": True},
            {"version": True, "Active": True},
        ):
            with self.subTest(properties=properties):
                self.assertEqual(
                    interpret_properties(properties).state, GAMEMODE_UNAVAILABLE
                )

    def test_missing_or_non_boolean_active_is_unavailable(self) -> None:
        for properties in (
            {"version": 4},
            {"version": 4, "Active": 1},
            {"version": 4, "Active": "true"},
            None,
        ):
            with self.subTest(properties=properties):
                self.assertEqual(
                    interpret_properties(properties).state, GAMEMODE_UNAVAILABLE
                )

    def test_separate_version_argument_is_supported(self) -> None:
        observation = interpret_properties({"Active": False}, version=4)
        self.assertEqual(observation.state, GAMEMODE_INACTIVE)
        self.assertEqual(observation.version, 4)


if __name__ == "__main__":
    unittest.main()
