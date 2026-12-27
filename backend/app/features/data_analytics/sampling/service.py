"""Suggest and draw samples from accepted results. The AI only proposes a plan. A drawn sample is never changed: a new
plan makes a new version."""
from __future__ import annotations

import re
import secrets
import threading
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.features.data_analytics.execution import store as execution_store
from app.features.data_analytics.execution.models import AnalysisView, Rows, Run
from app.features.data_analytics.execution.service import execution_service
from app.features.data_analytics.normalize import clip
from app.features.data_analytics.sampling import excel, results, store
from app.features.data_analytics.sampling.models import (
    ColumnSummary, Create, Plan, Sample, SampleInfo, Sampling, SamplingView, Suggestion, Write,
)
from app.features.data_analytics.sampling.prompts import repair, suggest_prompts
from app.features.data_analytics.sampling.selection import ALGORITHM, MAX_SIZE, names, select
from app.features.data_analytics.service import Conflict, data_analytics_service
from app.store.project_store import project_store
from app.time_utils import utc_now

ATTEMPTS = 2
DEFAULT_SIZE = 25
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)


class SamplingService:
    def list(self, project_id: str) -> list[SamplingView]:
        """Every check with an accepted result, or with a sample from an earlier one."""
        views = [self._view(project_id, a) for a in execution_service.list(project_id)]
        return [v for v in views if v.run_id or v.samples]

    def get(self, project_id: str, check_id: str) -> SamplingView:
        return self._view(project_id, execution_service.get(project_id, check_id), detail=True)

    async def suggest(self, project_id: str, check_id: str, body: Write, actor_id: str) -> SamplingView:
        analysis = execution_service.get(project_id, check_id)
        run, path = self._accepted(project_id, analysis, body.run_id)
        self._current(project_id, check_id, body.version)
        columns, records = results.summary(path), _records(run)
        system, user = suggest_prompts(self._payload(project_id, analysis, run, columns))
        prompt = user
        for attempt in range(ATTEMPTS):
            answer, _, model = await data_analytics_service.run_ai(project_id, actor_id, "sample", system, prompt, lambda: _demo(columns, records), [check_id])
            try:
                plan = _plan(answer, columns, records, path)
                break
            except ValueError as exc:
                if attempt == ATTEMPTS - 1:
                    raise RuntimeError(f"the suggestion could not be used. {exc}") from exc
                prompt = repair(user, answer, str(exc))

        def apply(s: Sampling) -> None:
            s.suggestion = Suggestion(run_id=run.id, plan=plan, reason=clip(answer.get("reason"), 600), model=model, at=utc_now())
        return self._write(project_id, check_id, body, apply)

    def create(self, project_id: str, check_id: str, body: Create, actor_id: str) -> SamplingView:
        analysis = execution_service.get(project_id, check_id)
        run, path = self._accepted(project_id, analysis, body.run_id)
        plan = _checked(body.plan, results.summary(path), _records(run), path)
        by_chance = plan.method in ("random", "groups")
        plan.seed = (secrets.randbelow(1_000_000) if plan.seed is None else plan.seed) if by_chance else None
        ids, values = results.values(path, plan.columns)
        chosen, groups = select(ids, values, plan)

        def apply(s: Sampling) -> None:
            same = s.suggestion if s.suggestion and s.suggestion.run_id == run.id and _same(s.suggestion.plan, plan) else None
            s.samples.append(Sample(id=f"smp_{uuid.uuid4().hex[:10]}", number=len(s.samples) + 1, run_id=run.id, table_id=run.table_id, result=analysis.definition.title,
                                    plan=plan, algorithm=ALGORITHM, reason=same.reason if same else "", model=same.model if same else "", population=len(ids),
                                    groups=groups, created_at=utc_now(), by=actor_id, record_ids=chosen))
        return self._write(project_id, check_id, body, apply)

    def rows(self, project_id: str, check_id: str, sample_id: str, offset: int, limit: int) -> Rows:
        sample, path, _ = self._sample(project_id, check_id, sample_id)
        columns, rows = results.records(path, sample.record_ids[offset:offset + limit])
        return Rows(columns=columns, total=len(sample.record_ids), rows=[list(r) for r in rows])

    def excel(self, project_id: str, check_id: str, sample_id: str) -> tuple[str, bytes]:
        sample, path, analysis = self._sample(project_id, check_id, sample_id)
        columns, rows = results.records(path, sample.record_ids)
        name = re.sub(r"[^\w]+", "_", sample.result, flags=re.ASCII).strip("_")[:70] or "result"
        about = [("Audit", project_store.get_project(project_id).title), ("Check", sample.result),
                 ("Audit tests", "; ".join(t["title"] for t in analysis.definition.tests)), ("Sample version", str(sample.number)),
                 ("Records", f"{sample.plan.size:,} of {sample.population:,}"), ("How selected", describe(sample.plan)), ("Reason", sample.reason),
                 *(("Group", f"{g.value}: {g.selected:,} of {g.records:,}") for g in sample.groups),
                 ("Result table", sample.table_id), ("Method version", sample.algorithm), ("Selected on (UTC)", sample.created_at[:16].replace("T", " ")),
                 ("How to use", "Fill in the yellow columns of the sheet Sample. Keep Table ID and Record ID: they identify the record.")]
        return f"{name}_sample_{sample.number}.xlsx", excel.workbook(sample.table_id, columns, rows, [(k, v) for k, v in about if v])

    # Helpers

    def _view(self, project_id: str, a: AnalysisView, detail: bool = False) -> SamplingView:
        s = store.load(project_id, a.id)
        run = next((r for r in a.runs if r.id == a.accepted_run_id), None)
        path = execution_store.result_path(project_id, a.id, run.id) if run else None
        return SamplingView(
            id=a.id, version=s.version, title=a.definition.title, intent=a.definition.intent, tests=a.definition.tests,
            kind=run.workflow.result if run else "exceptions", run_id=run.id if run else "", records=_records(run) if run else 0,
            columns=list(results.summary(path)) if detail and path and path.exists() else [],
            suggestion=s.suggestion if run and s.suggestion and s.suggestion.run_id == run.id else None,
            samples=[SampleInfo(**x.model_dump(exclude={"record_ids"})) for x in s.samples])

    @staticmethod
    def _accepted(project_id: str, a: AnalysisView, run_id: str) -> tuple[Run, Path]:
        run = next((r for r in a.runs if r.id == a.accepted_run_id), None)
        if not run or run.id != run_id:
            raise Conflict("The accepted result changed in the meantime. Reload to see the latest version.")
        path = execution_store.result_path(project_id, a.id, run.id)
        if not path.exists():
            raise FileNotFoundError("This result is no longer stored. Run the analysis again.")
        if not _records(run):
            raise ValueError("The result has no records to choose from.")
        return run, path

    @staticmethod
    def _sample(project_id: str, check_id: str, sample_id: str) -> tuple[Sample, Path, AnalysisView]:
        analysis = execution_service.get(project_id, check_id)
        sample = next((x for x in store.load(project_id, check_id).samples if x.id == sample_id), None)
        path = execution_store.result_path(project_id, check_id, sample.run_id) if sample else None
        if not sample or not path or not path.exists():
            raise FileNotFoundError("This sample is not available.")
        return sample, path, analysis

    @staticmethod
    def _current(project_id: str, check_id: str, version: int) -> Sampling:
        s = store.load(project_id, check_id)
        if s.version != version:
            raise Conflict("The sample changed in the meantime. Reload to see the latest version.")
        return s

    def _write(self, project_id: str, check_id: str, body: Write, apply) -> SamplingView:
        with _locks[project_id]:
            s = self._current(project_id, check_id, body.version)
            self._accepted(project_id, execution_service.get(project_id, check_id), body.run_id)  # an AI call takes time
            apply(s)
            s.version += 1
            store.save(project_id, s)
        return self.get(project_id, check_id)

    @staticmethod
    def _payload(project_id: str, a: AnalysisView, run: Run, columns: tuple[ColumnSummary, ...]) -> dict[str, Any]:
        audit = project_store.get_project(project_id)

        def described(c: ColumnSummary) -> dict[str, Any]:
            data: dict[str, Any] = {"name": c.name, "filled": c.filled, "distinct": c.distinct}
            if c.number:
                data |= {"lowest": c.lowest, "highest": c.highest, "total": c.total} | ({"can_rank": True} if c.distinct > 1 else {})
            if c.groups:
                data |= {"can_group": True, "largest_groups": {clip(g.value, 80): g.records for g in c.groups[:10]}}
            return data
        return {
            "audit": {"title": audit.title, "description": audit.description},
            "check": {"title": a.definition.title, "what_it_does": a.definition.intent, "how_it_works": run.workflow.explanation,
                      "audit_tests": [t["title"] for t in a.definition.tests]},
            "result": {"records": _records(run), "most_groups": results.max_groups(_records(run)), "what_they_are": "possible exceptions" if run.workflow.result == "exceptions" else "a list, not only exceptions",
                       "records_checked": run.counts.get(run.workflow.population, 0), "columns": [described(c) for c in columns]},
        }


