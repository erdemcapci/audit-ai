from __future__ import annotations

import ast
import asyncio
import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.features.data_analytics import store, tables
from app.features.data_analytics.models import (
    AskAi, AssessCreate, ChangeDecision, ColumnRef, HandoffCreate, ItemContent, ItemCreate, ItemUpdate, Reassess, StatusUpdate,
)
from app.features.data_analytics.service import Conflict, data_analytics_service as service
from app.features.data_quality.models import DataQualityRunCreate, SourceFile
from app.features.data_quality.store import data_quality_store
from app.llm.base import LLMResponse
from app.models import AuditCreate, Objective, PlanningState, Risk, Test, Workstream
from app.store.file_store import FileStore
from app.store.project_store import project_store

INVOICES = b"vendor_id;invoice_no;amount;posting_date;created_by\nV1;1001;100.50;2026-01-03;anna\nV2;1002;2500.00;2026-01-04;ben\nV1;1001;100.50;2026-01-05;anna\n"
APPROVALS = b"invoice_no,approved_by,approved_on\n1001,carl,2026-01-03\n1002,anna,2026-01-04\n"
TESTS = [
    ("t_dup", "Test invoices for duplicates"),
    ("t_lim", "Check that purchases respect approval limits"),
    ("t_sod", "Segregation of duties between creator and approver"),
    ("t_walk", "Walkthrough of vendor onboarding"),
]


def run(coro):
    return asyncio.run(coro)


class FakeProvider:
    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = True) -> LLMResponse:
        self.prompts.append(user_prompt)
        return LLMResponse(content=self.answers.pop(0), provider="fake", model="fake-1")


class DataAnalyticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original = {k: getattr(settings, k) for k in ("projects_dir", "demo_mode", "deployment_mode", "agent_run_logs_enabled")}
        self.original_file_store = project_store.file_store
        settings.projects_dir = Path(self.temp_dir.name)
        settings.demo_mode = True
        settings.agent_run_logs_enabled = False
        project_store.file_store = FileStore(settings.projects_dir)
        self.project = project_store.create_project(AuditCreate(title="Procurement", description="Test")).id
        risk = Risk(id="r1", title="Fraudulent payments", tests=[Test(id=i, title=t) for i, t in TESTS])
        project_store.save_planning(self.project, PlanningState(workstreams=[Workstream(id="w1", name="Accounts payable",
                                    objectives=[Objective(id="o1", title="Payments are valid", risks=[risk])])]))
        self.invoices = tables.upload(self.project, gzip.compress(INVOICES), "invoices.csv", restricted=False)

    def tearDown(self) -> None:
        project_store.file_store = self.original_file_store
        for key, value in self.original.items():
            setattr(settings, key, value)
        self.temp_dir.cleanup()

    def assess(self, **kwargs):
        return run(service.assess(self.project, AssessCreate(table_ids=[self.invoices.id], **kwargs), "local"))

    def item(self, view, title):
        return next(i for i in view.items if i.title == title and not i.retired)

    def coverage(self, view):
        return {c.test_id: c.state for c in view.coverage}

    # Tables

    def test_upload_profiles_columns_and_shares_the_data_quality_file_storage(self) -> None:
        self.assertEqual(self.invoices.id, hashlib.sha256(INVOICES).hexdigest())
        self.assertEqual(self.invoices.rows, 3)
        types = {c.name: c.type for c in self.invoices.columns}
        self.assertEqual(types, {"vendor_id": "text", "invoice_no": "number", "amount": "number", "posting_date": "date", "created_by": "text"})
        self.assertTrue(data_quality_store.file_path(self.project, self.invoices.id).exists())  # one copy, in the shared storage
        again = tables.upload(self.project, gzip.compress(INVOICES, compresslevel=1), "copy.csv", restricted=False)
        self.assertEqual(again.id, self.invoices.id)
        self.assertEqual(len(tables.library(self.project)), 1)

    def test_library_lists_data_quality_files_without_their_results(self) -> None:
        stored = data_quality_store.store_file(self.project, gzip.compress(APPROVALS))
        data_quality_store.create_run(self.project, DataQualityRunCreate(source=SourceFile(name="approvals.csv", rows=2, headers=["a"], content_hash=stored.content_hash), verdict="significant_issues"))
        names = sorted(t.name for t in tables.library(self.project))
        self.assertEqual(names, ["approvals.csv", "invoices.csv"])
        registered = tables.register(self.project, [stored.content_hash])[0]
        self.assertEqual([c.name for c in registered.columns], ["invoice_no", "approved_by", "approved_on"])
        self.assertNotIn("verdict", json.dumps(registered.model_dump()))

    def test_a_removed_file_is_shown_as_unavailable(self) -> None:
        view = self.assess()
        data_quality_store.file_path(self.project, self.invoices.id).unlink()
        self.assertEqual(service.view(self.project).missing_table_ids, [self.invoices.id])
        self.assertEqual(len(service.view(self.project).tables), 1)  # the column profile is kept
        self.assertTrue(view.items)

    # Assessment (demo)

    def test_demo_assessment_distinguishes_test_states_and_keeps_follow_ups_out_of_gaps(self) -> None:
        view = self.assess()
        self.assertTrue(view.demo)
        states = self.coverage(view)
        self.assertEqual(states["t_dup"], "covered")
        self.assertEqual(states["t_lim"], "partly")
        self.assertEqual(states["t_walk"], "not_analytics")
        follow_up = next(i for i in view.items if i.kind == "procedure" and i.procedure_type == "follow_up")
        self.assertEqual(follow_up.after_id, self.item(view, "Duplicate invoices").id)
        conditional = [i for i in view.items if i.kind == "action" and i.conditional]
        self.assertTrue(conditional)
        open_actions = [i for i in view.items if i.kind == "action" and not i.conditional]
        self.assertEqual(view.totals.open_actions, len(open_actions))
        self.assertFalse(any(i.approved_revision for i in view.items))

    def test_one_test_only_leaves_the_others_out_of_scope(self) -> None:
        view = self.assess(test_ids=["t_dup"])
        self.assertEqual(view.test_ids, ["t_dup"])
        self.assertEqual(self.coverage(view), {"t_dup": "covered"})

    def test_an_existing_assessment_needs_start_fresh_and_is_archived(self) -> None:
        first = self.assess()
        with self.assertRaises(Conflict):
            self.assess()
        second = self.assess(fresh=True)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual([a["id"] for a in store.archived(self.project)], [first.id])
        self.assertEqual(second.archived, 1)

    # Assessment (AI answer checks)

    def ai_assessment(self, answer: dict):
        settings.demo_mode = False
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=FakeProvider(json.dumps(answer))):
            return self.assess()

    def test_columns_that_are_not_in_the_file_become_missing_fields(self) -> None:
        view = self.ai_assessment({
            "tests": [{"test": "T1", "relevance": "analytics"}],
            "requirements": [{"ref": "R1", "test": "T1", "text": "Each invoice is paid once"}],
            "analytics": [{"ref": "A1", "title": "Duplicates", "tests": ["T1"], "requirements": ["R1"], "status": "feasible",
                           "columns": [{"table": "D1", "column": "AMOUNT"}, {"table": "D1", "column": "payment_date"}, {"table": "D9", "column": "x"}]}],
        })
        analytic = self.item(view, "Duplicates")
        self.assertEqual(analytic.columns, [ColumnRef(table=self.invoices.id, column="amount")])
        self.assertEqual(analytic.missing, ["payment_date (not in invoices.csv)", "x (no such table)"])
        self.assertEqual(analytic.status, "partial")
        self.assertEqual(self.coverage(view)["t_dup"], "partly")
        self.assertEqual(self.coverage(view)["t_lim"], "not_assessed")

    def test_one_analytic_on_several_tests_and_requirements_counts_once(self) -> None:
        view = self.ai_assessment({
            "tests": [{"test": "T1", "relevance": "analytics"}, {"test": "T2", "relevance": "analytics"}],
            "requirements": [{"ref": "R1", "test": "T1", "text": "Paid once"}, {"ref": "R2", "test": "T2", "text": "Within limits"},
                             {"ref": "R3", "test": "T2", "text": "Approved by an authorised person"}],
            "analytics": [
                {"ref": "A1", "title": "Amount check", "requirements": ["R1", "R2"], "status": "feasible", "columns": [{"table": "D1", "column": "amount"}]},
                {"ref": "A2", "title": "Second check", "requirements": ["R2"], "status": "feasible", "columns": [{"table": "D1", "column": "amount"}]},
                {"ref": "A3", "title": "Nowhere", "tests": ["T99"], "status": "feasible", "columns": [{"table": "D1", "column": "amount"}]},
            ],
        })
        shared = self.item(view, "Amount check")
        self.assertEqual(shared.test_ids, ["t_dup", "t_lim"])  # taken from its requirements
        self.assertNotIn("Nowhere", [i.title for i in view.items])  # no known test: dropped
        lim = next(c for c in view.coverage if c.test_id == "t_lim")
        self.assertEqual((lim.supported, lim.total, lim.gaps), (1, 2, 1))
        self.assertEqual(view.totals.supported, 2)

    def test_unreadable_answer_is_retried_once(self) -> None:
        settings.demo_mode = False
        provider = FakeProvider("not json", json.dumps({"tests": [{"test": "T1", "relevance": "not_analytics"}]}))
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=provider):
            view = self.assess()
        self.assertEqual(len(provider.prompts), 2)
        self.assertEqual(self.coverage(view)["t_dup"], "not_analytics")
        self.assertNotIn("V1;1001", provider.prompts[0])  # column summaries only, never the rows themselves

    # Approval, edits and versions

    def test_approval_freezes_a_revision_and_an_edit_needs_approval_again(self) -> None:
        view = self.assess()
        view = service.approve(self.project, ["t_dup"], view.version)
        dup = self.item(view, "Duplicate invoices")
        self.assertEqual(dup.approved_revision, 1)
        self.assertTrue(next(c for c in view.coverage if c.test_id == "t_dup").approved)
        content = ItemContent(**dup.model_dump(include=set(ItemContent.model_fields)))
        view = service.update_item(self.project, dup.id, ItemUpdate(version=view.version, content=content.model_copy(update={"title": "Duplicate invoice check"})))
        dup = self.item(view, "Duplicate invoice check")
        self.assertEqual((dup.revision, dup.approved_revision), (2, 1))
        self.assertEqual([h.content.title for h in dup.history], ["Duplicate invoices", "Duplicate invoice check"])
        cov = next(c for c in view.coverage if c.test_id == "t_dup")
        self.assertTrue(cov.changed and not cov.approved)

    def test_auditor_edits_follow_the_same_rules(self) -> None:
        view = self.assess()
        base = ItemContent(test_ids=["t_lim"], title="Check", status="feasible", columns=[ColumnRef(table=self.invoices.id, column="approver")])
        with self.assertRaises(ValueError):  # not a real column
            service.add_item(self.project, ItemCreate(version=view.version, kind="analytic", content=base))
        with self.assertRaises(ValueError):  # feasible while fields are missing
            service.add_item(self.project, ItemCreate(version=view.version, kind="analytic", content=base.model_copy(update={
                "columns": [ColumnRef(table=self.invoices.id, column="amount")], "missing": ["approver"]})))
        view = service.add_item(self.project, ItemCreate(version=view.version, kind="analytic", content=base.model_copy(update={
            "columns": [ColumnRef(table=self.invoices.id, column="amount")], "status": "partial", "missing": ["approver"]})))
        self.assertEqual(self.item(view, "Check").source, "auditor")

    def test_a_stale_version_is_refused(self) -> None:
        view = self.assess()
        service.approve(self.project, ["t_dup"], view.version)
        with self.assertRaises(Conflict):
            service.approve(self.project, ["t_lim"], view.version)

    def test_removing_keeps_history_and_request_status_is_set_by_the_auditor(self) -> None:
        view = self.assess()
        action = next(i for i in view.items if i.kind == "action" and not i.conditional)
        view = service.set_status(self.project, action.id, StatusUpdate(version=view.version, status="resolved"))
        self.assertEqual(next(i for i in view.items if i.id == action.id).request_status, "resolved")
        view = service.retire_item(self.project, action.id, view.version)
        retired = next(i for i in view.items if i.id == action.id)
        self.assertTrue(retired.retired)
        self.assertEqual(retired.history[-1].op, "RETIRE")

    def test_plan_change_marks_the_assessment_stale(self) -> None:
        self.assess()
        planning = project_store.load_planning(self.project)
        planning.workstreams[0].objectives[0].risks[0].tests[0].title = "Renamed"
        project_store.save_planning(self.project, planning)
        self.assertTrue(service.view(self.project).stale)

    # Reassessment

    def test_new_data_resolves_a_gap_and_keeps_approved_work(self) -> None:
        view = self.assess()
        view = service.approve(self.project, ["t_dup", "t_lim", "t_sod", "t_walk"], view.version)
        sod = self.item(view, "Same user creates and approves")
        self.assertEqual(sod.status, "partial")
        dup_before = self.item(view, "Duplicate invoices")
        approvals = tables.upload(self.project, gzip.compress(APPROVALS), "approvals.csv", restricted=False)
        view = run(service.reassess(self.project, Reassess(version=view.version, table_ids=[self.invoices.id, approvals.id]), "local"))
        self.assertTrue(view.pending)
        update = next(c for c in view.pending if c.item_id == sod.id)
        self.assertEqual((update.op, update.content.status), ("UPDATE", "feasible"))
        self.assertFalse(any(c.item_id == dup_before.id for c in view.pending))  # unchanged: KEEP
        retire = [c for c in view.pending if c.op == "RETIRE"]
        self.assertTrue(retire)
        with self.assertRaises(Conflict):  # one proposal at a time
            run(service.reassess(self.project, Reassess(version=view.version, table_ids=[self.invoices.id]), "local"))
        view = service.decide(self.project, ChangeDecision(version=view.version, accept=[c.id for c in view.pending]))
        sod = next(i for i in view.items if i.id == sod.id)
        self.assertEqual((sod.status, sod.revision, sod.approved_revision), ("feasible", 2, 1))
        dup = next(i for i in view.items if i.id == dup_before.id)
        self.assertEqual((dup.revision, dup.approved_revision), (1, 1))
        self.assertTrue(next(i for i in view.items if i.id == retire[0].item_id).retired)
        self.assertEqual(view.pending, [])

    def test_change_proposals_cannot_replace_unknown_or_other_items(self) -> None:
        view = self.assess()
        settings.demo_mode = False
        answer = {"changes": [
            {"op": "UPDATE", "kind": "analytic", "ref": "A99", "item": {"title": "x"}},
            {"op": "RETIRE", "kind": "requirement", "ref": "A1"},
            {"op": "ADD", "kind": "analytic", "ref": "N1", "item": {"title": "Duplicate invoices", "tests": ["T1"], "status": "uncertain"}},
            {"op": "DELETE", "kind": "analytic", "ref": "A1"},
            {"op": "UPDATE", "kind": "analytic", "ref": "A1", "item": {}},
            {"op": "ADD", "kind": "procedure", "ref": "N2", "item": {"title": "Inspect contracts", "tests": ["T2"], "type": "manual"}},
        ]}
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=FakeProvider(json.dumps(answer))):
            view = run(service.ask(self.project, AskAi(version=view.version, test_id="t_lim", request="add contract checks"), "local"))
        self.assertEqual([(c.op, c.content.title) for c in view.pending], [("ADD", "Inspect contracts")])
        self.assertIn("5 invalid", view.pending_summary)  # A1 belongs to another test, so it is out of reach too

    def test_an_out_of_date_change_is_skipped(self) -> None:
        view = self.assess()
        view = run(service.ask(self.project, AskAi(version=view.version, test_id="t_sod", request="check weekend postings"), "local"))
        self.assertTrue(view.pending)
        settings.demo_mode = False
        dup = self.item(view, "Duplicate invoices")
        answer = {"changes": [{"op": "UPDATE", "kind": "analytic", "ref": "A1", "item": {"priority": "low"}}]}
        view = service.decide(self.project, ChangeDecision(version=view.version, reject=[c.id for c in view.pending]))
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=FakeProvider(json.dumps(answer))):
            view = run(service.ask(self.project, AskAi(version=view.version, test_id="t_dup", request="lower the priority"), "local"))
        content = ItemContent(**dup.model_dump(include=set(ItemContent.model_fields)))
        view = service.update_item(self.project, dup.id, ItemUpdate(version=view.version, content=content.model_copy(update={"text": "Edited meanwhile"})))
        view = service.decide(self.project, ChangeDecision(version=view.version, accept=[c.id for c in view.pending]))
        self.assertEqual(self.item(view, "Duplicate invoices").priority, "high")
        self.assertIn("out of date", view.events[-1].summary)

    # Handoff

    def test_only_approved_feasible_analytics_are_handed_off_once(self) -> None:
        view = self.assess()
        dup = self.item(view, "Duplicate invoices")
        with self.assertRaises(ValueError):
            service.handoff(self.project, HandoffCreate(version=view.version, analytic_ids=[dup.id]))
        view = service.approve(self.project, ["t_dup"], view.version)
        view = service.handoff(self.project, HandoffCreate(version=view.version, analytic_ids=[dup.id]))
        view = service.handoff(self.project, HandoffCreate(version=view.version, analytic_ids=[dup.id]))
        records = store.handoffs(self.project)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].tables, [{"id": self.invoices.id, "name": "invoices.csv"}])
        self.assertNotIn("code", records[0].model_dump())
        self.assertEqual(view.handed_off, {dup.id: 1})
        limit = self.item(view, "Amounts just below approval limits")
        with self.assertRaises(ValueError):  # partial, even when approved
            service.handoff(self.project, HandoffCreate(version=view.version, analytic_ids=[limit.id]))

    # API and boundaries

    def test_routes_check_write_and_ai_rules(self) -> None:
        from app.main import app
        client = TestClient(app)
        base = f"/api/projects/{self.project}/data-analytics"
        self.assertIsNone(client.get(f"{base}/assessment").json())
        self.assertEqual(client.post(f"{base}/assessment", json={"table_ids": ["nothex"]}).status_code, 400)
        response = client.post(f"{base}/assessment", json={"table_ids": [self.invoices.id]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.post(f"{base}/assessment", json={"table_ids": [self.invoices.id]}).status_code, 409)
        self.assertEqual(client.post(f"{base}/assessment/approve", json={"version": 999, "test_ids": ["t_dup"]}).status_code, 409)
        opened = client.get(f"{base}/tables/{self.invoices.id}/file")
        self.assertEqual(opened.content, INVOICES)
        self.assertEqual(client.get(f"{base}/tables/{'0' * 64}/file").status_code, 404)
        settings.deployment_mode = "hosted"
        project = project_store.get_project(self.project)
        project.locked = True
        project_store.save_project(project)
        self.assertEqual(client.post(f"{base}/assessment/approve", json={"version": 1, "test_ids": ["t_dup"]}).status_code, 423)

    def test_feature_boundaries(self) -> None:
        root = Path(__file__).resolve().parents[1] / "app"
        for path in (root / "features" / "data_analytics").glob("*.py"):
            imports = set()
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module)
                elif isinstance(node, ast.Import):
                    imports.update(a.name for a in node.names)
            other_features = {i for i in imports if i.startswith("app.features.") and not i.startswith("app.features.data_analytics")}
            if path.name == "tables.py":
                self.assertEqual(other_features, {"app.features.data_quality.samples", "app.features.data_quality.store"})
            else:
                self.assertEqual(other_features, set(), path.name)
            if path.name == "models.py":
                self.assertEqual(imports - {"__future__", "typing"}, {"pydantic"})
        for path in (root / "features" / "data_quality").glob("*.py"):
            self.assertNotIn("data_analytics", path.read_text(), path.name)


if __name__ == "__main__":
    unittest.main()
