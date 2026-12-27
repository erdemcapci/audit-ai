"""Analysis Execution: what a step may do, that nothing runs without its approval, and that the numbers are right."""
from __future__ import annotations

import asyncio
import gzip
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.features.data_analytics import store as assessment_store
from app.features.data_analytics import tables
from app.features.data_analytics.execution import engine, functions, loading, store
from app.features.data_analytics.execution.models import Accept, Approve, Ask, Decide, Step
from app.features.data_analytics.execution.service import execution_service as service
from app.features.data_analytics.models import ColumnInfo, ColumnRef, Handoff, TableLink, TableVersion
from app.features.data_analytics.service import Conflict
from app.llm.base import LLMResponse
from app.models import AuditCreate
from app.store.file_store import FileStore
from app.store.project_store import project_store

ORDERS = b"order_no,ordered_on,qty,buyer\n0010,03.01.2026,\"1.200,50\",anna\n0011,14.01.2026,\"5,00\",ben\n0012,31.01.2026,abc,\n" + b"".join(b"%04d,20.01.2026,\"7,00\",eva\n" % n for n in range(20, 40))
BILLS = b"bill,order_no,total\nB1,0010,100\nB2,0010,100\nB3,0099,=1+1\nB4,0012,50\n"
STEPS = [
    {"name": "joined", "title": "Match bills to orders", "summary": "Finds the order of every bill.",
     "sql": 'SELECT b.source_row AS "Row", b.bill AS "Bill", b.total AS "Total", o.order_no AS "Order" FROM bills b LEFT JOIN orders o ON o.order_no = b.order_no'},
    {"name": "without_order", "title": "Bills without an order", "summary": "Keeps the bills with no order.", "sql": 'SELECT * FROM joined WHERE "Order" IS NULL ORDER BY "Row"'},
]


def answer(steps=None, **extra) -> str:
    return json.dumps({"explanation": "Compares bills with orders.", "steps": steps or STEPS, "population": "bills", "result": "exceptions", "assumptions": ["Blank means none."], **extra})


class FakeProvider:
    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = True) -> LLMResponse:
        self.prompts.append(user_prompt)
        return LLMResponse(content=self.answers.pop(0), provider="fake", model="fake-1")