def describe(plan: Plan) -> str:
    """The plan in one sentence."""
    if plan.method == "all":
        return "Every record of the result."
    if plan.method == "highest":
        turns = " The columns took turns, each adding its highest record not chosen yet." if len(plan.columns) > 1 else ""
        return f"{plan.size:,} records with the highest values of {names(plan.columns)}.{turns} Chosen on purpose, so it says nothing about the other records."
    if plan.method == "random":
        return f"By chance, with seed {plan.seed}."
    share = "the same number from each group as far as possible" if plan.share == "equal" else "in proportion, at least one from each group if the size allows"
    return f"From the groups of {names(plan.columns)}{' together' if len(plan.columns) > 1 else ''}, {share}. By chance within a group, with seed {plan.seed}."


def _records(run: Run) -> int:
    return run.counts.get(run.workflow.steps[-1].name, 0)


def _same(a: Plan, b: Plan) -> bool:
    return a.model_dump(exclude={"seed"}) == b.model_dump(exclude={"seed"})


def _checked(plan: Plan, columns: tuple[ColumnSummary, ...], records: int, path: Path) -> Plan:
    """The plan with everything it does not need left out, or what is wrong with it."""
    chosen = list(dict.fromkeys(plan.columns)) if plan.method in ("highest", "groups") else []
    found = {c.name: c for c in columns}
    if plan.method == "highest" and not (chosen and all(n in found and found[n].number for n in chosen)):
        raise ValueError("Choose only columns with numbers, at least one.")
    if plan.method == "groups" and not (chosen and all(n in found and found[n].groups for n in chosen)):
        raise ValueError("Choose only columns that group the records, at least one.")
    if plan.method == "highest" and plan.size < len(chosen):
        raise ValueError(f"Choose at least {len(chosen)} records, one for each column.")
    if plan.method == "groups" and len(chosen) > 1 and (count := results.group_count(path, chosen)) > (most := results.max_groups(records)):
        raise ValueError(f"These columns make {count:,} groups together. This result can have up to {most}, so use fewer columns.")
    size = records if plan.method == "all" else plan.size
    if size > records:
        raise ValueError(f"The result has only {records:,} records.")
    if size > MAX_SIZE:
        raise ValueError(f"A sample can have up to {MAX_SIZE:,} records.")
    return Plan(method=plan.method, size=size, columns=chosen,
                share=plan.share if plan.method == "groups" else "proportional", seed=plan.seed)


