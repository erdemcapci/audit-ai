from __future__ import annotations

import ast
import asyncio
import gzip
import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.features.data_analytics import inputs, links, store, tables
from app.features.data_analytics.models import (
    AskAi, AssessCreate, ChangeDecision, ColumnRef, Handoff, HandoffCreate, ItemContent, ItemCreate, ItemUpdate, LinkInput, LinksUpdate, StatusUpdate,
    TableLink,
)
from app.features.data_analytics.service import Conflict, data_analytics_service as service
from app.features.data_quality.models import DataQualityRunCreate, SourceFile
from app.features.data_quality.store import data_quality_store
from app.llm.base import LLMResponse
from app.models import AuditCreate, Objective, PlanningState, Risk, Test, Workstream
from app.store.file_store import FileStore
from app.store.project_store import project_store

INVOICES = b"vendor_id;invoice_no;amount;posting_date;created_by\nV1;1001;100.50;2026-01-03;anna\nV2;1002;2500.00;2026-01-04;ben\nV1;1001;100.50;2026-01-05;anna\n"
SAMPLE_DIR = Path(__file__).resolve().parents[2] / "frontend" / "public" / "sample-data"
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

    def test_demo_assessment_distinguishes_test_states(self) -> None:
        view = self.assess()
        self.assertTrue(view.demo)
        states = self.coverage(view)
        self.assertEqual(states["t_dup"], "covered")
        self.assertEqual(states["t_lim"], "partly")
        self.assertEqual(states["t_walk"], "not_analytics")
        open_actions = [i for i in view.items if i.kind == "action"]
        self.assertEqual(view.totals.open_actions, len(open_actions))
        self.assertFalse(any(i.approved_revision for i in view.items))

    def test_work_by_hand_is_not_part_of_the_answer_and_left_out_of_earlier_assessments(self) -> None:
        view = self.ai_assessment({
            "tests": [{"test": "T1", "relevance": "analytics"}], "procedures": [{"ref": "M1", "title": "Inspect files", "tests": ["T1"]}],
            "analytics": [{"ref": "A1", "title": "Duplicates", "tests": ["T1"], "status": "blocked", "missing": ["payment"]}],
            "actions": [{"ref": "Q1", "title": "Payments", "type": "new_table", "for": ["A1"]}]})
        self.assertEqual([i.kind for i in view.items], ["scope", "analytic", "action"])
        raw = store.load(self.project).model_dump()
        check, request = raw["items"][1], raw["items"][2]
        raw["items"] += [
            {**check, "id": "pr_1", "kind": "procedure", "title": "Inspect files", "procedure_type": "manual"},
            {**request, "id": "ac_1", "title": "Policy", "action_type": "document"},
            {**request, "id": "ac_2", "title": "What happened?", "conditional": True},
            {**request, "id": "ac_3", "title": "Files to inspect", "for_ids": ["pr_1"]}]
        request["for_ids"].append("pr_1")
        project_store.file_store.write_json(store._root(self.project) / "assessment.json", raw)
        self.assertEqual(service.view(self.project).items, view.items)

    def test_a_test_with_a_check_is_never_left_out_as_not_for_analytics(self) -> None:
        view = self.ai_assessment({"tests": [{"test": "T1", "relevance": "not_analytics"}, {"test": "T2", "relevance": "not_analytics"}],
                                   "analytics": [{"ref": "A1", "title": "Duplicates", "tests": ["T1"], "status": "blocked", "missing": ["payment"]}]})
        self.assertEqual((self.coverage(view)["t_dup"], self.coverage(view)["t_lim"]), ("no_data", "not_analytics"))

    def test_one_test_only_leaves_the_others_out_of_scope(self) -> None:
        view = self.assess(test_ids=["t_dup"])
        self.assertEqual(view.test_ids, ["t_dup"])
        self.assertEqual(self.coverage(view), {"t_dup": "covered"})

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

    def test_texts_name_the_tables_instead_of_the_short_refs_the_ai_works_with(self) -> None:
        answer = {"tests": [{"test": "T1", "relevance": "analytics"}], "actions": [{"ref": "Q1", "title": "Extend D1", "type": "extend_period", "tests": ["T1"],
                  "fields": "D1: amount; D9: other", "reason": "D1 ends early, see ID1."}], "summary": "D1 is short."}
        view, _ = self.ai(answer, lambda: service.assess(self.project, AssessCreate(table_ids=[self.invoices.id]), "local"))
        name = self.invoices.name
        request = next(i for i in view.items if i.kind == "action")
        self.assertEqual((request.title, request.fields, request.rationale), (f"Extend {name}", f"{name}: amount; D9: other", f"{name} ends early, see ID1."))
        self.assertEqual(view.summary, f"{name} is short.")

    # Links between tables

    def upload(self, name: str, header: str, lines) -> object:
        return tables.upload(self.project, gzip.compress((header + "\n" + "\n".join(lines) + "\n").encode()), name, restricted=False)

    def sap(self):
        orders = self.upload("EKKO.csv", "MANDT,BUKRS,EBELN,LIFNR,BEDAT", [f"100,{1000 * (i % 2 + 1)},45{i:08d},{100000 + i % 40:010d},2026{i % 12 + 1:02d}10" for i in range(200)])
        lines = self.upload("RSEG.csv", "MANDT,BUZEI,EBELN,WRBTR", [f"100,{i % 3 + 1},45{i % 200:08d},{i + 100}.50" for i in range(600)])
        vendors = self.upload("LFA1.csv", "MANDT,LIFNR,LAND1,ERDAT", [f"100,{100000 + i},NL,2026{i % 12 + 1:02d}10" for i in range(40)])
        postings = self.upload("BKPF.csv", "MANDT,BUKRS,BELNR,BUDAT", [f"100,{1000 * (i % 2 + 1)},19{i:08d},2026{i % 12 + 1:02d}10" for i in range(200)])
        return orders, lines, vendors, postings

    def test_links_come_from_the_values_and_ignore_chance_overlaps(self) -> None:
        orders, lines, vendors, postings = self.sap()
        found = links.find(self.project, [orders, lines, vendors, postings])
        names = {(k.left.table, k.left.column, k.right.table, k.right.column) for k in found}
        # No link on client, company code, dates, amounts or line counters.
        self.assertEqual(names, {(orders.id, "EBELN", lines.id, "EBELN"), (orders.id, "LIFNR", vendors.id, "LIFNR")})
        vendor_link = next(k for k in found if k.right.table == vendors.id)
        self.assertEqual((vendor_link.match_percent, vendor_link.ignore_zeros), (100, True))
        # Invoice lines reach the vendor through the orders; the postings stay apart.
        chosen, apart = links.path([lines.id, vendors.id], found)
        self.assertEqual((len(chosen), apart), (2, []))
        self.assertEqual(links.path([orders.id, postings.id], found), ([], [(orders.id, postings.id)]))
        with patch.object(links, "_samples", side_effect=AssertionError("compared again")):
            self.assertEqual(links.find(self.project, [orders, lines, vendors, postings]), found)

    def test_two_lists_that_only_share_a_company_code_are_not_joined_through_its_table(self) -> None:
        orders, _, _, postings = self.sap()
        companies = self.upload("T001.csv", "BUKRS,BUTXT", ["1000,A", "2000,B"])
        found = links.find(self.project, [orders, postings, companies])
        self.assertEqual({k.left.column for k in found}, {"BUKRS"})
        self.assertTrue(links.path([orders.id, postings.id], found)[1])

    def test_two_extracts_with_the_same_columns_are_stacked(self) -> None:
        january = self.upload("jan.csv", "doc,amount", ["A1,5", "A2,6"])
        february = self.upload("feb.csv", "doc,amount", ["B1,5", "B2,6"])
        self.assertEqual([k.kind for k in links.find(self.project, [january, february])], ["same_columns"])

    def two_table_answer(self, *columns) -> dict:
        return {"tests": [{"test": "T1", "relevance": "analytics"}], "requirements": [{"ref": "R1", "test": "T1", "text": "Paid once"}],
                "analytics": [{"ref": "A1", "title": "Across tables", "requirements": ["R1"], "status": "feasible",
                               "columns": [{"table": t, "column": c} for t, c in columns]}]}

    def ai(self, answer: dict, call):
        settings.demo_mode = False
        provider = FakeProvider(json.dumps(answer))
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=provider):
            return run(call()), provider.prompts[0]

    def test_several_tables_together_cover_a_test_when_they_can_be_joined(self) -> None:
        orders, lines, vendors, _ = self.sap()
        ids = [lines.id, orders.id, vendors.id]
        view, prompt = self.ai(self.two_table_answer(("D1", "WRBTR"), ("D3", "ERDAT")),
                               lambda: service.assess(self.project, AssessCreate(table_ids=ids), "local"))
        analytic = self.item(view, "Across tables")
        self.assertEqual((analytic.status, self.coverage(view)["t_dup"]), ("feasible", "covered"))
        self.assertEqual(len(view.item_links[analytic.id]), 2)
        self.assertIn('"links": [{"tables"', prompt)
        view = service.approve(self.project, ["t_dup"], view.version)
        service.handoff(self.project, HandoffCreate(version=view.version, analytic_ids=[analytic.id]))
        self.assertEqual(len(store.handoffs(self.project)[0].links), 2)

    def test_unrelated_tables_are_partial_until_the_auditor_links_them(self) -> None:
        orders = self.sap()[0]
        # Only 10 of 200 references are order numbers: too few to link by itself, enough for an auditor who knows them.
        postings = self.upload("BKPF.csv", "BELNR,XREF,BUDAT", [f"19{i:08d},{'45' if i < 10 else '77'}{i:08d},20261010" for i in range(200)])
        view, _ = self.ai(self.two_table_answer(("D1", "LIFNR"), ("D2", "BUDAT")),
                          lambda: service.assess(self.project, AssessCreate(table_ids=[orders.id, postings.id]), "local"))
        analytic, gap = self.item(view, "Across tables"), "Key that links EKKO.csv and BKPF.csv"
        self.assertEqual((analytic.status, analytic.missing, self.coverage(view)["t_dup"]), ("partial", [gap], "partly"))
        self.assertEqual(self.item(view, gap).for_ids, [analytic.id])
        content = ItemContent(**analytic.model_dump(include=set(ItemContent.model_fields)))
        with self.assertRaises(ValueError):
            service.update_item(self.project, analytic.id, ItemUpdate(version=view.version, content=content.model_copy(update={"status": "feasible"})))
        wrong = LinkInput(left=ColumnRef(table=orders.id, column="EBELN"), right=ColumnRef(table=postings.id, column="BELNR"))
        with self.assertRaisesRegex(ValueError, "no values in common"):
            service.set_links(self.project, LinksUpdate(version=view.version, links=[wrong]))
        link = LinkInput(left=wrong.left, right=ColumnRef(table=postings.id, column="XREF"))
        view = service.set_links(self.project, LinksUpdate(version=view.version, links=[link]))
        analytic = self.item(view, "Across tables")
        self.assertEqual((analytic.status, analytic.missing, analytic.revision), ("feasible", [], 2))
        self.assertEqual((view.table_links[0].source, view.table_links[0].match_percent), ("auditor", 5))
        self.assertEqual(self.item(view, gap).request_status, "resolved")
        view = service.set_links(self.project, LinksUpdate(version=view.version, links=[]))
        self.assertEqual((self.item(view, "Across tables").status, self.item(view, gap).request_status), ("partial", "pending"))
        saved = store.load(self.project)  # a link without equal values, saved before this was checked, does not count
        saved.auditor_links = [TableLink(left=wrong.left, right=wrong.right, source="auditor")]
        store.save(self.project, saved)
        self.assertEqual(service.view(self.project).table_links, [])

    def test_a_table_in_between_resolves_the_missing_key(self) -> None:
        orders, lines, vendors, _ = self.sap()
        view, _ = self.ai(self.two_table_answer(("D1", "WRBTR"), ("D2", "ERDAT")),
                          lambda: service.assess(self.project, AssessCreate(table_ids=[lines.id, vendors.id]), "local"))
        self.assertEqual(self.item(view, "Across tables").status, "partial")
        view, _ = self.ai(self.two_table_answer(("D1", "WRBTR"), ("D2", "ERDAT")),
                          lambda: service.assess(self.project, AssessCreate(table_ids=[lines.id, vendors.id, orders.id], version=view.version), "local"))
        self.assertEqual(self.item(view, "Across tables").status, "feasible")
        self.assertFalse([i for i in view.items if i.kind == "action"])  # the request for a key is gone

    def test_an_older_feasible_check_on_unrelated_tables_is_flagged(self) -> None:
        orders, _, _, postings = self.sap()
        view, _ = self.ai(self.two_table_answer(("D1", "LIFNR"), ("D2", "BUDAT")),
                          lambda: service.assess(self.project, AssessCreate(table_ids=[orders.id, postings.id]), "local"))
        saved = store.load(self.project)
        old = next(i for i in saved.items if i.title == "Across tables")
        old.status, old.missing = "feasible", []
        saved.items = [i for i in saved.items if i.kind != "action"]
        store.save(self.project, saved)
        view = service.view(self.project)
        self.assertEqual((view.unlinked_ids, self.coverage(view)["t_dup"]), ([old.id], "partly"))
        view = service.approve(self.project, ["t_dup"], view.version)
        with self.assertRaises(ValueError):
            service.handoff(self.project, HandoffCreate(version=view.version, analytic_ids=[old.id]))

    def test_demo_does_not_mix_unrelated_tables(self) -> None:
        planning = project_store.load_planning(self.project)
        planning.workstreams[0].objectives[0].risks[0].tests.append(Test(id="t_new", title="Review new vendor creation"))
        project_store.save_planning(self.project, planning)
        materials = self.upload("materials.csv", "material_number,gross_weight_kg,created_on", ["M1,5,2026-01-03", "M2,6,2026-01-04"])
        view = None
        for ids in ([self.invoices.id, materials.id], [materials.id, self.invoices.id]):
            view = run(service.assess(self.project, AssessCreate(table_ids=ids, version=view.version if view else None), "local"))
            self.assertEqual({c.table for i in view.items for c in i.columns}, {self.invoices.id})
            self.assertEqual(self.item(view, "Payments soon after vendor creation").status, "partial")

    @unittest.skipUnless(SAMPLE_DIR.exists(), "needs the frontend sample files")
    def test_the_three_sample_tables_fit_together(self) -> None:
        planning = project_store.load_planning(self.project)
        planning.workstreams[0].objectives[0].risks[0].tests.append(Test(id="t_new", title="Review new vendor creation"))
        project_store.save_planning(self.project, planning)
        ids = {name: tables.upload(self.project, gzip.compress((SAMPLE_DIR / f"sample_{name}.csv").read_bytes()), f"sample_{name}.csv", restricted=True).id
               for name in ("invoices", "materials", "approvals")}
        view = None
        for order in (list(ids.values()), list(reversed(ids.values()))):
            view = run(service.assess(self.project, AssessCreate(table_ids=order, version=view.version if view else None), "local"))
            self.assertEqual({(link.left.column, link.right.column) for link in view.table_links}, {("invoice_number",) * 2, ("material_number",) * 2})
            used = lambda title: {c.table for c in self.item(view, title).columns}
            self.assertEqual(used("Approvals outside the approver's area"), set(ids.values()))
            self.assertEqual(used("Approver authority check"), {ids["invoices"], ids["approvals"]})
            partial = {i.title for i in view.items if i.kind == "analytic" and i.status != "feasible"}
            self.assertEqual(partial, {"Payments soon after vendor creation"})  # no table has the vendor's creation date
            self.assertEqual(used("Payments soon after vendor creation"), {ids["invoices"]})  # not the material's creation date

    @unittest.skipUnless(SAMPLE_DIR.exists(), "needs the frontend sample files")
    def test_the_sample_set_of_data_analytics_links_up(self) -> None:
        ids = [tables.upload(self.project, gzip.compress((SAMPLE_DIR / f"sample_{name}.csv").read_bytes()), f"sample_{name}.csv", restricted=True).id
               for name in ("suppliers", "bank_detail_changes", "orders_and_receipts", "invoices_and_payments")]
        view = run(service.assess(self.project, AssessCreate(table_ids=ids), "local"))
        self.assertEqual({t for link in view.table_links for t in (link.left.table, link.right.table)}, set(ids))
        self.assertEqual({(link.left.column, link.right.column) for link in view.table_links}, {("supplier_id",) * 2, ("purchase_order",) * 2})
        self.assertEqual(self.coverage(view)["t_dup"], "covered")

    @unittest.skipUnless(SAMPLE_DIR.exists(), "needs the frontend sample files")
    def test_the_expense_sample_set_links_up(self) -> None:
        names = ("expense_policy", "expense_claims", "exchange_rates", "expense_approvals", "approval_authority", "expense_payments")
        ids = [tables.upload(self.project, gzip.compress((SAMPLE_DIR / f"{name}.csv").read_bytes()), f"{name}.csv", restricted=True).id for name in names]
        view = run(service.assess(self.project, AssessCreate(table_ids=ids), "local"))
        self.assertEqual({t for link in view.table_links for t in (link.left.table, link.right.table)}, set(ids))

    def test_a_check_that_misses_nothing_is_possible_now(self) -> None:
        view = self.ai_assessment({"tests": [{"test": "T1", "relevance": "analytics"}], "analytics": [
            {"ref": "A1", "title": "Duplicates", "tests": ["T1"], "status": "partial", "columns": [{"table": "D1", "column": "amount"}]}]})
        self.assertEqual(self.item(view, "Duplicates").status, "feasible")

    def test_wide_tables_send_empty_columns_by_name_and_report_the_rest(self) -> None:
        header = ",".join(f"c{i}" for i in range(200))
        wide = self.upload("wide.csv", header, [",".join("x" if i < 160 else "" for i in range(200))])
        payload = inputs.tables_payload(inputs.build_context([wide], []))[0]
        self.assertEqual((len(payload["columns"]), len(payload["empty_columns"])), (150, 40))
        view = run(service.assess(self.project, AssessCreate(table_ids=[wide.id]), "local"))
        self.assertEqual(view.columns_left_out, {wide.id: 10})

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
        action = next(i for i in view.items if i.kind == "action")
        view = service.set_status(self.project, action.id, StatusUpdate(version=view.version, status="resolved"))
        self.assertEqual(next(i for i in view.items if i.id == action.id).request_status, "resolved")
        before = view.items
        view = service.retire_item(self.project, action.id, view.version)
        retired = next(i for i in view.items if i.id == action.id)
        self.assertTrue(retired.retired)
        self.assertEqual(retired.history[-1].op, "RETIRE")
        view = service.undo_removal(self.project, view.version)
        self.assertEqual(view.items, before)
        with self.assertRaises(Conflict):
            service.undo_removal(self.project, view.version)

    def test_removing_a_check_takes_along_what_only_served_it_and_undo_brings_all_back(self) -> None:
        view = self.assess()
        before = view.items
        check = self.item(view, "Same user creates and approves")
        served = {i.id for i in before if i.for_ids == [check.id]}
        self.assertEqual(len(served), 1)
        view = service.retire_item(self.project, check.id, view.version)
        self.assertEqual({i.id for i in view.items if i.retired}, served | {check.id})
        undone = service.undo_removal(self.project, view.version)
        self.assertEqual(undone.items, before)
        # Any other change ends the chance to undo, so nothing newer is overwritten.
        view = service.retire_item(self.project, check.id, undone.version)
        view = service.approve(self.project, ["t_lim"], view.version)
        self.assertEqual(view.undo, [])
        with self.assertRaises(Conflict):
            service.undo_removal(self.project, view.version)

    def test_a_request_that_also_serves_another_check_stays(self) -> None:
        view = self.assess()
        first, second = self.item(view, "Duplicate invoices"), self.item(view, "Same user creates and approves")
        view = service.add_item(self.project, ItemCreate(version=view.version, kind="action", content=ItemContent(
            test_ids=["t_dup"], title="Shared request", action_type="new_table", for_ids=[first.id, second.id])))
        view = service.retire_item(self.project, first.id, view.version)
        self.assertEqual(self.item(view, "Shared request").for_ids, [second.id])

    def test_plan_change_marks_the_assessment_stale(self) -> None:
        self.assess()
        planning = project_store.load_planning(self.project)
        planning.workstreams[0].objectives[0].risks[0].tests[0].title = "Renamed"
        project_store.save_planning(self.project, planning)
        self.assertEqual(service.view(self.project).stale_ids, ["t_dup"])
        view = service.approve(self.project, ["t_dup", "t_sod"], service.view(self.project).version)
        view = self.assess(version=view.version)
        self.assertEqual(view.stale_ids, ["t_dup"])  # approved for the old text, so a new run does not hide it

    # Running again

    def test_another_run_starts_from_zero_and_can_be_taken_back(self) -> None:
        first = self.assess()
        with self.assertRaises(Conflict):  # not without the version on screen
            self.assess()
        first = service.add_item(self.project, ItemCreate(version=first.version, kind="analytic", content=ItemContent(test_ids=["t_dup"], title="My own step")))
        view, prompt = self.ai({"tests": [{"test": "T1", "relevance": "analytics"}]},
                               lambda: service.assess(self.project, AssessCreate(table_ids=[self.invoices.id], version=first.version), "local"))
        self.assertNotIn("existing", prompt)
        self.assertNotIn("My own step", prompt)
        self.assertEqual([i.kind for i in view.items], ["scope"])
        self.assertEqual((view.previous_id, view.pending), (first.id, []))
        self.assertGreater(view.version, first.version)
        back = service.open_run(self.project, first.id, view.version)
        self.assertEqual((back.id, back.items), (first.id, first.items))
        self.assertEqual([[(r.number, r.id) for r in x.runs] for x in (view, back)], [[(2, view.id), (1, first.id)]] * 2)
        self.assertGreater(back.version, view.version)  # an old tab cannot write to it
        forward = service.open_run(self.project, view.id, back.version)
        self.assertEqual((forward.id, forward.items), (view.id, view.items))

    def test_every_run_stays_available(self) -> None:
        view = self.assess()
        self.assertEqual([r.number for r in view.runs], [1])
        for unknown in ("as_0000000000", "../assessment"):
            self.assertRaises(FileNotFoundError, service.open_run, self.project, unknown, view.version)
        first = view.id
        for _ in range(2):
            view = run(service.assess(self.project, AssessCreate(table_ids=[self.invoices.id], version=view.version), "local"))
        old = service.open_run(self.project, first, view.version)
        self.assertEqual((old.id, [r.number for r in old.runs], old.runs[0].id), (first, [3, 2, 1], view.id))
        newest = run(service.assess(self.project, AssessCreate(table_ids=[self.invoices.id], version=old.version), "local"))
        self.assertEqual(([r.number for r in newest.runs], newest.runs[0].id), ([4, 3, 2, 1], newest.id))

    def test_approved_tests_stay_as_they_are_when_new_data_is_added(self) -> None:
        view = self.assess()
        view = service.approve(self.project, ["t_dup", "t_sod"], view.version)
        before = {t: [i for i in view.items if t in i.test_ids] for t in ("t_dup", "t_sod")}
        approvals = tables.upload(self.project, gzip.compress(APPROVALS), "approvals.csv", restricted=False)
        view, prompt = self.ai({"tests": [{"test": "T1", "relevance": "not_analytics"}, {"test": "T2", "relevance": "not_analytics"}]},
                               lambda: service.assess(self.project, AssessCreate(table_ids=[self.invoices.id, approvals.id], version=view.version), "local"))
        self.assertNotIn('"title": "Test invoices for duplicates"', prompt)  # named as another test, not assessed
        self.assertEqual(view.test_ids, [i for i, _ in TESTS])  # the order of the plan
        coverage = {c.test_id: c for c in view.coverage}
        self.assertEqual([t for t, c in coverage.items() if c.approved], ["t_dup", "t_sod"])
        self.assertEqual((coverage["t_lim"].state, coverage["t_walk"].state), ("not_analytics", "not_analytics"))
        for test, items in before.items():
            now = {i.id: i for i in view.items if test in i.test_ids}
            self.assertEqual(set(now), {i.id for i in items})
            self.assertTrue(all((now[i.id].title, now[i.id].status, now[i.id].revision, now[i.id].approved_revision) == (i.title, i.status, i.revision, i.approved_revision) for i in items))
        self.assertEqual(sorted(view.new_data_ids), ["t_dup", "t_sod"])
        # Without its approval the test takes part in the next run.
        with self.assertRaisesRegex(ValueError, "approved test"):
            run(service.assess(self.project, AssessCreate(table_ids=view.table_ids, test_ids=["t_sod"], version=view.version), "local"))
        view = service.approve(self.project, ["t_sod"], view.version, approved=False)
        self.assertEqual([c.test_id for c in view.coverage if c.approved], ["t_dup"])
        settings.demo_mode = True
        view = run(service.assess(self.project, AssessCreate(table_ids=view.table_ids, version=view.version), "local"))
        self.assertEqual(self.item(view, "Same user creates and approves").status, "feasible")
        self.assertEqual(view.new_data_ids, ["t_dup"])

    def test_one_test_can_run_again_alone(self) -> None:
        view = self.assess()
        others = [i.id for i in view.items if "t_sod" not in i.test_ids]
        view, _ = self.ai({"tests": [{"test": "T1", "relevance": "not_analytics"}]},
                          lambda: service.assess(self.project, AssessCreate(table_ids=[self.invoices.id], test_ids=["t_sod"], version=view.version), "local"))
        self.assertEqual(len(view.coverage), len(TESTS))
        self.assertEqual(self.coverage(view)["t_sod"], "not_analytics")
        self.assertTrue(set(others) <= {i.id for i in view.items})
        view = service.approve(self.project, [i for i, _ in TESTS], view.version)
        with self.assertRaisesRegex(ValueError, "Every test is approved"):
            self.assess(version=view.version)

    def test_a_check_found_again_stays_one_check(self) -> None:
        answer = {"tests": [{"test": "T1", "relevance": "analytics"}, {"test": "T2", "relevance": "analytics"}],
                  "requirements": [{"ref": "R1", "test": "T1", "text": "Paid once"}, {"ref": "R2", "test": "T2", "text": "Within limits"}],
                  "analytics": [{"ref": "A1", "title": "Amounts", "requirements": ["R1", "R2"], "status": "partial", "columns": [{"table": "D1", "column": "amount"}]}],
                  "actions": [{"ref": "Q1", "title": "Ask", "type": "question", "for": ["A1"]}]}
        view = self.ai_assessment(answer)
        check = self.item(view, "Amounts").id
        view = service.approve(self.project, ["t_dup"], view.version)
        again = {**answer, "tests": answer["tests"][:1], "requirements": answer["requirements"][:1], "analytics": [{**answer["analytics"][0], "requirements": ["R1"]}]}
        view, _ = self.ai(again, lambda: service.assess(self.project, AssessCreate(table_ids=[self.invoices.id], test_ids=["t_lim"], version=view.version), "local"))
        amounts = [i for i in view.items if i.kind == "analytic"]
        self.assertEqual([(i.id, i.test_ids) for i in amounts], [(check, ["t_dup", "t_lim"])])
        requirements = {i.id: i.test_ids[0] for i in view.items if i.kind == "requirement"}
        self.assertEqual([requirements[r] for r in amounts[0].requirement_ids], ["t_dup", "t_lim"])
        self.assertEqual([i.for_ids for i in view.items if i.kind == "action"], [[check]])
        self.assertEqual({c.test_id: c.approved for c in view.coverage if c.test_id in ("t_dup", "t_lim")}, {"t_dup": True, "t_lim": False})

    # Change proposals

    def test_change_proposals_cannot_replace_unknown_or_other_items(self) -> None:
        view = self.assess()
        settings.demo_mode = False
        answer = {"changes": [
            {"op": "UPDATE", "kind": "analytic", "ref": "A99", "item": {"title": "x"}},
            {"op": "RETIRE", "kind": "requirement", "ref": "A1"},
            {"op": "ADD", "kind": "analytic", "ref": "N1", "item": {"title": "Duplicate invoices", "tests": ["T1"], "status": "uncertain"}},
            {"op": "DELETE", "kind": "analytic", "ref": "A1"},
            {"op": "UPDATE", "kind": "analytic", "ref": "A1", "item": {}},
            {"op": "ADD", "kind": "analytic", "ref": "N2", "item": {"title": "Contract prices", "tests": ["T2"], "status": "blocked"}},
            {"op": "ADD", "kind": "procedure", "ref": "N3", "item": {"title": "Inspect contracts", "tests": ["T2"], "type": "manual"}},
        ]}
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=FakeProvider(json.dumps(answer))):
            view = run(service.ask(self.project, AskAi(version=view.version, test_id="t_lim", request="add contract checks"), "local"))
        self.assertEqual([(c.op, c.content.title) for c in view.pending], [("ADD", "Contract prices")])
        self.assertIn("6 invalid", view.pending_summary)  # A1 belongs to another test, so it is out of reach too

    def test_a_test_with_a_check_that_can_run_is_partly_covered(self) -> None:
        view = self.ai_assessment({
            "tests": [{"test": "T1", "relevance": "analytics"}], "requirements": [{"ref": "R1", "test": "T1", "text": "Duplicates were paid back"}],
            "analytics": [{"ref": "A1", "title": "Duplicates", "tests": ["T1"], "status": "feasible", "columns": [{"table": "D1", "column": "amount"}]},
                          {"ref": "A2", "title": "Paid back", "tests": ["T1"], "requirements": ["R1"], "status": "blocked", "missing": ["credit notes"]}]})
        self.assertEqual(self.coverage(view)["t_dup"], "partly")

    def test_checks_that_fit_no_test_and_unused_tables_are_shown(self) -> None:
        approvals = tables.upload(self.project, gzip.compress(APPROVALS), "approvals.csv", restricted=False)
        settings.demo_mode = False
        answer = {
            "tables": [{"table": "D1", "risks": ["paid twice"]}, {"table": "D2", "unused": "D2 holds nothing for these tests."}],
            "tests": [{"test": "T1", "relevance": "analytics"}],
            "analytics": [{"ref": "A1", "title": "Duplicates", "tests": ["T1"], "status": "feasible", "columns": [{"table": "D1", "column": "amount"}]},
                          {"ref": "A2", "title": "Weekend postings", "tests": [], "status": "feasible", "columns": [{"table": "D1", "column": "posting_date"}]},
                          {"ref": "A3", "title": "Not possible", "tests": [], "status": "blocked", "missing": ["x"]}]}
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=FakeProvider(json.dumps(answer))):
            view = run(service.assess(self.project, AssessCreate(table_ids=[self.invoices.id, approvals.id]), "local"))
        self.assertEqual([x.title for x in view.extras], ["Weekend postings"])
        self.assertEqual(list(view.unused.values()), ["approvals.csv holds nothing for these tests."])
        self.assertEqual(self.coverage(view)["t_dup"], "covered")
        content = view.extras[0].model_copy(update={"test_ids": ["t_dup"]})
        view = service.add_item(self.project, ItemCreate(version=view.version, kind="analytic", content=content))
        self.assertEqual((view.extras, self.item(view, "Weekend postings").test_ids), ([], ["t_dup"]))

    def test_history_names_the_model_of_every_ai_change(self) -> None:
        view = self.assess()
        dup = self.item(view, "Duplicate invoices")
        self.assertEqual(dup.history[0].model, "deterministic-demo")
        settings.demo_mode = False
        fake = FakeProvider(json.dumps({"changes": [{"op": "UPDATE", "kind": "analytic", "ref": "A1", "item": {"title": dup.title, "priority": "low"}}]}))
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=fake):
            view = run(service.ask(self.project, AskAi(version=view.version, test_id="t_dup", request="lower the priority"), "local"))
        model = view.pending[0].model
        self.assertNotIn(model, ("", "deterministic-demo"))
        view = service.decide(self.project, ChangeDecision(version=view.version, accept=[c.id for c in view.pending]))
        changed = next(i for i in view.items if i.id == dup.id)
        self.assertEqual([h.model for h in changed.history], ["deterministic-demo", model])
        content = ItemContent(**changed.model_dump(include=set(ItemContent.model_fields)))
        view = service.update_item(self.project, dup.id, ItemUpdate(version=view.version, content=content.model_copy(update={"text": "Edited"})))
        self.assertEqual(next(i for i in view.items if i.id == dup.id).history[-1].model, "")

    def test_runs_saved_without_a_model_per_revision_show_the_model_of_the_run(self) -> None:
        self.assess()
        raw = store.load(self.project).model_dump()
        for item in raw["items"]:
            item["history"][0].pop("model")
        self.assertEqual({i.history[0].model for i in store._read(raw).items}, {"deterministic-demo"})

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

    def test_a_removed_table_leaves_only_this_project(self) -> None:
        other = project_store.create_project(AuditCreate(title="Other audit", description="Test")).id
        body = gzip.compress(b"a,b\n1,2\n")
        mine, theirs = (tables.upload(p, body, "x.csv", restricted=False).id for p in (self.project, other))
        with patch("app.features.data_analytics.store.handoffs", return_value=[Handoff(analytic_id="a", revision=1, assessment_id="s", title="", intent="", created_at="", tables=[{"id": mine, "name": "x.csv"}])]):
            self.assertRaises(ValueError, tables.remove, self.project, mine)
        from app.main import app
        client = TestClient(app)
        left = client.delete(f"/api/projects/{self.project}/data-analytics/tables/{mine}")
        self.assertEqual((left.status_code, mine in {t["id"] for t in left.json()}), (200, False))
        self.assertFalse(tables.is_stored(self.project, mine))
        self.assertIn(mine, tables.get_tables(self.project, [mine]))  # earlier results still know its columns
        self.assertRaises(FileNotFoundError, tables.register, self.project, [mine])
        self.assertTrue(tables.is_stored(other, theirs) and theirs in {t.id for t in tables.library(other)})
        self.assertEqual(client.delete(f"/api/projects/{self.project}/data-analytics/tables/{mine}").status_code, 404)
        tables.upload(self.project, body, "x.csv", restricted=False)
        self.assertIn(mine, {t.id for t in tables.library(self.project)})

    def test_no_prompt_names_a_topic(self) -> None:
        """The AI gets the audit and its data, never hints about one kind of audit. Examples count as hints too."""
        topic = re.compile(r"\b(vendor|supplier|invoice|purchas\w*|procure\w*|payment|expense|reimburs\w*|payroll|bank|employee|goods|receipt|three.way|onboarding|inventory|customer)s?\b", re.IGNORECASE)
        root = Path(__file__).resolve().parents[1] / "app"
        files = [*root.glob("features/**/prompts.py"), *root.glob("features/**/definitions.py"), root / "agents" / "prompt_defaults.py"]
        self.assertGreater(len(files), 5)
        for path in files:
            self.assertEqual([m[0] for m in topic.finditer(path.read_text())], [], path.relative_to(root))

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