class EngineTests(unittest.TestCase):
    schema = {"t": [loading.Column("a", "a", "text"), loading.Column("b", "b", "number")], "u": [loading.Column("a", "a", "text")]}

    def check(self, *queries: str) -> list[Step]:
        return engine.check_steps(self.schema, [Step(name=f"s{i}", title="", summary="", sql=q) for i, q in enumerate(queries)])

    def test_the_graph_comes_from_what_each_query_reads(self) -> None:
        steps = self.check("WITH x AS (SELECT a FROM t) SELECT count(*) AS n FROM x JOIN u USING (a)", "SELECT n FROM s0")
        self.assertEqual([s.inputs for s in steps], [["t", "u"], ["s0"]])
        self.assertEqual(steps[1].columns, ["n"])

    def test_a_step_can_only_read(self) -> None:
        for query in ("ATTACH 'x.db' AS y", "PRAGMA table_info(t)", "SELECT * FROM pragma_table_info('t')", "SELECT * FROM sqlite_master", "CREATE TABLE z (a)",
                      "CREATE TEMP TABLE z (a)", "DELETE FROM t", "INSERT INTO t VALUES (1, 2, 3) RETURNING a", "UPDATE t SET a = 1", "DROP TABLE t",
                      "SELECT a FROM t; DELETE FROM t", "VACUUM INTO 'x.db'", "SELECT load_extension('x') AS x FROM t", "SELECT writefile('x', a) AS x FROM t", ""):
            with self.subTest(query), self.assertRaises(engine.StepError):
                self.check(query)

    def test_a_step_must_be_repeatable_and_complete(self) -> None:
        for query in ("SELECT random() AS r FROM t", "SELECT date('now') AS d FROM t", "SELECT date() AS d FROM t", "SELECT current_date AS d FROM t",
                      'SELECT "typo" FROM t', "SELECT t.a, u.a FROM t JOIN u ON t.a = u.a", "SELECT 1 AS one"):
            with self.subTest(query), self.assertRaises(engine.StepError):
                self.check(query)
        for wrong in ("clean_id(a) <> 'eur'", "clean_id(trim(a)) IN ('EUR', 'usd')", "'Yes' = clean_name(a)", "clean_name( a ) not in ('no', 'N/A')"):
            with self.subTest(wrong), self.assertRaisesRegex(engine.StepError, "never returns"):
                self.check(f"SELECT a FROM t WHERE {wrong}")
        for right in ("clean_id(a) <> 'EUR'", "lower(trim(a)) = 'eur'", "clean_name(a) IN ('yes', 'no')", "clean_id(a) = clean_id('eur')"):
            with self.subTest(right):
                self.check(f"SELECT a FROM t WHERE {right}")
        with self.assertRaisesRegex(engine.StepError, "No later step uses"):
            self.check("SELECT a FROM t", "SELECT a FROM u")
        with self.assertRaises(engine.StepError):
            self.check()

    def test_a_run_reads_only_the_tables_of_the_approved_step(self) -> None:
        with engine.Workspace(lambda: False) as space:
            for name in ("t", "u"):
                loading.create(space._writer, name, self.schema[name])
                space._known.add(name)
            space._writer.commit()
            with self.assertRaisesRegex(engine.StepError, "not allowed"):
                space.run(Step(name="s", title="", summary="", sql="SELECT a FROM u", inputs=["t"]))
            with self.assertRaisesRegex(engine.StepError, "not allowed"):  # SQLite itself does not ask about the second table here
                space.run(Step(name="s", title="", summary="", sql="SELECT count(*) AS n FROM t JOIN u USING (a)", inputs=["t"]))
            self.assertEqual(space.run(Step(name="s", title="", summary="", sql="SELECT a FROM u", inputs=["u"])), 0)

    def test_joins_on_cleaned_columns_use_an_index(self) -> None:
        with engine.Workspace(lambda: False) as space:
            for name in ("t", "u"):
                loading.create(space._writer, name, self.schema[name])
                space._known.add(name)
            space._writer.executemany("INSERT INTO t VALUES (?, ?, 1)", [(n, f"A-{n}") for n in range(5000)])
            space._writer.executemany("INSERT INTO u VALUES (?, ?)", [(n, f"a{n}") for n in range(5000)])
            space._writer.commit()
            sql = 'SELECT t.a, (SELECT count(*) FROM u WHERE clean_id(u."a") = clean_id(t.a)) AS n FROM t'
            with patch.object(engine, "STEP_SECONDS", 5):  # without an index: 25 million comparisons
                self.assertEqual(space.run(Step(name="s", title="", summary="", sql=sql, inputs=["t", "u"])), 5000)
            self.assertEqual(space._writer.execute("SELECT min(n), max(n) FROM s").fetchone(), (1, 1))
            with self.assertRaisesRegex(engine.StepError, "not allowed"):  # an index is no way around the approval
                space.run(Step(name="x", title="", summary="", sql=sql, inputs=["t"]))

    def test_time_and_rows_are_limited_and_a_run_can_be_stopped(self) -> None:
        endless = Step(name="s", title="", summary="", inputs=["t"], sql="WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT count(*) AS n FROM r, t")
        many = endless.model_copy(update={"sql": "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT n FROM r"})
        stop = threading.Event()
        with engine.Workspace(stop.is_set) as space:
            loading.create(space._writer, "t", self.schema["t"])
            space._writer.execute("INSERT INTO t VALUES (1, 'x', 1)")
            space._writer.commit()
            with patch.object(engine, "STEP_SECONDS", 0.2), self.assertRaisesRegex(engine.StepError, "longer than"):
                space.run(endless)
        with engine.Workspace(stop.is_set) as space, patch.object(engine, "MAX_ROWS", 10_000), self.assertRaisesRegex(engine.StepError, "more than"):
            space.run(many)
        with engine.Workspace(stop.is_set) as space:
            threading.Timer(0.2, stop.set).start()
            with self.assertRaises(engine.Cancelled):
                space.run(many.model_copy(update={"sql": many.sql.replace("SELECT n FROM r", "SELECT count(*) AS n FROM r")}))

    def test_functions(self) -> None:
        self.assertEqual(functions.clean_id(" 00-12 ab"), "12AB")
        self.assertEqual(functions.clean_id("000"), "0")
        self.assertEqual(functions.clean_name("  Müller & Co. "), "muller co")
        self.assertEqual(functions.days_between("2026-01-31 23:00:00", "2026-02-01"), 1)
        self.assertIsNone(functions.days_between("x", "2026-02-01"))
        self.assertEqual((functions.is_weekend("2026-01-03"), functions.is_weekend("2026-01-05")), (1, 0))
        self.assertEqual(functions.similarity("abc", "abc"), 100)


