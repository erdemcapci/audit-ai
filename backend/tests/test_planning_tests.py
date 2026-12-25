"""One test covers one subject: its design and its operation. No pairs of the same test."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.features.planning.canvas_templates import test_templates as make_test
from app.features.planning.definitions import AGENT_DEFINITIONS
from app.models import Risk


class PlanningTestsTests(unittest.TestCase):
    def test_the_generator_writes_one_combined_test_per_risk(self) -> None:
        agent = AGENT_DEFINITIONS["test_generator"]
        self.assertEqual(agent.default_config["tests_per_risk"], 1)
        self.assertEqual(agent.default_config["allowed_test_types"][0], "Design and Operation")
        self.assertIn("1. Design:", agent.default_prompt)

    def test_demo_mode_starts_with_a_combined_test(self) -> None:
        risk = Risk(id="r", title="Unapproved changes", description="Changes may not be approved")
        types = AGENT_DEFINITIONS["test_generator"].default_config["allowed_test_types"]
        self.assertEqual(make_test(0, risk, types, "a", []).test_type, "Design and Operation")
        self.assertEqual(make_test(0, risk, ["Test of Design", "Detailed Test"], "a", []).test_type, "Test of Design")


if __name__ == "__main__":
    unittest.main()
