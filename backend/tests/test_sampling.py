"""Sampling: the selection is exact and repeatable, the AI only proposes, and the Excel file holds what was selected."""
from __future__ import annotations

import asyncio
import io
import json
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.features.data_analytics import store as assessment_store
from app.features.data_analytics.execution import engine
from app.features.data_analytics.execution import store as execution_store
from app.features.data_analytics.execution.models import Analysis, Approval, Run, Step, Workflow
from app.features.data_analytics.models import Handoff
from app.features.data_analytics.sampling import excel
from app.features.data_analytics.sampling.models import Create, Plan, Write
from app.features.data_analytics.sampling.selection import select, shares
from app.features.data_analytics.sampling.service import describe, sampling_service as service
from app.features.data_analytics.service import Conflict
from app.llm.base import LLMResponse
from app.models import AuditCreate
from app.store.file_store import FileStore
from app.store.project_store import project_store

IDS = [f"T-1-{i:07d}" for i in range(1, 101)]
ROWS = [(f"{i:04d}", "=1+1" if i == 1 else f"Name & <{i}>", None if i == 100 else i * 1.5, "late" if i <= 60 else "early" if i <= 95 else None, "x") for i in range(1, 101)]

COLUMNS = ["Number", "Comments", "Amount", "Reason", "Same"]


class SelectionTests(unittest.TestCase):
    def test_random_is_repeatable_and_depends_on_the_seed(self) -> None:
        first, _ = select(IDS, [None] * 100, Plan(method="random", size=10, seed=7))
        self.assertEqual(first, select(IDS, [None] * 100, Plan(method="random", size=10, seed=7))[0])
        # Fixed on purpose: a change of the method would silently change samples that were already used.
        self.assertEqual([int(i[-7:]) for i in first], FIXED)
        self.assertEqual((len(set(first)), first), (10, sorted(first)))
        self.assertNotEqual(first, select(IDS, [None] * 100, Plan(method="random", size=10, seed=8))[0])
        other = [i.replace("T-1-", "T-2-") for i in IDS]  # the same result calculated again
        self.assertEqual([i[-7:] for i in select(other, [None] * 100, Plan(method="random", size=10, seed=7))[0]], [i[-7:] for i in first])

    def test_every_record_has_about_the_same_chance(self) -> None:
        hits = dict.fromkeys(IDS, 0)
        for seed in range(1000):
            for i in select(IDS, [None] * 100, Plan(method="random", size=10, seed=seed))[0]:
                hits[i] += 1
        self.assertTrue(all(55 < n < 150 for n in hits.values()), (min(hits.values()), max(hits.values())))

    def test_highest_takes_the_first_of_equal_values_and_no_blanks(self) -> None:
        plan = Plan(method="highest", size=3, columns=["v"])
        self.assertEqual(select(IDS[:6], [(5,), (None,), (9,), (5,), (5,), (-1,)], plan)[0], [IDS[0], IDS[2], IDS[3]])
        with self.assertRaisesRegex(ValueError, "Only 2 records"):
            select(IDS[:4], [(1,), (None,), (None,), (2,)], plan)

    def test_highest_of_several_columns_takes_turns(self) -> None:
        rows = [(9, 9), (8, None), (7, 1), (None, 8), (None, None), (1, 7)]
        plan = Plan(method="highest", size=4, columns=["a", "b"])
        # a: 1st; b: its 1st is chosen, so its 2nd; a: 2nd; b: 3rd
        self.assertEqual(select(IDS[:6], rows, plan)[0], [IDS[0], IDS[1], IDS[3], IDS[5]])
        self.assertEqual(len(select(IDS[:6], rows, plan.model_copy(update={"size": 5}))[0]), 5)
        with self.assertRaisesRegex(ValueError, "Only 5 records have a value in “a” or “b”"):
            select(IDS[:6], rows, plan.model_copy(update={"size": 6}))

    def test_groups_of_several_columns_are_their_combinations(self) -> None:
        rows = [("a", "x")] * 4 + [("a", None)] * 2 + [("b", "x")] * 3
        chosen, groups = select(IDS[:9], rows, Plan(method="groups", size=3, columns=["g", "h"], seed=1))
        self.assertEqual([(g.value, g.records, g.selected) for g in groups], [("a · x", 4, 1), ("b · x", 3, 1), ("a · (empty)", 2, 1)])
        self.assertEqual(len(chosen), 3)

    def test_a_plan_saved_with_one_column_still_loads(self) -> None:
        old = {"method": "groups", "size": 5, "column": "g", "share": "equal", "seed": 1}
        self.assertEqual(Plan.model_validate(old).columns, ["g"])
        self.assertEqual(Plan.model_validate({**old, "method": "random", "column": ""}).columns, [])

    def test_shares(self) -> None:
        self.assertEqual(shares([80, 15, 5], 20, False), [16, 3, 1])
        self.assertEqual(shares([970, 20, 10], 10, False), [8, 1, 1])  # small groups are not lost
        self.assertEqual(shares([50, 30, 2], 12, True), [5, 5, 2])
        self.assertEqual(shares([5, 4, 3, 2], 2, False), [1, 1, 0, 0])
        self.assertEqual(shares([3, 2], 5, True), [3, 2])

    def test_groups_count_blanks_as_a_group(self) -> None:
        chosen, groups = select(IDS[:10], [("a",)] * 6 + [("b",)] * 2 + [(None,), (" ",)], Plan(method="groups", size=5, columns=["g"], seed=1))
        self.assertEqual([(g.value, g.records, g.selected) for g in groups], [("a", 6, 3), ("(empty)", 2, 1), ("b", 2, 1)])
        self.assertEqual(len(set(chosen)), 5)

    def test_size_and_all(self) -> None:
        self.assertEqual(select(IDS, [None] * 100, Plan(method="all", size=100))[0], IDS)
        with self.assertRaisesRegex(ValueError, "only 100"):
            select(IDS, [None] * 100, Plan(method="random", size=101, seed=1))


class SamplingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original = {k: getattr(settings, k) for k in ("projects_dir", "demo_mode", "deployment_mode", "agent_run_logs_enabled")}
        self.original_file_store = project_store.file_store
        settings.projects_dir = Path(self.temp_dir.name)
        settings.demo_mode = False
        settings.agent_run_logs_enabled = False
        project_store.file_store = FileStore(settings.projects_dir)
        self.project = project_store.create_project(AuditCreate(title="Audit", description="")).id
        assessment_store.save_handoffs(self.project, [Handoff(analytic_id="an_1", revision=1, assessment_id="as_1", title="Late records", intent="List them.", tests=[{"id": "t1", "title": "Test", "path": ""}], created_at="")])
        self.accept("run_1")

    def tearDown(self) -> None:
        project_store.file_store = self.original_file_store
        for key, value in self.original.items():
            setattr(settings, key, value)
        self.temp_dir.cleanup()

    def accept(self, run_id: str, columns: list[str] = COLUMNS, rows: list[tuple] = ROWS) -> None:
        step = Step(name="last", title="", summary="", sql="", columns=columns)
        with engine.Workspace(lambda: False) as space:
            insert = engine._create(space._writer, "last", columns)
            space._writer.executemany(insert, rows)
            space._writer.commit()
            space.save([step], execution_store.result_path(self.project, "an_1", run_id), f"T-{run_id}")
        workflow = Workflow(analytic_revision=1, tables=[], steps=[step], population="last", hash="h")
        run = Run(id=run_id, status="completed", workflow=workflow, approval=Approval(hash="h", at="", by=""), started_at="", counts={"last": 100}, table_id=f"T-{run_id}")
        a = execution_store.load(self.project, "an_1")
        execution_store.save(self.project, Analysis(id="an_1", version=a.version + 1, workflow=workflow, runs=[*a.runs, run], accepted_run_id=run_id))

    def create(self, version: int, run_id: str = "run_1", **plan):
        return service.create(self.project, "an_1", Create(version=version, run_id=run_id, plan=Plan(**plan)), "local")

    def suggest(self, *answers: dict):
        prompts, left = [], [json.dumps(a) for a in answers]

        class Fake:
            async def generate(self, system, user, json_mode=True):
                prompts.append(user)
                return LLMResponse(content=left.pop(0), provider="fake", model="fake-1")
        s = service.get(self.project, "an_1")
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=Fake()):
            return asyncio.run(service.suggest(self.project, "an_1", Write(version=s.version, run_id=s.run_id), "local")), prompts

    def test_columns_say_what_they_can_be_used_for(self) -> None:
        s = service.get(self.project, "an_1")
        self.assertEqual([(c.name, c.number, len(c.groups)) for c in s.columns], [("Number", False, 0), ("Comments", False, 0), ("Amount", True, 0), ("Reason", False, 3), ("Same", False, 0)])
        self.assertEqual([c.columns for c in service.list(self.project)], [[]])

    def test_a_new_selection_is_a_new_version(self) -> None:
        s = self.create(0, method="random", size=10)
        self.assertIsNotNone(s.samples[0].plan.seed)
        first = service.rows(self.project, "an_1", s.samples[0].id, 0, 50)
        self.assertEqual((first.total, first.columns[0]), (10, "Record ID"))
        s = self.create(s.version, method="highest", size=3, columns=["Amount"], seed=5)
        self.assertEqual(([x.number for x in s.samples], s.samples[1].plan.seed), ([1, 2], None))
        self.assertEqual([r[1] for r in service.rows(self.project, "an_1", s.samples[1].id, 0, 50).rows], ["0097", "0098", "0099"])
        self.assertEqual([r[1] for r in service.rows(self.project, "an_1", s.samples[1].id, 2, 50).rows], ["0099"])
        self.assertEqual(service.rows(self.project, "an_1", s.samples[0].id, 0, 50), first)
        with self.assertRaises(Conflict):
            self.create(0, method="all", size=1)

    def test_a_plan_that_cannot_work_is_refused(self) -> None:
        for plan in ({"method": "highest", "size": 3, "columns": ["Reason"]}, {"method": "groups", "size": 3, "columns": ["Number"]}, {"method": "groups", "size": 3, "columns": ["nope"]}, {"method": "random", "size": 101}):
            with self.subTest(plan), self.assertRaises(ValueError):
                self.create(0, **plan)
        self.assertEqual(service.get(self.project, "an_1").samples, [])

    def test_several_columns(self) -> None:
        both = {"method": "groups", "size": 12, "columns": ["Reason", "Side"], "share": "equal", "reason": "Both matter."}
        rows = [(*r[:4], f"side {i % 2}", f"code {i % 25}", i % 7) for i, r in enumerate(ROWS)]
        self.accept("run_2", ["Number", "Comments", "Amount", "Reason", "Side", "Code", "Days"], rows)
        s, prompts = self.suggest({**both, "columns": ["Reason", "Code"]}, both)  # 3 × 25 groups are too many
        self.assertRegex(prompts[1], r"These columns make \d+ groups together\. This result can have up to 50")
        self.assertIn('"most_groups": 50', prompts[0])
        self.assertEqual(s.suggestion.plan.columns, ["Reason", "Side"])
        s = self.create(s.version, "run_2", method="groups", size=12, columns=["Reason", "Side", "Side"], share="equal")
        self.assertEqual((s.samples[0].reason, [g.selected for g in s.samples[0].groups]), ("Both matter.", [2] * 6))
        s = self.create(s.version, "run_2", method="highest", size=4, columns=["Amount", "Days"])
        self.assertEqual(s.samples[1].plan.columns, ["Amount", "Days"])
        self.assertIn("took turns", describe(s.samples[1].plan))
        for plan in ({"method": "highest", "size": 1, "columns": ["Amount", "Days"]}, {"method": "highest", "size": 5, "columns": ["Amount", "Reason"]}, {"method": "groups", "size": 5, "columns": []}):
            with self.subTest(plan), self.assertRaises(ValueError):
                self.create(s.version, "run_2", **plan)

    def test_a_new_result_keeps_the_old_sample(self) -> None:
        s = self.create(0, method="random", size=10, seed=3)
        old = service.rows(self.project, "an_1", s.samples[0].id, 0, 50)
        self.accept("run_2")
        now = service.get(self.project, "an_1")
        self.assertEqual((now.run_id, now.samples[0].run_id), ("run_2", "run_1"))
        self.assertEqual(service.rows(self.project, "an_1", s.samples[0].id, 0, 50), old)
        with self.assertRaises(Conflict):  # the auditor still saw the old result
            self.create(s.version, method="random", size=10)
        again = self.create(s.version, "run_2", method="random", size=10, seed=3)
        self.assertEqual([r[1:] for r in service.rows(self.project, "an_1", again.samples[1].id, 0, 50).rows], [r[1:] for r in old.rows])

    def test_the_ai_only_proposes(self) -> None:
        good = {"method": "groups", "size": 12, "columns": ["Reason"], "share": "equal", "reason": "Each reason needs a look.", "seed": 4}
        s, prompts = self.suggest({**good, "columns": ["Amount"]}, good)
        self.assertEqual((len(prompts), s.samples, s.suggestion.plan.seed, s.suggestion.plan.share), (2, [], None, "equal"))
        self.assertIn("group the records", prompts[1])
        self.assertNotIn("Name &", prompts[0])  # values of single records are not sent
        s = self.create(s.version, method="groups", size=12, columns=["Reason"], share="equal")
        self.assertEqual((s.samples[0].reason, s.samples[0].model), ("Each reason needs a look.", "fake-1"))
        self.assertEqual([(g.value, g.selected) for g in s.samples[0].groups], [("late", 4), ("early", 4), ("(empty)", 4)])
        s = self.create(s.version, method="groups", size=9, columns=["Reason"], share="equal")
        self.assertEqual(s.samples[1].reason, "")  # the auditor's own plan
        with self.assertRaisesRegex(RuntimeError, "only 100 records"):
            self.suggest({**good, "size": 500}, {**good, "size": 500})

    def test_excel(self) -> None:
        s = self.create(0, method="all", size=1)
        name, content = service.excel(self.project, "an_1", s.samples[0].id)
        self.assertEqual(name, "Late_records_sample_1.xlsx")
        with zipfile.ZipFile(io.BytesIO(content)) as book:
            for part in book.namelist():
                ElementTree.fromstring(book.read(part))
            sheet = book.read("xl/worksheets/sheet1.xml").decode()
            about = book.read("xl/worksheets/sheet2.xml").decode()
        self.assertEqual((sheet.count("<row "), "<f>" in sheet), (101, False))
        ns = {"m": excel._MAIN}
        cells = [["".join(c.itertext()) for c in r] for r in ElementTree.fromstring(sheet).findall(".//m:row", ns)]
        self.assertEqual(cells[0], ["Table ID", "Record ID", "Number", "Comments (result)", "Amount", "Reason", "Same", "Review Status", "Review Conclusion", "Comments"])
        self.assertEqual(cells[1], ["T-run_1", "T-run_1-0000001", "0001", "=1+1", "1.5", "late", "x", "Not Reviewed", "", ""])
        self.assertRegex(sheet, re.escape('sqref="H2:H101"><formula1>"Not Reviewed,'))
        self.assertIn("Every record of the result.", about)

    def test_excel_cells(self) -> None:
        self.assertEqual([excel._name(i) for i in (0, 25, 26, 701, 702)], ["A", "Z", "AA", "ZZ", "AAA"])
        self.assertIn('t="inlineStr"', excel._cell("A1", 1234567890123456789, 0))
        self.assertIn("<v>-5</v>", excel._cell("A1", -5, 0))
        self.assertNotIn("\x00", excel._cell("A1", "a\x00b", 0))

    def test_api_and_showcase(self) -> None:
        from app.main import app
        client = TestClient(app)
        root = f"/api/projects/{self.project}/data-analytics/samples"
        self.assertEqual(client.get(root).json()[0]["records"], 100)
        made = client.post(f"{root}/an_1", json={"version": 0, "run_id": "run_1", "plan": {"method": "random", "size": 5}})
        self.assertEqual(made.status_code, 200)
        self.assertNotIn("record_ids", made.text)
        sample = made.json()["samples"][0]["id"]
        self.assertEqual(client.get(f"{root}/an_1/{sample}/rows").json()["total"], 5)
        self.assertEqual(client.get(f"{root}/an_1/{sample}/file").content[:2], b"PK")
        self.assertEqual(client.get(f"{root}/an_1/smp_no/file").status_code, 404)
        self.assertEqual(client.post(f"{root}/an_1", json={"version": 0, "run_id": "run_1", "plan": {"method": "all", "size": 1}}).status_code, 409)
        settings.deployment_mode = "hosted"
        audit = project_store.get_project(self.project)
        with patch.object(project_store, "get_project", return_value=audit.model_copy(update={"locked": True})):
            self.assertEqual(client.post(f"{root}/an_1", json={"version": 1, "run_id": "run_1", "plan": {"method": "all", "size": 1}}).status_code, 423)


FIXED = [3, 29, 36, 67, 69, 70, 74, 87, 93, 97]

if __name__ == "__main__":
    unittest.main()
