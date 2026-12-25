from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.models import AgentCreateRequest, AgentRunRequest, AgentState, AuditCreate, AutoLayoutRequest, MapState, Objective, PlanningState, Risk, Test, Workstream
from app.services.agent_service import agent_service
from app.services.audit_map_service import audit_map_service
from app.store.file_store import FileStore
from app.store.project_store import project_store


class AuditMapLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        settings.projects_dir = Path(self.temp_dir.name)
        settings.projects_dir.mkdir(parents=True, exist_ok=True)
        project_store.file_store = FileStore(settings.projects_dir)
        self.project = project_store.create_project(AuditCreate(title="Procurement Audit", description="Review procurement controls."))
        project_store.save_planning(
            self.project.id,
            PlanningState(workstreams=[Workstream(id="ws_procurement", name="Procurement Governance")]),
        )
        project_store.save_map_state(
            self.project.id,
            MapState(
                agents=[
                    AgentState(
                        id="agent_workstreams",
                        type="workstream_generator",
                        title="Workstream Generator",
                        prompt="Generate workstreams.",
                    )
                ]
            ),
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_horizontal_gap_does_not_move_audit_or_workstream_generator(self) -> None:
        positions = []
        for horizontal_gap in [620, 1000, 1600]:
            audit_map = audit_map_service.auto_layout(
                self.project.id,
                AutoLayoutRequest(horizontal_gap=horizontal_gap, vertical_gap=50, card_width=560),
            )
            nodes = {node.id: node for node in audit_map.nodes}
            positions.append(
                (
                    nodes[self.project.id].position["x"],
                    nodes["agent_workstreams"].position["x"],
                    project_store.load_map_state(self.project.id).phaseLayouts["planning"].x,
                )
            )

        self.assertEqual(len(set(positions)), 1)
        audit_x, agent_x, planning_x = positions[0]
        self.assertLess(audit_x, planning_x)
        self.assertEqual(agent_x, audit_x)

    def test_map_shows_only_cards_and_keeps_them_where_they_were_dropped(self) -> None:
        state = project_store.load_map_state(self.project.id)
        state.nodePositions = {self.project.id: {"x": 500, "y": 300}, "agent_workstreams": {"x": 9000, "y": 50}}
        project_store.save_map_state(self.project.id, state)
        for _ in range(2):
            nodes = {node.id: node for node in audit_map_service.build(self.project.id).nodes}
            self.assertNotIn("phaseNode", {node.type for node in nodes.values()})
            self.assertEqual(nodes[self.project.id].position, {"x": 500, "y": 300})
            self.assertEqual(nodes["agent_workstreams"].position, {"x": 9000, "y": 50})

    def test_new_agents_are_placed_above_the_plan_without_covering_each_other(self) -> None:
        first = agent_service.create(self.project.id, AgentCreateRequest(type="risk_generator"))
        second = agent_service.create(self.project.id, AgentCreateRequest(type="objective_generator"))
        self.assertEqual(first.position, {"x": 360, "y": -220})
        self.assertEqual(second.position, {"x": 80, "y": -450})

    def test_a_long_prompt_does_not_make_the_agent_card_cover_the_plan(self) -> None:
        state = project_store.load_map_state(self.project.id)
        state.agents[0].prompt = "Write clear tests. " * 100
        state.nodePositions["agent_workstreams"] = {"x": 80, "y": -196}
        project_store.save_map_state(self.project.id, state)
        for audit_map in (audit_map_service.build(self.project.id), audit_map_service.auto_layout(self.project.id, AutoLayoutRequest())):
            nodes = {node.id: node for node in audit_map.nodes}
            agent = nodes["agent_workstreams"]
            self.assertLess(agent.position["y"] + agent.height, nodes["ws_procurement"].position["y"])

    def test_long_cards_do_not_overlap_after_generating_or_auto_layout(self) -> None:
        text = "1. Design: check how the control is set up. 2. Operation: check whether it was followed. " * 5
        planning = project_store.load_planning(self.project.id)
        planning.workstreams[0].objectives = [Objective(title="Objective", description="", risks=[
            Risk(title=f"Risk {n}", description=text, severity="High") for n in range(3)])]
        project_store.save_planning(self.project.id, planning)
        audit_map_service.auto_layout(self.project.id, AutoLayoutRequest())
        agent = agent_service.create(self.project.id, AgentCreateRequest(type="test_generator"))
        risks = [risk.id for risk in planning.workstreams[0].objectives[0].risks]
        test = lambda index, *_: Test(title=f"Test {index}", test_type="Detailed Test", description=text)
        with patch("app.services.agent_service.test_templates", side_effect=test), patch.object(settings, "demo_mode", True):
            for _ in range(2):
                asyncio.run(agent_service.run(self.project.id, agent.id, AgentRunRequest(input_node_ids=risks)))
                self.assert_no_overlap(audit_map_service.build(self.project.id))
        self.assert_no_overlap(audit_map_service.auto_layout(self.project.id, AutoLayoutRequest()))

    def assert_no_overlap(self, audit_map) -> None:
        cards = [node for node in audit_map.nodes if node.type != "fieldworkSectionNode"]
        for index, a in enumerate(cards):
            for b in cards[index + 1:]:
                apart = (a.position["x"] + a.width <= b.position["x"] or b.position["x"] + b.width <= a.position["x"]
                         or a.position["y"] + a.height <= b.position["y"] or b.position["y"] + b.height <= a.position["y"])
                self.assertTrue(apart, f"{a.type} {a.position} {a.height} / {b.type} {b.position}")


if __name__ == "__main__":
    unittest.main()
