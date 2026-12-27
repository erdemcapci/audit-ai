"""Coverage assessment operations. Every run starts from zero for the tests that are not approved and leaves approved
tests alone; the run it replaces is kept. Ask AI creates change proposals. Every write checks the version."""
from __future__ import annotations

import asyncio
import threading
import uuid
from collections import defaultdict
from typing import Any

from app.config import settings
from app.features.data_analytics import links, store, tables
from app.features.data_analytics.coverage import affected, is_approved, test_coverage, totals
from app.features.data_analytics.demo import demo_ask, demo_assess
from app.features.data_analytics.inputs import build_context, columns_left_out, payload
from app.features.data_analytics.models import (
    FEASIBILITY, AssessCreate, Assessment, AssessmentView, AskAi, Change, ChangeDecision, Event, Handoff, HandoffCreate,
    Item, ItemContent, ItemCreate, ItemRevision, ItemUpdate, LinksUpdate, PlanTestView, RunVersion, StatusUpdate,
    TableLink, TableVersion,
)
from app.features.data_analytics.normalize import assessment as normalize_assessment
from app.features.data_analytics.normalize import changes as normalize_changes
from app.features.data_analytics.normalize import carry_over, clean_links, clip, make_item, merge, new_id, waiting_for_keys
from app.features.data_analytics.plan import PlanTest, fingerprint, plan_tests
from app.features.data_analytics.prompts import ask_prompts, assess_prompts
from app.llm.json_utils import parse_or_warn
from app.llm.router import get_llm_provider
from app.models import AgentState
from app.services.agent_run_log_service import agent_run_log_service
from app.store.project_store import project_store
from app.time_utils import utc_now