class LoadingTests(unittest.TestCase):
    def test_numbers_and_dates(self) -> None:
        self.assertEqual([loading.number(v, ".") for v in ("1,200.50", "7", "100-", "1.234,5", "abc")], [1200.5, 7, -100, None, None])
        self.assertEqual([loading.number(v, ",") for v in ("1.200,50", "-5,0", "1,200.50")], [1200.5, -5.0, None])
        self.assertEqual(loading.day("03.01.2026", True), "2026-01-03")
        self.assertEqual(loading.day("01/03/2026", False), "2026-01-03")
        self.assertEqual(loading.day("2026-01-03T10:05", True), "2026-01-03 10:05:00")
        self.assertIsNone(loading.day("31.02.2026", True))

    def columns(self, rows: list[list[str]], types: list[str], names: list[str], as_text: set[str] = frozenset()) -> dict[str, loading.Column]:
        table = TableVersion(id="0" * 64, name="x.csv", columns=[ColumnInfo(name=n, type=t) for n, t in zip(names, types)])
        with patch.object(tables, "rows", lambda *_: iter(rows)):
            return {c.name: c for c in loading.read_columns("p", table, set(as_text))}

    def test_identifiers_stay_text(self) -> None:
        found = self.columns([["12", "0012", "12", "12"]], ["number"] * 4, ["vendor_id", "code", "linked", "qty"], {"linked"})
        self.assertEqual({n: c.type for n, c in found.items()}, {"vendor_id": "text", "code": "text", "linked": "text", "qty": "number"})

    def test_the_form_of_dates_and_decimals_comes_from_the_values(self) -> None:
        found = self.columns([["01/13/2026", "01/02/2026", "1.234,50", "1.234", "20260103"]], ["date", "date", "number", "number", "number"], ["us", "open", "eu", "thousand", "compact"])
        self.assertFalse(found["us"].day_first)
        self.assertIn("day/month", found["open"].note)
        self.assertEqual(found["eu"].decimal, ",")
        self.assertTrue(found["thousand"].note)
        self.assertEqual(found["compact"].read("20260103"), "2026-01-03")

    def test_names_that_differ_only_in_case_stay_apart(self) -> None:
        self.assertEqual(loading.sql_names(["Amount", "amount", "source_row"]), ["Amount", "amount (2)", "source_row (2)"])


class ExecutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original = {k: getattr(settings, k) for k in ("projects_dir", "demo_mode", "deployment_mode", "agent_run_logs_enabled")}
        self.original_file_store = project_store.file_store
        settings.projects_dir = Path(self.temp_dir.name)
        settings.demo_mode = False
        settings.agent_run_logs_enabled = False
        project_store.file_store = FileStore(settings.projects_dir)
        self.project = project_store.create_project(AuditCreate(title="Audit", description="")).id
        self.orders = tables.upload(self.project, gzip.compress(ORDERS), "orders.csv", restricted=False)
        self.bills = tables.upload(self.project, gzip.compress(BILLS), "Bills.csv", restricted=False)
        self.send(1)

    def tearDown(self) -> None:
        project_store.file_store = self.original_file_store
        for key, value in self.original.items():
            setattr(settings, key, value)
        self.temp_dir.cleanup()

    def send(self, revision: int) -> None:
        link = TableLink(left=ColumnRef(table=self.bills.id, column="order_no"), right=ColumnRef(table=self.orders.id, column="order_no"), match_percent=60)
        records = assessment_store.handoffs(self.project)
        assessment_store.save_handoffs(self.project, [*records, Handoff(
            analytic_id="an_1", revision=revision, assessment_id="as_1", title="Bills without an order", intent="List them.", tests=[{"id": "t1", "title": "Test", "path": ""}],
            tables=[{"id": t.id, "name": t.name} for t in (self.bills, self.orders)], columns=[ColumnRef(table=self.bills.id, column="bill"), ColumnRef(table=self.orders.id, column="buyer")],
            links=[link], created_at="")])

    def prepare(self, *answers: str):
        provider = FakeProvider(*(answers or (answer(),)))
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=provider):
            return asyncio.run(service.prepare(self.project, "an_1", service.get(self.project, "an_1").version, "local")), provider

    def ask(self, a, reply: str):
        provider = FakeProvider(reply)
        with patch("app.features.data_analytics.service.get_llm_provider", return_value=provider):
            return asyncio.run(service.ask(self.project, "an_1", Ask(version=a.version, request="Change it"), "local")), provider

    def approve(self, a, run: bool = True):
        return service.approve(self.project, "an_1", Approve(version=a.version, hash=a.workflow.hash, run=run), "local")

    def wait(self):
        for _ in range(200):
            a = service.get(self.project, "an_1")
            if a.state != "running":
                return a
            time.sleep(0.02)
        self.fail("The run did not end.")

    def test_from_check_to_accepted_result(self) -> None:
        self.assertEqual(service.list(self.project)[0].state, "to_prepare")
        a, provider = self.prepare()
        self.assertEqual((a.state, a.runs), ("to_approve", []))
        self.assertNotIn("B3", provider.prompts[0].split("must_show")[0])
        self.assertEqual([s.inputs for s in a.workflow.steps], [["bills", "orders"], ["joined"]])
        self.approve(a)
        a = self.wait()
        run = a.runs[0]
        self.assertEqual((a.state, run.status), ("check_result", "completed"))
        self.assertEqual(run.counts, {"bills": 4, "orders": 23, "joined": 4, "without_order": 1})
        self.assertTrue(any("“qty”" in n.text and "abc" in n.text for n in run.notes))
        rows = service.rows(self.project, "an_1", run.id, "", 0, 50)
        self.assertEqual(rows.rows, [[f"{run.table_id}-0000001", 3, "B3", "=1+1", None]])
        self.assertEqual(service.rows(self.project, "an_1", run.id, "joined", 0, 2).total, 4)
        name, lines = service.csv(self.project, "an_1", run.id)
        self.assertEqual(name, "Bills_without_an_order.csv")
        self.assertIn("'=1+1", "".join(lines))
        a = service.accept(self.project, "an_1", Accept(version=a.version, run_id=run.id))
        self.assertEqual((a.state, a.accepted_run_id), ("accepted", run.id))

    def test_nothing_runs_without_an_approval_of_exactly_these_steps(self) -> None:
        a, _ = self.prepare()
        with self.assertRaises(Conflict):
            service.run(self.project, "an_1", a.version)
        with self.assertRaises(Conflict):
            service.approve(self.project, "an_1", Approve(version=a.version, hash="other", run=True), "local")
        a = self.approve(a, run=False)
        self.assertEqual((a.state, a.runs), ("ready", []))
        saved = store.load(self.project, "an_1")  # the steps are changed behind the approval, the stored hash is not
        saved.workflow.steps[1].sql = "SELECT * FROM joined"
        store.save(self.project, saved)
        with self.assertRaises(Conflict):
            service.run(self.project, "an_1", saved.version)

    def test_a_suggestion_changes_nothing_until_accepted_and_then_needs_a_new_approval(self) -> None:
        a, _ = self.prepare()
        self.approve(a)
        a = self.wait()
        a = service.accept(self.project, "an_1", Accept(version=a.version, run_id=a.runs[0].id))
        wider = [STEPS[0], {**STEPS[1], "sql": "SELECT * FROM joined"}]
        a, provider = self.ask(a, answer(wider, change="Shows all bills."))
        self.assertIn("first_rows_of_the_result", provider.prompts[0])
        self.assertEqual((a.workflow.steps[1].sql, a.proposal.change), (STEPS[1]["sql"], "Shows all bills."))
        with self.assertRaises(Conflict):
            service.run(self.project, "an_1", a.version)
        with self.assertRaises(Conflict):
            self.approve(a)
        a = service.decide(self.project, "an_1", Decide(version=a.version, accept=True))
        self.assertEqual((a.state, a.approval, a.accepted_run_id, len(a.earlier), len(a.runs)), ("to_approve", None, "", 1, 1))
        with self.assertRaises(Conflict):  # the old result no longer belongs to the steps
            service.accept(self.project, "an_1", Accept(version=a.version, run_id=a.runs[0].id))
        self.assertEqual(service.rows(self.project, "an_1", a.runs[0].id, "", 0, 50).total, 1)
        self.approve(a)
        a = self.wait()
        self.assertEqual(a.runs[1].counts["without_order"], 4)
        self.assertNotEqual(a.runs[0].table_id, a.runs[1].table_id)

    def test_an_answer_without_a_change_is_only_shown(self) -> None:
        a, _ = self.prepare()
        a = self.approve(a, run=False)
        a, _ = self.ask(a, answer(change="It already does."))
        self.assertEqual((a.reply, a.proposal, a.state), ("It already does.", None, "ready"))

    def test_the_ai_corrects_steps_that_do_not_work(self) -> None:
        broken = [{**STEPS[0], "sql": "SELECT nope FROM bills"}, STEPS[1]]
        a, provider = self.prepare(answer(broken), answer())
        self.assertIn("no such column: nope", provider.prompts[1])
        self.assertEqual(a.state, "to_approve")
        with self.assertRaisesRegex(RuntimeError, "3 attempts"):
            self.prepare(*[answer(broken)] * 3)
        with self.assertRaisesRegex(RuntimeError, "population"):
            self.prepare(*[answer(population="nowhere")] * 3)

    def test_failed_cancelled_and_interrupted_runs_say_so(self) -> None:
        a, _ = self.prepare()
        with patch.object(engine.Workspace, "run", side_effect=engine.StepError("joined", "Too long.")):
            self.approve(a)
            a = self.wait()
        self.assertEqual((a.state, a.runs[0].error, a.runs[0].step), ("failed", "Too long.", "joined"))
        with patch.object(engine.Workspace, "run", side_effect=engine.Cancelled):
            service.run(self.project, "an_1", a.version)
            a = self.wait()
        self.assertEqual((a.state, a.runs[1].status), ("ready", "cancelled"))
        saved = store.load(self.project, "an_1")
        saved.runs[1].status = "running"
        store.save(self.project, saved)
        a = service.get(self.project, "an_1")
        self.assertEqual((a.state, a.runs[1].error), ("failed", "The app was closed during this run. Run it again."))
        with self.assertRaises(ValueError):
            service.accept(self.project, "an_1", Accept(version=a.version, run_id=a.runs[0].id))

    def test_a_check_sent_again_is_marked(self) -> None:
        self.prepare()
        self.send(2)
        self.assertEqual([(v.id, v.check_changed) for v in service.list(self.project)], [("an_1", True)])

    def test_demo_mode_works_without_ai(self) -> None:
        settings.demo_mode = True
        a = asyncio.run(service.prepare(self.project, "an_1", 0, "local"))
        self.approve(a)
        self.assertEqual(self.wait().runs[0].status, "completed")

    def test_api(self) -> None:
        from app.main import app
        client = TestClient(app)
        root = f"/api/projects/{self.project}/data-analytics/analyses"
        a, _ = self.prepare()
        self.assertEqual(client.post(f"{root}/an_1/run", json={"version": a.version}).status_code, 409)
        self.assertEqual(client.get(f"{root}/other").status_code, 404)
        self.assertEqual(client.post(f"{root}/an_1/approve", json={"version": a.version, "hash": a.workflow.hash, "run": True}).json()["state"], "running")
        run = self.wait().runs[0]
        self.assertIn("attachment", client.get(f"{root}/an_1/runs/{run.id}/file").headers["content-disposition"])
        self.assertEqual(client.get(f"{root}/an_1/runs/{run.id}/rows", params={"step": "sqlite_master"}).status_code, 404)
        settings.deployment_mode = "hosted"
        with patch("app.store.project_store.project_store.get_project") as get:
            get.return_value.locked = True
            self.assertEqual(client.post(f"{root}/an_1/run", json={"version": a.version}).status_code, 423)


if __name__ == "__main__":
    unittest.main()
