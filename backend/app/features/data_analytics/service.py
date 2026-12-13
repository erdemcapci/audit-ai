"""Coverage assessment operations. The AI only proposes: a first assessment creates unapproved items, later
calls create change proposals. Only the auditor's decisions change items, and every write checks the version."""
from __future__ import annotations

import threading
import uuid
from collections import defaultdict
from typing import Any

from app.config import settings
from app.features.data_analytics import store, tables
from app.features.data_analytics.coverage import affected, is_approved, test_coverage, totals
from app.features.data_analytics.demo import demo_ask, demo_assess, demo_reassess
from app.features.data_analytics.inputs import build_context, payload
from app.features.data_analytics.models import (
    FEASIBILITY, AssessCreate, Assessment, AssessmentView, AskAi, Change, ChangeDecision, Event, Handoff, HandoffCreate,
    Item, ItemContent, ItemCreate, ItemRevision, ItemUpdate, PlanTestView, Reassess, StatusUpdate, TableVersion,
)
from app.features.data_analytics.normalize import assessment as normalize_assessment
from app.features.data_analytics.normalize import changes as normalize_changes
from app.features.data_analytics.normalize import clean_links, clip, make_item, new_id
from app.features.data_analytics.plan import PlanTest, fingerprint, plan_tests
from app.features.data_analytics.prompts import ask_prompts, assess_prompts, reassess_prompts
from app.llm.json_utils import parse_or_warn
from app.llm.router import get_llm_provider
from app.models import AgentState
from app.services.agent_run_log_service import agent_run_log_service
from app.store.project_store import project_store
from app.time_utils import utc_now

LOG_AGENTS = {
    "assess": AgentState(id="coverage_assessment", type="coverage_assessment", title="Data analytics: coverage assessment", prompt=""),
    "reassess": AgentState(id="coverage_reassessment", type="coverage_reassessment", title="Data analytics: reassessment", prompt=""),
    "ask": AgentState(id="coverage_request", type="coverage_request", title="Data analytics: auditor request", prompt=""),
}
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)


class Conflict(Exception):
    """The assessment changed since the client read it, or the request does not fit its state."""


