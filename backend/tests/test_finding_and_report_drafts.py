"""Finding and report drafts with a real model: the prompt is built and the answer is read."""
from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.features.findings.agent import FindingAgent
from app.features.reporting.agent import ReportAgent
from app.llm.base import LLMResponse
from app.models import AuditProject, Finding, FindingDraftRequest, FindingsState, FieldworkState, PlanningState


class FakeProvider:
    def __init__(self, answer: dict):
        self.answer = answer
        self.prompt = ""

    async def generate(self, system_prompt, user_prompt, *args, **kwargs):
        self.prompt = user_prompt
        text = json.dumps(self.answer)
        return LLMResponse(content=text, provider="fake", model="fake", raw_response=text)


class DraftTests(unittest.TestCase):
    def test_finding_draft(self) -> None:
        provider = FakeProvider({"title": "Missing approvals", "severity": "High", "evidence_needed": None, "id": "x", "raw_description": "y"})
        audit = AuditProject(title="Procurement", slug="procurement", description="Review {approvals}.")
        with patch.object(settings, "demo_mode", False), patch("app.features.findings.agent.get_llm_provider", return_value=provider):
            finding = asyncio.run(FindingAgent().run(audit, FindingDraftRequest(raw_description="No {approval} found"), None))
        self.assertIn("No {approval} found", provider.prompt)
        self.assertIn('"title": "..."', provider.prompt)
        self.assertNotIn("{finding_context}", provider.prompt)
        self.assertEqual((finding.title, finding.raw_description, finding.evidence_needed), ("Missing approvals", "No {approval} found", []))
        self.assertNotEqual(finding.id, "x")

    def test_report_draft(self) -> None:
        provider = FakeProvider({"executive_summary": "Controls need work.", "key_themes": None})
        findings = FindingsState(findings=[Finding(title="Missing {approvals}")])
        with patch.object(settings, "demo_mode", False), patch("app.features.reporting.agent.get_llm_provider", return_value=provider):
            report = asyncio.run(ReportAgent().run(PlanningState(), FieldworkState(), findings))
        self.assertIn("Missing {approvals}", provider.prompt)
        self.assertNotIn("{report_context}", provider.prompt)
        self.assertIn("Controls need work.", report.draft_markdown)


if __name__ == "__main__":
    unittest.main()