def _plan(answer: dict[str, Any], columns: tuple[ColumnSummary, ...], records: int, path: Path) -> Plan:
    """The AI's answer as a plan. Its seed, if any, does not count."""
    if answer.get("method") not in ("all", "random", "highest", "groups"):
        raise ValueError("“method” must be all, random, highest or groups.")
    size = answer.get("size")
    if answer["method"] == "all":
        size = records
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise ValueError("“size” must be a whole number of at least 1.")
    chosen = answer.get("columns") or []
    if not isinstance(chosen, list) or not all(isinstance(c, str) for c in chosen):
        raise ValueError("“columns” must be a list of column names.")
    return _checked(Plan(method=answer["method"], size=size, columns=chosen, share="equal" if answer.get("share") == "equal" else "proportional"), columns, records, path)


def _demo(columns: tuple[ColumnSummary, ...], records: int) -> dict[str, Any]:
    if records <= DEFAULT_SIZE:
        return {"method": "all", "size": records, "reason": f"The result has {records} records, few enough to look at all of them."}
    column = next((c for c in columns if 2 <= len(c.groups) <= 10), None)
    if column:
        return {"method": "groups", "size": DEFAULT_SIZE, "columns": [column.name], "share": "proportional", "reason": f"Every group of “{column.name}” is looked at. Demo mode uses fixed rules, no AI."}
    return {"method": "random", "size": DEFAULT_SIZE, "reason": "Every record has the same chance. Demo mode uses fixed rules, no AI."}


sampling_service = SamplingService()