class DataAnalyticsService:
    # Reading

    def view(self, project_id: str) -> AssessmentView | None:
        assessment = store.load(project_id)
        return self._view(project_id, assessment) if assessment else None

    def _view(self, project_id: str, assessment: Assessment) -> AssessmentView:
        plan = {t.id: t for t in plan_tests(project_store.load_planning(project_id))}
        in_plan = [plan[t] for t in assessment.test_ids if t in plan]
        selected = tables.get_tables(project_id, assessment.table_ids)
        return AssessmentView(
            **assessment.model_dump(),
            tables=[selected[t] for t in assessment.table_ids if t in selected],
            missing_table_ids=[t for t in assessment.table_ids if not tables.is_stored(project_id, t)],
            tests=[PlanTestView(id=t.id, title=t.title, path=t.path, workstream=t.workstream) if t else
                   PlanTestView(id=test_id, title="Removed from the audit plan", path="", workstream="", in_plan=False)
                   for test_id, t in ((tid, plan.get(tid)) for tid in assessment.test_ids)],
            coverage=[test_coverage(assessment.items, t.id) for t in in_plan],
            totals=totals(assessment.items, [test_coverage(assessment.items, t.id) for t in in_plan]),
            stale=fingerprint(in_plan) != assessment.plan_fingerprint,
            affected_ids=affected(assessment.items, assessment.table_ids),
            handed_off={h.analytic_id: h.revision for h in store.handoffs(project_id)},
            archived=len(store.archived(project_id)),
        )

    def archived(self, project_id: str) -> list[dict[str, Any]]:
        return store.archived(project_id)

    def handoffs(self, project_id: str) -> list[Handoff]:
        return store.handoffs(project_id)

    # AI operations

    async def assess(self, project_id: str, body: AssessCreate, actor_id: str) -> AssessmentView:
        current = store.load(project_id)
        if current and not body.fresh:
            raise Conflict("An assessment already exists. Reassess it with new data, or start a fresh assessment.")
        if current and current.pending:
            raise Conflict("Accept or reject the proposed changes before starting a fresh assessment.")
        selected = tables.register(project_id, body.table_ids)
        tests = self._scope(project_id, body.test_ids)
        ctx = build_context(selected, tests)
        data = payload(ctx, project_store.get_project(project_id), body.context, with_items=False)
        system, user = assess_prompts(data)
        answer, provider, model = await self._run(project_id, actor_id, "assess", system, user, lambda: demo_assess(ctx), body.table_ids)
        summary, items = normalize_assessment(answer, ctx)
        now = utc_now()
        assessment = Assessment(id=f"as_{uuid.uuid4().hex[:10]}", created_at=now, updated_at=now, plan_fingerprint=fingerprint(tests),
                                table_ids=body.table_ids, test_ids=[t.id for t in tests], context=body.context, items=items,
                                provider=provider, model=model, demo=settings.demo_mode, summary=summary,
                                events=[Event(at=now, op="assess", summary=f"Assessed {len(tests)} tests with {len(selected)} tables.")])
        with _locks[project_id]:
            latest = store.load(project_id)
            if (latest.id if latest else None) != (current.id if current else None) or (latest and current and latest.version != current.version):
                raise Conflict("The assessment changed while the AI was working. Reload and try again.")
            if current:
                store.archive(project_id, current)
            store.save(project_id, assessment)
        return self._view(project_id, assessment)

    async def reassess(self, project_id: str, body: Reassess, actor_id: str) -> AssessmentView:
        current = self._current(project_id, body.version)
        if current.pending:
            raise Conflict("Accept or reject the proposed changes first.")
        selected = tables.register(project_id, body.table_ids)
        tests = self._scope(project_id, current.test_ids, keep_missing=True)
        ctx = build_context(selected, tests, current.items)
        new = [t.name for t in selected if t.id not in current.table_ids]
        removed = [t.name for t in tables.get_tables(project_id, current.table_ids).values() if t.id not in body.table_ids]
        system, user = reassess_prompts(payload(ctx, project_store.get_project(project_id), current.context, with_items=True), new, removed)
        answer, provider, model = await self._run(project_id, actor_id, "reassess", system, user, lambda: demo_reassess(ctx), body.table_ids)
        summary, proposed, rejected = normalize_changes(answer, ctx, current.items)

        def apply(a: Assessment) -> str:
            a.table_ids = body.table_ids
            a.pending, a.pending_source = proposed, "reassessment"
            a.pending_summary = summary + (f" {rejected} invalid suggestions were left out." if rejected else "")
            a.provider, a.model = provider, model
            return f"Reassessed with {len(selected)} tables: {len(proposed)} changes proposed."
        return self._write(project_id, body.version, "reassess", apply)

    async def ask(self, project_id: str, body: AskAi, actor_id: str) -> AssessmentView:
        current = self._current(project_id, body.version)
        if current.pending:
            raise Conflict("Accept or reject the proposed changes first.")
        if body.test_id not in current.test_ids:
            raise ValueError("This test is not part of the assessment.")
        selected = [t for t in tables.get_tables(project_id, current.table_ids).values()]
        tests = self._scope(project_id, current.test_ids, keep_missing=True)
        ctx = build_context(selected, tests, current.items)
        alias = ctx.test_alias(body.test_id)
        request = clip(body.request, 1000)
        system, user = ask_prompts(payload(ctx, project_store.get_project(project_id), current.context, with_items=True), alias, request)
        answer, provider, model = await self._run(project_id, actor_id, "ask", system, user, lambda: demo_ask(ctx, alias, request), [body.test_id])
        summary, proposed, rejected = normalize_changes(answer, ctx, current.items, only_test=body.test_id)

        def apply(a: Assessment) -> str:
            a.pending, a.pending_source = proposed, f"request:{body.test_id}"
            a.pending_summary = summary + (f" {rejected} invalid suggestions were left out." if rejected else "")
            return f"Auditor request: “{clip(request, 80)}”: {len(proposed)} changes proposed."
        return self._write(project_id, body.version, "ask", apply)

    # Auditor decisions

    def decide(self, project_id: str, body: ChangeDecision) -> AssessmentView:
        def apply(a: Assessment) -> str:
            by_id = {c.id: c for c in a.pending}
            unknown = [c for c in body.accept + body.reject if c not in by_id]
            if unknown:
                raise ValueError("Unknown proposed change.")
            applied, skipped = 0, 0
            for change_id in body.accept:
                if self._apply_change(a, by_id[change_id]):
                    applied += 1
                else:
                    skipped += 1
            decided = set(body.accept) | set(body.reject)
            a.pending = [c for c in a.pending if c.id not in decided]
            if not a.pending:
                a.pending_source, a.pending_summary = "", ""
            clean_links(a.items)
            return f"Accepted {applied} and rejected {len(body.reject)} proposed changes" + (f"; {skipped} were out of date and skipped." if skipped else ".")
        return self._write(project_id, body.version, "decide", apply)

    def _apply_change(self, a: Assessment, change: Change) -> bool:
        items = {i.id: i for i in a.items}
        now = utc_now()
        if change.op == "ADD":
            if change.item_id in items or not change.content:
                return False
            a.items.append(make_item(change.item_id, change.kind, change.content, "ai", change.reason))
            return True
        item = items.get(change.item_id)
        if not item or item.retired or item.revision != change.base_revision:
            return False  # changed since the proposal; never applied blindly
        if change.op == "RETIRE":
            item.retired = True
            item.history.append(ItemRevision(revision=item.revision, op="RETIRE", source="ai", reason=change.reason, at=now, content=_content(item)))
            return True
        self._revise(item, change.content, "ai", change.reason)
        return True

    def add_item(self, project_id: str, body: ItemCreate) -> AssessmentView:
        def apply(a: Assessment) -> str:
            if body.kind == "scope" and any(i.kind == "scope" and not i.retired and i.test_ids == body.content.test_ids for i in a.items):
                raise ValueError("This test already has a scope item.")
            content = self._checked(project_id, a, body.kind, body.content)
            a.items.append(make_item(new_id(body.kind), body.kind, content, "auditor", "Added by the auditor."))
            return f"Added {body.kind} “{clip(content.title or content.text, 60)}”."
        return self._write(project_id, body.version, "add", apply)

    def update_item(self, project_id: str, item_id: str, body: ItemUpdate) -> AssessmentView:
        def apply(a: Assessment) -> str:
            item = self._item(a, item_id)
            content = self._checked(project_id, a, item.kind, body.content)
            if content == _content(item):
                return "No change."
            self._revise(item, content, "auditor", body.reason or "Edited by the auditor.")
            return f"Edited “{clip(item.title or item.text, 60)}” (revision {item.revision})."
        return self._write(project_id, body.version, "edit", apply)

    def retire_item(self, project_id: str, item_id: str, version: int) -> AssessmentView:
        def apply(a: Assessment) -> str:
            item = self._item(a, item_id)
            item.retired = True
            item.history.append(ItemRevision(revision=item.revision, op="RETIRE", source="auditor", reason="Removed by the auditor.", at=utc_now(), content=_content(item)))
            clean_links(a.items)
            return f"Removed “{clip(item.title or item.text, 60)}”; its history is kept."
        return self._write(project_id, version, "retire", apply)

    def approve(self, project_id: str, test_ids: list[str], version: int) -> AssessmentView:
        def apply(a: Assessment) -> str:
            unknown = [t for t in test_ids if t not in a.test_ids]
            if unknown:
                raise ValueError("A test is not part of the assessment.")
            now, count = utc_now(), 0
            for item in a.items:
                if not item.retired and set(item.test_ids) & set(test_ids) and not is_approved(item):
                    item.approved_revision, item.approved_at = item.revision, now
                    count += 1
            return f"Approved {len(test_ids)} test{'s' if len(test_ids) != 1 else ''} ({count} items)."
        return self._write(project_id, version, "approve", apply)

    def set_status(self, project_id: str, item_id: str, body: StatusUpdate) -> AssessmentView:
        def apply(a: Assessment) -> str:
            item = self._item(a, item_id)
            if item.kind != "action":
                raise ValueError("Only requests and actions have a status.")
            item.request_status = body.status
            return f"Marked “{clip(item.title, 60)}” as {body.status.replace('_', ' ')}."
        return self._write(project_id, body.version, "status", apply)

    def handoff(self, project_id: str, body: HandoffCreate) -> AssessmentView:
        """Saves approved feasible analytics as definitions for Analysis Execution. Repeating it adds nothing."""
        with _locks[project_id]:
            a = self._current(project_id, body.version)
            items = {i.id: i for i in a.items}
            plan = {t.id: t for t in plan_tests(project_store.load_planning(project_id))}
            names = {t.id: t.name for t in tables.get_tables(project_id, a.table_ids).values()}
            blocked = set(affected(a.items, a.table_ids))
            records = store.handoffs(project_id)
            done = {(h.analytic_id, h.revision) for h in records}
            for analytic_id in body.analytic_ids:
                item = items.get(analytic_id)
                if not item or item.kind != "analytic" or item.retired:
                    raise ValueError("Unknown analytic.")
                if item.status != "feasible" or not is_approved(item) or analytic_id in blocked:
                    raise ValueError(f"“{item.title}” is not an approved feasible analytic.")
                if (item.id, item.revision) in done:
                    continue
                records.append(Handoff(
                    analytic_id=item.id, revision=item.revision, assessment_id=a.id, title=item.title, intent=item.text, evidence=item.evidence,
                    tests=[{"id": t, "title": plan[t].title if t in plan else "", "path": plan[t].path if t in plan else ""} for t in item.test_ids],
                    requirements=[items[r].title for r in item.requirement_ids if r in items],
                    tables=[{"id": t, "name": names.get(t, "")} for t in dict.fromkeys(c.table for c in item.columns)],
                    columns=item.columns, created_at=utc_now()))
            store.save_handoffs(project_id, records)
            a.events.append(Event(at=utc_now(), op="handoff", summary=f"Sent {len(body.analytic_ids)} analytics to Analysis Execution."))
            a.version += 1
            a.updated_at = utc_now()
            store.save(project_id, a)
            return self._view(project_id, a)

    # Helpers

    def _scope(self, project_id: str, test_ids: list[str], keep_missing: bool = False) -> list[PlanTest]:
        tests = plan_tests(project_store.load_planning(project_id))
        if not tests:
            raise ValueError("The audit plan has no tests yet.")
        if not test_ids:
            return tests
        by_id = {t.id: t for t in tests}
        if not keep_missing and any(t not in by_id for t in test_ids):
            raise ValueError("A selected test is not in the audit plan.")
        return [by_id[t] for t in test_ids if t in by_id]

    def _current(self, project_id: str, version: int) -> Assessment:
        assessment = store.load(project_id)
        if not assessment:
            raise FileNotFoundError("There is no coverage assessment yet.")
        if assessment.version != version:
            raise Conflict("The assessment changed in the meantime. Reload to see the latest version.")
        return assessment

    def _write(self, project_id: str, version: int, op: str, apply) -> AssessmentView:
        with _locks[project_id]:
            assessment = self._current(project_id, version)
            summary = apply(assessment)
            now = utc_now()
            assessment.version += 1
            assessment.updated_at = now
            assessment.events.append(Event(at=now, op=op, summary=summary))
            store.save(project_id, assessment)
        return self._view(project_id, assessment)

    @staticmethod
    def _item(a: Assessment, item_id: str) -> Item:
        item = next((i for i in a.items if i.id == item_id and not i.retired), None)
        if not item:
            raise FileNotFoundError("Item not found.")
        return item

    @staticmethod
    def _revise(item: Item, content: ItemContent | None, source: str, reason: str) -> None:
        if content is None:
            return
        item.revision += 1
        for key in ItemContent.model_fields:
            setattr(item, key, getattr(content, key))
        item.history.append(ItemRevision(revision=item.revision, op="UPDATE", source=source, reason=reason, at=utc_now(), content=content))

    def _checked(self, project_id: str, a: Assessment, kind: str, content: ItemContent) -> ItemContent:
        """The same rules as for the AI: real tests, real columns, links to existing items only."""
        live = {i.id: i for i in a.items if not i.retired}
        tests = [t for t in dict.fromkeys(content.test_ids) if t in a.test_ids]
        if not tests:
            raise ValueError("Link the item to at least one test of the assessment.")
        if kind in ("scope", "requirement"):
            tests = tests[:1]
        title = clip(content.title, 300)
        if kind != "scope" and not title:
            raise ValueError("A title is needed.")
        selected: dict[str, TableVersion] = tables.get_tables(project_id, a.table_ids)
        columns = []
        for ref in content.columns:
            table = selected.get(ref.table)
            if not table or ref.column not in {c.name for c in table.columns}:
                raise ValueError(f"The column “{ref.column}” is not in the selected tables. Add it under missing fields instead.")
            columns.append(ref)
        status = content.status
        if kind == "analytic":
            status = status or "uncertain"
            if status not in FEASIBILITY:
                raise ValueError("Unknown status.")
            if status == "feasible" and (content.missing or not columns):
                raise ValueError("A feasible check needs at least one column and no missing fields.")
        if kind == "scope" and content.relevance not in ("analytics", "not_analytics"):
            raise ValueError("Say whether the test is analytics-relevant.")
        return content.model_copy(update={
            "test_ids": tests, "title": title, "text": clip(content.text), "rationale": clip(content.rationale), "status": status,
            "columns": columns, "missing": [clip(m, 200) for m in content.missing if clip(m, 200)][:10],
            "requirement_ids": [r for r in content.requirement_ids if r in live and live[r].kind == "requirement"],
            "for_ids": [f for f in content.for_ids if f in live and live[f].kind in ("analytic", "procedure")],
            "after_id": content.after_id if content.after_id in live and live[content.after_id].kind == "analytic" else "",
            "evidence": clip(content.evidence), "fields": clip(content.fields, 400), "period": clip(content.period, 200),
        })

    async def _run(self, project_id: str, actor_id: str, op: str, system: str, user: str, demo, selected: list[str]) -> tuple[dict[str, Any], str, str]:
        """Demo or LLM, logged. One retry when the JSON cannot be read."""
        demo_mode = settings.demo_mode
        provider, model = ("demo", "deterministic-demo") if demo_mode else (settings.llm_provider, "")
        log_id = agent_run_log_service.start_run(
            project_id=project_id, actor_id=actor_id, agent=LOG_AGENTS[op], provider=provider, model=model, selected_item_ids=selected,
            context_recipe_id=f"data_analytics_{op}", context_blocks_used=["audit", "tables", "tests"] + (["items"] if op != "assess" else []),
            estimated_context_tokens=(len(system) + len(user)) // 4, context_truncated=False, rendered_context=user)
        raw: Any = None
        try:
            if demo_mode:
                answer = demo()
            else:
                answer, provider, model, raw = await self._ask(system, user)
        except Exception as exc:
            agent_run_log_service.fail_run(project_id, log_id, error_message=str(exc), provider=provider, model=model,
                                           final_prompt={"system": system, "user": user}, raw_llm_response=raw)
            raise
        agent_run_log_service.complete_run(project_id, log_id, provider=provider, model=model, output_object_ids=selected,
                                           final_prompt={"system": system, "user": user}, parsed_output=answer, raw_llm_response=raw)
        return answer, provider, model

    @staticmethod
    async def _ask(system: str, user: str) -> tuple[dict[str, Any], str, str, Any]:
        warning = ""
        for attempt in range(2):
            prompt = user if attempt == 0 else f"{user}\n\nYour previous answer was not valid JSON ({warning}). Answer with one JSON object only."
            response = await get_llm_provider().generate(system, prompt, json_mode=True)
            data, warning = parse_or_warn(response.content)
            if data is not None:
                return data, response.provider, response.model, response.raw_response
        raise ValueError(f"The AI answer could not be read: {warning}")


def _content(item: Item) -> ItemContent:
    return ItemContent(**item.model_dump(include=set(ItemContent.model_fields)))


data_analytics_service = DataAnalyticsService()
