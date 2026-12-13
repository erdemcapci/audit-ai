"""Reads the audit plan by test id. The plan is never copied or changed."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from app.models import PlanningState


@dataclass(frozen=True)
class PlanTest:
    id: str
    title: str
    objective_text: str
    description: str
    workstream: str
    objective: str
    risk: str

    @property
    def path(self) -> str:
        return " › ".join(part for part in (self.workstream, self.objective, self.risk) if part)


def plan_tests(planning: PlanningState) -> list[PlanTest]:
    tests = []
    for workstream in planning.workstreams:
        for objective in workstream.objectives:
            for risk in objective.risks:
                for test in risk.tests:
                    tests.append(PlanTest(test.id, test.title, test.test_objective, test.description,
                                          workstream.name, objective.title, risk.title))
    return tests


def fingerprint(tests: list[PlanTest]) -> str:
    """Changes when a test in scope is renamed, rewritten, moved or removed."""
    payload = [[t.id, t.title, t.objective_text, t.description, t.path] for t in sorted(tests, key=lambda t: t.id)]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()
