"""Prepare, approve, run and accept an analysis. The AI only writes steps. Nothing runs without an approval of exactly
those steps, and every number comes from the engine. A run works in the background and can be cancelled."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import threading
import uuid
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from app.features.data_analytics import store as assessment_store
from app.features.data_analytics import tables
from app.features.data_analytics.execution import engine, loading, store
from app.features.data_analytics.execution.demo import demo_steps
from app.features.data_analytics.execution.models import (
    Accept, Analysis, AnalysisView, Approval, Approve, Ask, Decide, Proposal, Rows, Run, SourceNote, SourceTable, State, Step, Workflow,
)
from app.features.data_analytics.execution.prompts import ask_prompts, prepare_prompts, repair
from app.features.data_analytics.models import Handoff, TableVersion
from app.features.data_analytics.normalize import clip
from app.features.data_analytics.service import Conflict, data_analytics_service
from app.store.project_store import project_store
from app.time_utils import utc_now

ATTEMPTS = 3
SAMPLE_ROWS = 10
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_live: dict[tuple[str, str], threading.Event] = {}  # runs working in this process; the event asks one to stop
_slots = threading.Semaphore(2)


class ExecutionService:
    # Reading

    def list(self, project_id: str) -> list[AnalysisView]:
        return [self._view(project_id, h) for h in self._definitions(project_id).values()]

    def get(self, project_id: str, analysis_id: str) -> AnalysisView:
        return self._view(project_id, self._definition(project_id, analysis_id))

    def rows(self, project_id: str, analysis_id: str, run_id: str, step: str, offset: int, limit: int) -> Rows:
        path, table, _ = self._result(project_id, analysis_id, run_id, step)
        columns, total, rows = engine.read_rows(path, table, offset, limit)
        return Rows(columns=columns, total=total, rows=[list(r) for r in rows])

    def csv(self, project_id: str, analysis_id: str, run_id: str) -> tuple[str, Iterator[str]]:
        path, table, title = self._result(project_id, analysis_id, run_id, "")
        name = re.sub(r"[^\w]+", "_", title, flags=re.ASCII).strip("_")[:80] or "result"
        return f"{name}.csv", _csv_lines(path, table)

    # Steps

    async def prepare(self, project_id: str, analysis_id: str, version: int, actor_id: str) -> AnalysisView:
        definition = self._definition(project_id, analysis_id)
        self._current(project_id, analysis_id, version)
        sources, schema = self._sources(project_id, definition)
        data = self._payload(project_id, definition, sources, schema)
        system, user = prepare_prompts(data)
        workflow, _ = await self._write_steps(project_id, actor_id, "prepare", definition, sources, schema, system, user)

        def apply(a: Analysis) -> None:
            self._replace(a, workflow)
        return self._write(project_id, definition, version, apply)

    async def ask(self, project_id: str, analysis_id: str, body: Ask, actor_id: str) -> AnalysisView:
        """The auditor's request as a proposal: new steps next to the current ones, until the auditor decides."""
        definition = self._definition(project_id, analysis_id)
        a = self._current(project_id, analysis_id, body.version)
        if not a.workflow:
            raise Conflict("Prepare the analysis first.")
        sources, schema = self._sources(project_id, definition)
        data = self._payload(project_id, definition, sources, schema)
        w = a.workflow
        data["current"] = {"explanation": w.explanation, "steps": [s.model_dump(include={"name", "title", "summary", "sql"}) for s in w.steps],
                           "population": w.population, "result": w.result, "assumptions": w.assumptions}
        if a.runs and a.runs[-1].workflow.hash == w.hash:
            data["last_run"] = self._run_payload(project_id, a, a.runs[-1])
        system, user = ask_prompts(data, body.request)
        workflow, change = await self._write_steps(project_id, actor_id, "refine", definition, sources, schema, system, user, w)

        def apply(a: Analysis) -> None:
            a.reply, a.proposal = "", None
            if workflow.hash == w.hash:
                a.reply = change or "The AI proposed no change."
            else:
                a.proposal = Proposal(request=body.request.strip(), change=change, workflow=workflow)
        return self._write(project_id, definition, body.version, apply)

    def decide(self, project_id: str, analysis_id: str, body: Decide) -> AnalysisView:
        def apply(a: Analysis) -> None:
            if not a.proposal:
                raise Conflict("There is no suggestion to decide on.")
            if body.accept:
                self._replace(a, a.proposal.workflow)
            a.proposal = None
        return self._write(project_id, self._definition(project_id, analysis_id), body.version, apply)

    # Approval and runs

    def approve(self, project_id: str, analysis_id: str, body: Approve, actor_id: str) -> AnalysisView:
        def apply(a: Analysis) -> None:
            if a.proposal:
                raise Conflict("Accept or reject the suggested change first.")
            if not a.workflow or body.hash != _hash(a.workflow):
                raise Conflict("The steps changed in the meantime. Reload to see the latest version.")
            a.approval = Approval(hash=body.hash, at=utc_now(), by=actor_id)
        definition = self._definition(project_id, analysis_id)
        view = self._write(project_id, definition, body.version, apply)
        return self.run(project_id, analysis_id, view.version) if body.run else view

    def run(self, project_id: str, analysis_id: str, version: int) -> AnalysisView:
        definition = self._definition(project_id, analysis_id)
        run_id = f"run_{uuid.uuid4().hex[:10]}"

        def apply(a: Analysis) -> None:
            if a.proposal:
                raise Conflict("Accept or reject the suggested change first.")
            # The hash is calculated again from the steps themselves, so no change can slip in under an old approval.
            if not a.workflow or not a.approval or a.approval.hash != _hash(a.workflow):
                raise Conflict("Approve the steps before you run them.")
            a.runs.append(Run(id=run_id, workflow=a.workflow, approval=a.approval, started_at=utc_now(), table_id=f"T-{uuid.uuid4().hex[:8].upper()}",
                              engine=f"SQLite {sqlite3.sqlite_version}"))
        stop = threading.Event()
        view = self._write(project_id, definition, version, apply, lambda: _live.__setitem__((project_id, run_id), stop))
        threading.Thread(target=self._work, args=(project_id, analysis_id, run_id, stop), daemon=True).start()
        return view

    def cancel(self, project_id: str, analysis_id: str) -> AnalysisView:
        definition = self._definition(project_id, analysis_id)
        for run in store.load(project_id, analysis_id).runs[-1:]:
            if stop := _live.get((project_id, run.id)):
                stop.set()
        return self._view(project_id, definition)

    def accept(self, project_id: str, analysis_id: str, body: Accept) -> AnalysisView:
        """The one official result of this check."""
        def apply(a: Analysis) -> None:
            run = next((r for r in a.runs if r.id == body.run_id), None)
            if not run or run.status != "completed":
                raise ValueError("Only a finished run can be accepted.")
            if body.accepted and (not a.workflow or run.workflow.hash != a.workflow.hash):
                raise Conflict("The steps changed after this run. Run them again first.")
            a.accepted_run_id, a.accepted_at = (run.id, utc_now()) if body.accepted else ("", "")
        return self._write(project_id, self._definition(project_id, analysis_id), body.version, apply)

    def _work(self, project_id: str, analysis_id: str, run_id: str, stop: threading.Event) -> None:
        run = next(r for r in store.load(project_id, analysis_id).runs if r.id == run_id)
        try:
            with _slots, engine.Workspace(stop.is_set) as space:
                w = run.workflow
                files = tables.get_tables(project_id, [t.id for t in w.tables])
                for source in w.tables:
                    if source.id not in files:
                        raise FileNotFoundError(source.file)
                    run.step = source.name
                    loaded = space.load(project_id, files[source.id], source.name, {c for t, c in w.text_columns if t == source.name})
                    run.counts[source.name] = loaded.rows
                    run.notes += [SourceNote(file=source.file, text=n) for n in loaded.notes]
                for step in w.steps:
                    run.step = step.name
                    self._save_run(project_id, analysis_id, run)
                    run.counts[step.name] = space.run(step)
                space.save(w.steps, store.result_path(project_id, analysis_id, run.id), run.table_id)
            run.status, run.step = "completed", ""
        except engine.Cancelled:
            run.status = "cancelled"
        except engine.StepError as exc:
            run.status, run.error = "failed", str(exc)
        except FileNotFoundError:
            run.status, run.error = "failed", "A file this analysis needs is no longer stored."
        except Exception as exc:  # the auditor must never see a run that seems to go on for ever
            run.status, run.error = "failed", f"The run stopped unexpectedly: {exc}"
        run.finished_at = utc_now()
        try:
            self._save_run(project_id, analysis_id, run)
        finally:
            _live.pop((project_id, run_id), None)

    def _save_run(self, project_id: str, analysis_id: str, run: Run) -> None:
        with _locks[project_id]:
            a = store.load(project_id, analysis_id)
            a.runs = [run if r.id == run.id else r for r in a.runs]
            a.version += 1
            store.save(project_id, a)

    # Helpers

    @staticmethod
    def _definitions(project_id: str) -> dict[str, Handoff]:
        """The latest version of every check that was sent here."""
        found: dict[str, Handoff] = {}
        for h in assessment_store.handoffs(project_id):
            if h.analytic_id not in found or h.revision >= found[h.analytic_id].revision:
                found[h.analytic_id] = h
        return found

    def _definition(self, project_id: str, analysis_id: str) -> Handoff:
        definition = self._definitions(project_id).get(analysis_id)
        if not definition:
            raise FileNotFoundError("This check was not sent to Analysis Execution.")
        return definition

    @staticmethod
    def _load(project_id: str, analysis_id: str) -> Analysis:
        a = store.load(project_id, analysis_id)
        for run in a.runs:
            if run.status == "running" and (project_id, run.id) not in _live:
                run.status, run.error = "failed", "The app was closed during this run. Run it again."
        return a

    def _view(self, project_id: str, definition: Handoff) -> AnalysisView:
        a = self._load(project_id, definition.analytic_id)
        changed = bool(a.workflow and a.workflow.analytic_revision != definition.revision)
        return AnalysisView(**a.model_dump(), definition=definition, state=_state(a), check_changed=changed)

    def _current(self, project_id: str, analysis_id: str, version: int) -> Analysis:
        a = self._load(project_id, analysis_id)
        if a.runs and a.runs[-1].status == "running":
            raise Conflict("The analysis is running. Wait for it or cancel it first.")
        if a.version != version:
            raise Conflict("The analysis changed in the meantime. Reload to see the latest version.")
        return a

    def _write(self, project_id: str, definition: Handoff, version: int, apply, before_save=lambda: None) -> AnalysisView:
        with _locks[project_id]:
            a = self._current(project_id, definition.analytic_id, version)
            apply(a)
            a.version += 1
            before_save()
            store.save(project_id, a)
        return self._view(project_id, definition)

    @staticmethod
    def _replace(a: Analysis, workflow: Workflow) -> None:
        """New steps: the old ones are kept, their approval and accepted result no longer count."""
        if a.workflow:
            a.earlier.append(a.workflow)
        a.workflow, a.proposal, a.reply = workflow, None, ""
        if a.approval and a.approval.hash != workflow.hash:
            a.approval = None
        accepted = next((r for r in a.runs if r.id == a.accepted_run_id), None)
        if accepted and accepted.workflow.hash != workflow.hash:
            a.accepted_run_id, a.accepted_at = "", ""

    def _result(self, project_id: str, analysis_id: str, run_id: str, step: str) -> tuple[Path, str, str]:
        definition = self._definition(project_id, analysis_id)
        run = next((r for r in store.load(project_id, analysis_id).runs if r.id == run_id and r.status == "completed"), None)
        path = store.result_path(project_id, analysis_id, run_id)
        if not run or not path.exists():
            raise FileNotFoundError("This result is not available.")
        steps = [s.name for s in run.workflow.steps]
        if step and step not in steps:
            raise FileNotFoundError("This step is not part of the run.")
        return path, step if step and step != steps[-1] else engine.RESULT, definition.title

    @staticmethod
    def _sources(project_id: str, definition: Handoff) -> tuple[list[SourceTable], dict[str, list[loading.Column]]]:
        """The tables of the check, with those that link them, each under a readable name for the SQL."""
        ids = list(dict.fromkeys([*(t["id"] for t in definition.tables), *(r.table for k in definition.links for r in (k.left, k.right))]))
        files: dict[str, TableVersion] = tables.get_tables(project_id, ids)
        missing = [t["name"] for t in definition.tables if t["id"] not in files or not tables.is_stored(project_id, t["id"])]
        if missing:
            raise ValueError(f"The file {missing[0] or 'of this check'} is no longer stored. Add it again in Coverage Assessment.")
        sources: list[SourceTable] = []
        schema: dict[str, list[loading.Column]] = {}
        for table_id in (i for i in ids if i in files):
            slug = re.sub(r"[^a-z0-9]+", "_", Path(files[table_id].name).stem.lower()).strip("_")[:30] or "table"
            slug = f"t_{slug}" if not slug[0].isalpha() or slug.startswith(("sqlite", "pragma")) or slug == engine.RESULT else slug
            name, n = slug, 2
            while name in schema:
                name, n = f"{slug}_{n}", n + 1
            sources.append(SourceTable(name=name, id=table_id, file=files[table_id].name))
            schema[name] = loading.read_columns(project_id, files[table_id], _keys(definition, table_id))
        return sources, schema

    @staticmethod
    def _payload(project_id: str, definition: Handoff, sources: list[SourceTable], schema: dict[str, list[loading.Column]]) -> dict[str, Any]:
        audit = project_store.get_project(project_id)
        assessment = assessment_store.load(project_id)
        files = tables.get_tables(project_id, [s.id for s in sources])
        names = {s.id: s.name for s in sources}
        sql = {(s.id, c.name): c.sql for s in sources for c in schema[s.name]}
        used = {(c.table, c.column) for c in definition.columns}
        described = []
        for s in sources:
            columns = []
            for info, c in zip(files[s.id].columns, schema[s.name]):
                if info.type == "empty":
                    continue
                columns.append({"name": c.sql, "type": c.type, "blank_percent": info.blank_percent, "distinct": info.distinct,
                                "examples": [v for v in (c.read(e) for e in info.examples) if v is not None]}
                               | ({"used_by_check": True} if (s.id, c.name) in used else {}))
            described.append({"name": s.name, "rows": files[s.id].rows, "columns": columns})
        return {
            "audit": {"title": audit.title, "description": audit.description,
                      "business_context": assessment.context if assessment and assessment.id == definition.assessment_id else ""},
            "check": {"title": definition.title, "what_it_does": definition.intent, "expected_result": definition.evidence,
                      "must_show": definition.requirements, "audit_tests": [t["title"] for t in definition.tests]},
            "tables": described,
            "links": [{"tables": [names[k.left.table], names[k.right.table]], "same_columns": True} if k.kind == "same_columns" else
                      {"tables": [names[k.left.table], names[k.right.table]], "columns": [sql[k.left.table, k.left.column], sql[k.right.table, k.right.column]],
                       "match_percent": k.match_percent} | ({"differ_in_leading_zeros": True} if k.ignore_zeros else {})
                      for k in definition.links if k.left.table in names and k.right.table in names],
        }

    @staticmethod
    def _run_payload(project_id: str, a: Analysis, run: Run) -> dict[str, Any]:
        data: dict[str, Any] = {"status": run.status, "rows_per_step": run.counts}
        if run.error:
            data["problem"] = {"step": run.step, "message": run.error}
        path = store.result_path(project_id, a.id, run.id)
        if run.status == "completed" and path.exists():
            columns, _, rows = engine.read_rows(path, engine.RESULT, 0, SAMPLE_ROWS)
            data["first_rows_of_the_result"] = [dict(zip(columns, (clip(v, 200) if isinstance(v, str) else v for v in r))) for r in rows]
        return data

    async def _write_steps(self, project_id: str, actor_id: str, op: str, definition: Handoff, sources: list[SourceTable],
                           schema: dict[str, list[loading.Column]], system: str, user: str, current: Workflow | None = None) -> tuple[Workflow, str]:
        """Asks for the steps and tries them on empty tables. The AI gets two more attempts when they do not work."""
        def demo() -> dict[str, Any]:
            if current:
                return {"change": "Demo mode has no AI, so it cannot change the steps.", "steps": [s.model_dump() for s in current.steps],
                        **current.model_dump(include={"explanation", "population", "result", "assumptions"})}
            ids = {s.id: s.name for s in sources}
            used: dict[str, list[str]] = defaultdict(list)
            for ref in definition.columns:
                used[ids[ref.table]] += [c.sql for c in schema[ids[ref.table]] if c.name == ref.column]
            return demo_steps(schema, used)

        prompt = user
        for attempt in range(ATTEMPTS):
            answer, _, model = await data_analytics_service.run_ai(project_id, actor_id, op, system, prompt, demo, [definition.analytic_id])
            try:
                return _workflow(answer, definition, sources, schema, model), clip(answer.get("change"), 600)
            except engine.StepError as exc:
                if attempt == ATTEMPTS - 1:
                    raise RuntimeError(f"the steps did not work after {ATTEMPTS} attempts. Last problem: {exc}") from exc
                prompt = repair(user, answer, exc.step, str(exc))
        raise AssertionError