LOG_AGENTS = {
    "assess": AgentState(id="coverage_assessment", type="coverage_assessment", title="Data analytics: coverage assessment", prompt=""),
    "ask": AgentState(id="coverage_request", type="coverage_request", title="Data analytics: auditor request", prompt=""),
    "prepare": AgentState(id="analysis_steps", type="analysis_steps", title="Data analytics: analysis steps", prompt=""),
    "refine": AgentState(id="analysis_change", type="analysis_change", title="Data analytics: change to analysis steps", prompt=""),
    "sample": AgentState(id="sampling_plan", type="sampling_plan", title="Data analytics: sampling suggestion", prompt=""),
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
        table_links = self._links(project_id, selected, assessment.auditor_links)
        joins = {i.id: links.path(links.used_tables(i, selected), table_links) for i in assessment.items if i.kind == "analytic" and not i.retired}
        unlinked = {i.id for i in assessment.items if i.id in joins and joins[i.id][1] and i.status == "feasible"}
        coverage = [test_coverage(assessment.items, t.id, unlinked) for t in in_plan]
        checks = [i for i in assessment.items if i.kind == "analytic" and not i.retired]
        titles = {i.title.lower() for i in checks}
        extras = [x for x in assessment.extras if x.title.lower() not in titles]  # one that was added to a test is no extra
        used = {c.table for i in [*checks, *extras] for c in i.columns} | {side.table for chosen, _ in joins.values() for k in chosen for side in (k.left, k.right)}
        runs = [RunVersion(id=i, number=n, created_at=at, tables=count) for n, (i, at, count) in enumerate(store.runs(project_id, assessment), start=1)]
        return AssessmentView(
            **assessment.model_dump(exclude={"extras"}),
            runs=runs[::-1],
            extras=extras,
            unused={t: assessment.table_notes.get(t, "") for t in selected if t not in used},
            tables=[selected[t] for t in assessment.table_ids if t in selected],
            missing_table_ids=[t for t in assessment.table_ids if not tables.is_stored(project_id, t)],
            tests=[PlanTestView(id=t.id, title=t.title, path=t.path, workstream=t.workstream) if t else
                   PlanTestView(id=test_id, title="Removed from the audit plan", path="", workstream="", in_plan=False)
                   for test_id, t in ((tid, plan.get(tid)) for tid in assessment.test_ids)],
            coverage=coverage,
            totals=totals(assessment.items, coverage),
            table_links=table_links,
            item_links={item_id: chosen for item_id, (chosen, _) in joins.items() if chosen},
            unlinked_ids=sorted(unlinked),
            columns_left_out={t.id: columns_left_out(t) for t in selected.values() if columns_left_out(t)},
            stale_ids=self._stale(assessment, in_plan),
            affected_ids=affected(assessment.items, assessment.table_ids),
            handed_off={h.analytic_id: h.revision for h in store.handoffs(project_id)},
        )

    def handoffs(self, project_id: str) -> list[Handoff]:
        return store.handoffs(project_id)

    # AI operations

    async def assess(self, project_id: str, body: AssessCreate, actor_id: str) -> AssessmentView:
        """The first run, or another one. The AI never sees the earlier result. With one test chosen only that test runs;
        otherwise every test of the plan that is not approved."""
        current = store.load(project_id)
        if current and current.version != body.version:
            raise Conflict("The assessment changed in the meantime. Reload to see the latest version.")
        if current and current.pending:
            raise Conflict("Accept or reject the proposed changes first.")
        plan = self._scope(project_id, [])
        approved = {t for t in current.test_ids if test_coverage(current.items, t).approved} if current else set()
        if set(body.test_ids) - {t.id for t in plan}:
            raise ValueError("A selected test is not in the audit plan.")
        if set(body.test_ids) & approved:
            raise ValueError("An approved test stays as it is. Take back its approval to run it again.")
        tests = [t for t in plan if (t.id in body.test_ids if body.test_ids else t.id not in approved)]
        if not tests:
            raise ValueError("Every test is approved. Take back an approval to run a test again.")
        keep = (set(current.test_ids) if body.test_ids else approved) - {t.id for t in tests} if current else set()

        selected = tables.register(project_id, body.table_ids)
        named = [link for link in (current.auditor_links if current else []) if {link.left.table, link.right.table} <= set(body.table_ids)]
        found = await asyncio.to_thread(self._links, project_id, {t.id: t for t in selected}, named)
        ctx = build_context(selected, tests, links=found)
        system, user = assess_prompts(payload(ctx, project_store.get_project(project_id), body.context, with_items=False,
                                               other_tests=[t.title for t in plan if t not in tests]))
        answer, provider, model = await self.run_ai(project_id, actor_id, "assess", system, user, lambda: demo_assess(ctx), body.table_ids)
        summary, items, extras, notes = normalize_assessment(answer, ctx)
        if body.test_ids and current:  # one test ran: what the full run said about the data stays
            extras = [x for x in current.extras if {c.table for c in x.columns} <= set(body.table_ids)]
            notes = {**notes, **current.table_notes}
        for item in items:
            item.history[0].model = model

        now = utc_now()
        kept_text = f" {len(keep)} stayed as they were." if keep else ""
        assessment = Assessment(id=f"as_{uuid.uuid4().hex[:10]}", created_at=now, updated_at=now, table_ids=body.table_ids, context=body.context,
                                test_ids=[t.id for t in plan if t.id in keep or t in tests], auditor_links=named, items=items, provider=provider,
                                model=model, demo=settings.demo_mode, summary=summary, extras=extras, table_notes=notes, test_fingerprints={t.id: fingerprint([t]) for t in tests},
                                events=[Event(at=now, op="assess", summary=f"Assessed {len(tests)} tests with {len(selected)} tables.{kept_text}")])
        with _locks[project_id]:
            latest = store.load(project_id)
            if (latest.id, latest.version) != (current.id, current.version) if latest and current else latest != current:
                raise Conflict("The assessment changed while the AI was working. Reload and try again.")
            if current:
                stale = set(self._stale(current, [t for t in plan if t.id in current.test_ids]))
                assessment.test_ids += [t for t in current.test_ids if t in keep and t not in assessment.test_ids]  # no longer in the plan
                assessment.test_fingerprints |= {t.id: "" if t.id in stale else fingerprint([t]) for t in plan if t.id in keep}
                assessment.items = merge(carry_over(current.items, keep), items)
                assessment.new_data_ids = [t for t in keep if t in approved and (t in current.new_data_ids or set(body.table_ids) - set(current.table_ids))]
                assessment.previous_id, assessment.version = current.id, current.version + 1
                store.archive(project_id, current)
            store.save(project_id, assessment)
        return self._view(project_id, assessment)

    def open_run(self, project_id: str, run_id: str, version: int) -> AssessmentView:
        """Puts another run on screen, exactly as it was. The one on screen is kept, so nothing is lost."""
        with _locks[project_id]:
            current = self._current(project_id, version)
            if run_id == current.id:
                return self._view(project_id, current)
            chosen = store.archived(project_id, run_id)
            if not chosen:
                raise FileNotFoundError("This version is no longer there.")
            chosen.version = max(current.version, chosen.version) + 1
            chosen.events.append(Event(at=utc_now(), op="open_run", summary="Opened this version again."))
            store.archive(project_id, current)
            store.save(project_id, chosen)
        return self._view(project_id, chosen)

    async def ask(self, project_id: str, body: AskAi, actor_id: str) -> AssessmentView:
        current = self._current(project_id, body.version)
        if current.pending:
            raise Conflict("Accept or reject the proposed changes first.")
        if body.test_id not in current.test_ids:
            raise ValueError("This test is not part of the assessment.")
        selected = [t for t in tables.get_tables(project_id, current.table_ids).values()]
        tests = self._scope(project_id, current.test_ids)
        found = await asyncio.to_thread(self._links, project_id, {t.id: t for t in selected}, current.auditor_links)
        ctx = build_context(selected, tests, current.items, found)
        alias = ctx.test_alias(body.test_id)
        request = clip(body.request, 1000)
        system, user = ask_prompts(payload(ctx, project_store.get_project(project_id), current.context, with_items=True), alias, request)
        answer, provider, model = await self.run_ai(project_id, actor_id, "ask", system, user, lambda: demo_ask(ctx, alias, request), [body.test_id])
        summary, proposed, rejected = normalize_changes(answer, ctx, current.items, only_test=body.test_id)
        for change in proposed:
            change.model = model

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
            a.items.append(make_item(change.item_id, change.kind, change.content, "ai", change.reason, change.model))
            return True
        item = items.get(change.item_id)
        if not item or item.retired or item.revision != change.base_revision:
            return False  # changed since the proposal; never applied blindly
        if change.op == "RETIRE":
            item.retired = True
            item.history.append(ItemRevision(revision=item.revision, op="RETIRE", source="ai", reason=change.reason, at=now, model=change.model, content=_content(item)))
            return True
        self._revise(item, change.content, "ai", change.reason, change.model)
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
            before = [i.model_copy(deep=True) for i in a.items]
            item = self._item(a, item_id)
            gone = [item, *_only_for(a.items, item)]
            for one in gone:
                reason = "Removed by the auditor." if one is item else f"Only served “{clip(item.title, 60)}”, which the auditor removed."
                one.retired = True
                one.history.append(ItemRevision(revision=one.revision, op="RETIRE", source="auditor", reason=reason, at=utc_now(), content=_content(one)))
            clean_links(a.items)
            a.undo = [old for old, new in zip(before, a.items) if old != new]
            return f"Removed “{clip(item.title or item.text, 60)}”{f' and {len(gone) - 1} linked' if len(gone) > 1 else ''}; the history is kept."
        return self._write(project_id, version, "retire", apply)

    def undo_removal(self, project_id: str, version: int) -> AssessmentView:
        def apply(a: Assessment) -> str:
            if not a.undo:
                raise Conflict("There is no removal to undo.")
            old = {i.id: i for i in a.undo}
            a.items = [old.get(i.id, i) for i in a.items]
            return "Undid the last removal."
        return self._write(project_id, version, "undo", apply)

    def approve(self, project_id: str, test_ids: list[str], version: int, approved: bool = True) -> AssessmentView:
        """Approved tests are left alone by the next run. Taking it back keeps the approval of what other approved tests share."""
        def apply(a: Assessment) -> str:
            unknown = [t for t in test_ids if t not in a.test_ids]
            if unknown:
                raise ValueError("A test is not part of the assessment.")
            now, count = utc_now(), 0
            if not approved:
                still = {t for t in a.test_ids if t not in test_ids and test_coverage(a.items, t).approved}
                for item in a.items:
                    if set(item.test_ids) & set(test_ids) and not set(item.test_ids) & still:
                        item.approved_revision, item.approved_at = 0, ""
                return f"Took back the approval of {len(test_ids)} test{'s' if len(test_ids) != 1 else ''}."
            for item in a.items:
                if not item.retired and set(item.test_ids) & set(test_ids) and not is_approved(item):
                    item.approved_revision, item.approved_at = item.revision, now
                    count += 1
            return f"Approved {len(test_ids)} test{'s' if len(test_ids) != 1 else ''} ({count} items)."
        return self._write(project_id, version, "approve", apply)

    def set_links(self, project_id: str, body: LinksUpdate) -> AssessmentView:
        """The auditor's own links between tables. Checks that depend on them change status at once and need approval again."""
        current = self._current(project_id, body.version)
        if current.pending:
            raise Conflict("Accept or reject the proposed changes first.")
        selected = tables.get_tables(project_id, current.table_ids)
        # Links with a table that is not selected now stay for when it is selected again.
        named = [link for link in current.auditor_links if not {link.left.table, link.right.table} <= set(selected)]
        for link in body.links:
            for ref in (link.left, link.right):
                if ref.table not in selected or ref.column not in {c.name for c in selected[ref.table].columns}:
                    raise ValueError(f"The column “{ref.column}” is not in the selected tables.")
            if link.left.table == link.right.table:
                raise ValueError("Choose columns of two different tables.")
            same = next((k for k in current.auditor_links if (k.left, k.right) == (link.left, link.right)), None)
            named.append(same or links.measure(project_id, link.left, link.right, selected))
        table_links = self._links(project_id, selected, named)

        def apply(a: Assessment) -> str:
            a.auditor_links = named
            changed = 0
            for item in a.items:
                if item.retired or item.kind != "analytic":
                    continue
                content = links.with_links(_content(item), selected, table_links)
                if content != _content(item):
                    self._revise(item, content, "auditor", "The links between its tables changed.")
                    changed += 1
            waiting = waiting_for_keys({i.id: i for i in a.items if i.kind == "analytic" and not i.retired})
            requests = {i.title: i for i in a.items if i.kind == "action" and not i.retired and i.title.startswith(links.KEY_GAP)}
            for title, item in requests.items():
                item.request_status = "resolved" if title not in waiting else "pending" if item.request_status == "resolved" else item.request_status
            for gap, bodies in waiting.items():
                if gap not in requests:
                    a.items.append(make_item(new_id("action"), "action", links.key_request(gap, bodies), "auditor"))
            return f"Changed the links between tables: {changed} analytics updated."
        return self._write(project_id, body.version, "links", apply)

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
            selected = tables.get_tables(project_id, a.table_ids)
            table_links = self._links(project_id, selected, a.auditor_links)
            blocked = set(affected(a.items, a.table_ids))
            records = store.handoffs(project_id)
            done = {(h.analytic_id, h.revision) for h in records}
            for analytic_id in body.analytic_ids:
                item = items.get(analytic_id)
                if not item or item.kind != "analytic" or item.retired:
                    raise ValueError("Unknown analytic.")
                if item.status != "feasible" or not is_approved(item) or analytic_id in blocked:
                    raise ValueError(f"“{item.title}” is not an approved feasible analytic.")
                joined, apart = links.path(links.used_tables(item, selected), table_links)
                if apart:
                    raise ValueError(f"The tables of “{item.title}” cannot be joined. Link them first.")
                if (item.id, item.revision) in done:
                    continue
                records.append(Handoff(
                    analytic_id=item.id, revision=item.revision, assessment_id=a.id, title=item.title, intent=item.text, evidence=item.evidence,
                    tests=[{"id": t, "title": plan[t].title if t in plan else "", "path": plan[t].path if t in plan else ""} for t in item.test_ids],
                    requirements=[items[r].title for r in item.requirement_ids if r in items],
                    tables=[{"id": t, "name": names.get(t, "")} for t in dict.fromkeys(c.table for c in item.columns)],
                    columns=item.columns, links=joined, created_at=utc_now()))
            store.save_handoffs(project_id, records)
            a.events.append(Event(at=utc_now(), op="handoff", summary=f"Sent {len(body.analytic_ids)} analytics to Analysis Execution."))
            a.version += 1
            a.updated_at = utc_now()
            store.save(project_id, a)
            return self._view(project_id, a)

    # Helpers

    @staticmethod
    def _stale(a: Assessment, in_plan: list[PlanTest]) -> list[str]:
        if not a.test_fingerprints:  # saved before fingerprints were kept per test
            return [] if fingerprint(in_plan) == a.plan_fingerprint else a.test_ids
        now = {t.id: fingerprint([t]) for t in in_plan}
        return [t for t in a.test_ids if now.get(t) != a.test_fingerprints.get(t)]

    @staticmethod
    def _links(project_id: str, selected: dict[str, TableVersion], named: list[TableLink]) -> list[TableLink]:
        """The auditor's links first, then the ones found in the values."""
        named = [link for link in named if link.match_percent and {link.left.table, link.right.table} <= set(selected)]
        pairs = {frozenset(((k.left.table, k.left.column), (k.right.table, k.right.column))) for k in named}
        return named + [k for k in links.find(project_id, list(selected.values()))
                        if frozenset(((k.left.table, k.left.column), (k.right.table, k.right.column))) not in pairs]

    def _scope(self, project_id: str, test_ids: list[str]) -> list[PlanTest]:
        tests = plan_tests(project_store.load_planning(project_id))
        if not tests:
            raise ValueError("The audit plan has no tests yet.")
        if not test_ids:
            return tests
        by_id = {t.id: t for t in tests}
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
            before = assessment.undo
            summary = apply(assessment)
            if assessment.undo is before:
                assessment.undo = []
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
    def _revise(item: Item, content: ItemContent | None, source: str, reason: str, model: str = "") -> None:
        if content is None:
            return
        item.revision += 1
        for key in ItemContent.model_fields:
            setattr(item, key, getattr(content, key))
        item.history.append(ItemRevision(revision=item.revision, op="UPDATE", source=source, reason=reason, at=utc_now(), model=model, content=content))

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
            missing = [m for m in content.missing if not m.startswith(links.KEY_GAP)]
            if status == "feasible" and (missing or not columns):
                raise ValueError("A feasible check needs at least one column and no missing fields.")
            checked = links.with_links(content.model_copy(update={"columns": columns, "status": status}), selected,
                                       self._links(project_id, selected, a.auditor_links))
            if status == "feasible" and checked.status != "feasible":
                raise ValueError(f"{links.key_gaps(checked)[0]} is missing. Add the link under Advanced, or set the status to partly possible.")
            content, status = checked, checked.status
        if kind == "scope" and content.relevance not in ("analytics", "not_analytics"):
            raise ValueError("Say whether the test is analytics-relevant.")
        return content.model_copy(update={
            "test_ids": tests, "title": title, "text": clip(content.text), "rationale": clip(content.rationale), "status": status,
            "columns": columns, "missing": [clip(m, 200) for m in content.missing if clip(m, 200)][:10],
            "requirement_ids": [r for r in content.requirement_ids if r in live and live[r].kind == "requirement"],
            "for_ids": [f for f in content.for_ids if f in live and live[f].kind == "analytic"],
            "evidence": clip(content.evidence), "fields": clip(content.fields, 400), "period": clip(content.period, 200),
        })

    async def run_ai(self, project_id: str, actor_id: str, op: str, system: str, user: str, demo, selected: list[str]) -> tuple[dict[str, Any], str, str]:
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


def _only_for(items: list[Item], check: Item) -> list[Item]:
    """Requests that serve nothing but this check: without it nobody needs them."""
    return [i for i in items if i.kind == "action" and not i.retired and i.id != check.id and i.for_ids and set(i.for_ids) <= {check.id}]


def _content(item: Item) -> ItemContent:
    return ItemContent(**item.model_dump(include=set(ItemContent.model_fields)))


data_analytics_service = DataAnalyticsService()