def _keys(definition: Handoff, table_id: str) -> set[str]:
    return {r.column for k in definition.links if k.kind == "key" for r in (k.left, k.right) if r.table == table_id}


def _workflow(answer: dict[str, Any], definition: Handoff, sources: list[SourceTable], schema: dict[str, list[loading.Column]], model: str) -> Workflow:
    raw = answer.get("steps")
    steps = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip() for k in ("name", "title", "summary", "sql")):
            raise engine.StepError("", "Every step needs a name, a title, a summary and SQL.")
        steps.append(Step(name=item["name"].strip(), title=clip(item["title"], 120), summary=clip(item["summary"], 600), sql=item["sql"].strip().rstrip(";").strip()))
    steps = engine.check_steps(schema, steps)
    read = {i for s in steps for i in s.inputs}
    population = str(answer.get("population") or "").strip()
    if population not in read:
        raise engine.StepError("", "“population” must be the name of a table or step that the steps read.")
    assumptions = answer.get("assumptions")
    workflow = Workflow(
        analytic_revision=definition.revision, tables=[s for s in sources if s.name in read],
        text_columns=[[s.name, c] for s in sources if s.name in read for c in sorted(_keys(definition, s.id))],
        steps=steps, population=population, result="list" if answer.get("result") == "list" else "exceptions",
        explanation=clip(answer.get("explanation"), 600),
        assumptions=[clip(x, 300) for x in assumptions if isinstance(x, str) and x.strip()][:6] if isinstance(assumptions, list) else [],
        created_at=utc_now(), model=model)
    return workflow.model_copy(update={"hash": _hash(workflow)})


def _hash(workflow: Workflow) -> str:
    content = workflow.model_dump(exclude={"hash", "created_at", "model"})
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _state(a: Analysis) -> State:
    if a.runs and a.runs[-1].status == "running":
        return "running"
    if not a.workflow:
        return "to_prepare"
    if a.accepted_run_id:
        return "accepted"
    if not a.approval or a.approval.hash != a.workflow.hash or a.proposal:
        return "to_approve"
    last = a.runs[-1] if a.runs and a.runs[-1].workflow.hash == a.workflow.hash else None
    return {"completed": "check_result", "failed": "failed"}.get(last.status, "ready") if last else "ready"


def _csv_lines(path: Path, table: str) -> Iterator[str]:
    columns, total, _ = engine.read_rows(path, table, 0, 0)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    buffer.write("\ufeff")  # Excel then reads accents correctly
    writer.writerow(columns)
    for offset in range(0, total, 5000):
        writer.writerows([_plain(v) for v in row] for row in engine.read_rows(path, table, offset, 5000)[2])
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate()
    yield buffer.getvalue()


def _plain(value):
    """A text that starts like a formula must not be calculated when the file is opened in Excel."""
    return f"'{value}" if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


execution_service = ExecutionService()
