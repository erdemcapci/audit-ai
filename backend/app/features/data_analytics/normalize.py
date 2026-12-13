"""Turns the AI's answer (in aliases) into items or proposed changes. Unknown tables, columns, tests and
items are never kept: a column that is not in the file becomes a missing field, a link to nothing is dropped."""
from __future__ import annotations

import re
import uuid
from typing import Any

from app.features.data_analytics.inputs import Context, item_payload
from app.features.data_analytics.models import ACTION_TYPES, FEASIBILITY, Change, ColumnRef, Item, ItemContent, ItemRevision
from app.time_utils import utc_now

KINDS = ("scope", "requirement", "analytic", "procedure", "action")
ID_PREFIX = {"scope": "sc", "requirement": "rq", "analytic": "an", "procedure": "pr", "action": "ac"}
MAX_TEXT = 600
MAX_REQUIREMENTS_PER_TEST = 6
MAX_PER_KIND = 40
MAX_CHANGES = 60


def clip(value: Any, limit: int = MAX_TEXT) -> str:
    """Shortens at a sentence or word end, never mid-word."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("; "))
    if end > limit // 2:
        return cut[: end + 1]
    return cut[: cut.rfind(" ")].rstrip(",;:") + "…" if " " in cut else cut + "…"


def new_id(kind: str) -> str:
    return f"{ID_PREFIX[kind]}_{uuid.uuid4().hex[:10]}"


def _list(value: Any) -> list:
    if isinstance(value, list):
        return value
    return [value] if value else []


class Resolver:
    """Maps aliases to ids: tests, tables, existing items and the new refs of this answer."""

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.refs: dict[str, tuple[str, str]] = {alias: (item.id, item.kind) for alias, item in ctx.items.items()}
        self.test_ids = {t.id for t in ctx.tests.values()}

    def add(self, ref: str, kind: str) -> str:
        item_id = new_id(kind)
        if ref:
            self.refs[str(ref)] = (item_id, kind)
        return item_id

    def test(self, value: Any) -> str | None:
        key = str(value or "").strip()
        if key in self.ctx.tests:
            return self.ctx.tests[key].id
        return key if key in self.test_ids else None

    def tests(self, values: Any) -> list[str]:
        return _unique(t for t in (self.test(v) for v in _list(values)) if t)

    def items(self, values: Any, *kinds: str) -> list[str]:
        found = (self.refs.get(str(v).strip()) for v in _list(values))
        return _unique(item_id for item_id, kind in (f for f in found if f) if kind in kinds)

    def kind_of(self, item_id: str) -> str:
        return next((kind for i, kind in self.refs.values() if i == item_id), "")


def _unique(values) -> list:
    return list(dict.fromkeys(values))


def _columns(raw: Any, ctx: Context) -> tuple[list[ColumnRef], list[str]]:
    columns, missing = [], []
    for entry in _list(raw)[:20]:
        if not isinstance(entry, dict):
            continue
        name = clip(entry.get("column"), 120)
        table = ctx.tables.get(str(entry.get("table") or "").strip())
        if not name:
            continue
        if not table:
            missing.append(f"{name} (no such table)")
            continue
        match = next((c.name for c in table.columns if c.name.lower() == name.lower()), None)
        if match:
            columns.append(ColumnRef(table=table.id, column=match))
        else:
            missing.append(f"{name} (not in {table.name})")
    return _unique_refs(columns), missing


def _unique_refs(columns: list[ColumnRef]) -> list[ColumnRef]:
    seen, result = set(), []
    for c in columns:
        if (c.table, c.column) not in seen:
            seen.add((c.table, c.column))
            result.append(c)
    return result


def content(kind: str, raw: dict[str, Any], r: Resolver, tests_of: dict[str, list[str]]) -> ItemContent | None:
    """One item of the answer, checked. Returns None when it cannot be linked to an audit test."""
    if kind == "scope":
        test = r.test(raw.get("test"))
        relevance = raw.get("relevance")
        if not test or relevance not in ("analytics", "not_analytics"):
            return None
        return ItemContent(test_ids=[test], relevance=relevance, text=clip(raw.get("note")))
    if kind == "requirement":
        test, text = r.test(raw.get("test")), clip(raw.get("text"), 300)
        if not test or not text:
            return None
        return ItemContent(test_ids=[test], title=text, rationale=clip(raw.get("rationale")))
    title = clip(raw.get("title"), 160)
    if not title:
        return None
    requirements = r.items(raw.get("requirements"), "requirement")
    tests = r.tests(raw.get("tests")) + [t for req in requirements for t in tests_of.get(req, [])]
    if kind == "analytic":
        columns, missing = _columns(raw.get("columns"), r.ctx)
        missing += [clip(m, 200) for m in _list(raw.get("missing"))[:10] if clip(m, 200)]
        status = raw.get("status") if raw.get("status") in FEASIBILITY else "uncertain"
        if status == "feasible" and missing:
            status = "partial"  # a check that still needs fields is not fully possible
        if status == "feasible" and not columns:
            status = "uncertain"
        priority = raw.get("priority") if raw.get("priority") in ("high", "medium", "low") else "medium"
        result = ItemContent(test_ids=_unique(tests), title=title, text=clip(raw.get("intent")), requirement_ids=requirements,
                             columns=columns, missing=_unique(missing), status=status, evidence=clip(raw.get("evidence")),
                             rationale=clip(raw.get("rationale")), priority=priority)
    elif kind == "procedure":
        after = (r.items(raw.get("after"), "analytic") or [""])[0]
        kind_type = "follow_up" if raw.get("type") == "follow_up" else "manual"
        tests += tests_of.get(after, [])
        result = ItemContent(test_ids=_unique(tests), title=title, text=clip(raw.get("description")), requirement_ids=requirements,
                             procedure_type=kind_type, after_id=after if kind_type == "follow_up" else "", rationale=clip(raw.get("rationale")))
    else:
        serves = r.items(raw.get("for"), "analytic", "procedure")
        tests += [t for s in serves for t in tests_of.get(s, [])]
        action_type = raw.get("type") if raw.get("type") in ACTION_TYPES else "question"
        result = ItemContent(test_ids=_unique(tests), title=title, action_type=action_type, fields=clip(raw.get("fields"), 400),
                             period=clip(raw.get("period"), 200), rationale=clip(raw.get("reason") or raw.get("rationale")),
                             for_ids=serves, conditional=bool(raw.get("conditional")))
    return result if result.test_ids else None


def make_item(item_id: str, kind: str, body: ItemContent, source: str, reason: str = "") -> Item:
    now = utc_now()
    return Item(id=item_id, kind=kind, source=source, request_status="pending" if kind == "action" else "",
                history=[ItemRevision(revision=1, op="ADD", source=source, reason=reason, at=now, content=body)], **body.model_dump())


def _tests_of(items: list[Item]) -> dict[str, list[str]]:
    return {item.id: item.test_ids for item in items}


SECTIONS = (("tests", "scope"), ("requirements", "requirement"), ("analytics", "analytic"), ("procedures", "procedure"), ("actions", "action"))


def assessment(data: dict[str, Any], ctx: Context) -> tuple[str, list[Item]]:
    """A first assessment: every item is new and waits for approval."""
    r = Resolver(ctx)
    planned: list[tuple[str, str, dict]] = []
    for section, kind in SECTIONS:
        entries = [e for e in _list(data.get(section)) if isinstance(e, dict)][:MAX_PER_KIND if kind != "scope" else len(ctx.tests)]
        for entry in entries:
            planned.append((r.add(str(entry.get("ref") or ""), kind), kind, entry))
    items: list[Item] = []
    per_test: dict[str, int] = {}
    scoped: set[str] = set()
    for item_id, kind, entry in planned:
        body = content(kind, entry, r, _tests_of(items))
        if not body:
            continue
        if kind == "scope":
            if body.test_ids[0] in scoped:
                continue
            scoped.add(body.test_ids[0])
        if kind == "requirement":
            per_test[body.test_ids[0]] = per_test.get(body.test_ids[0], 0) + 1
            if per_test[body.test_ids[0]] > MAX_REQUIREMENTS_PER_TEST:
                continue
        items.append(make_item(item_id, kind, body, "ai"))
    return clip(data.get("summary"), 800), clean_links(items)


def clean_links(items: list[Item]) -> list[Item]:
    """Drops links to items that were not kept."""
    ids = {i.id for i in items if not i.retired}
    for item in items:
        item.requirement_ids = [x for x in item.requirement_ids if x in ids]
        item.for_ids = [x for x in item.for_ids if x in ids]
        if item.after_id and item.after_id not in ids:
            item.after_id = ""
    return items


def changes(data: dict[str, Any], ctx: Context, items: list[Item], only_test: str | None = None) -> tuple[str, list[Change], int]:
    """A change proposal against the current items. Returns (summary, changes, number rejected).
    UPDATE and RETIRE must name an existing item of the same kind; nothing is replaced wholesale."""
    r = Resolver(ctx)
    current = {i.id: i for i in items if not i.retired}
    raw_changes = [c for c in _list(data.get("changes")) if isinstance(c, dict)][:MAX_CHANGES]
    planned: list[tuple[dict, str, str]] = []
    rejected = 0
    for change in raw_changes:
        op, kind, ref = str(change.get("op") or "").upper(), change.get("kind"), str(change.get("ref") or "").strip()
        if op == "KEEP":
            continue
        if kind not in KINDS or op not in ("ADD", "UPDATE", "RETIRE"):
            rejected += 1
            continue
        if op == "ADD":
            planned.append((change, op, r.add(ref, kind)))
            continue
        found = ctx.items.get(ref)
        if not found or found.kind != kind or found.id not in current:
            rejected += 1
            continue
        planned.append((change, op, found.id))
    tests_of = _tests_of(items)
    for change, op, item_id in planned:
        given = change.get("item") if isinstance(change.get("item"), dict) else {}
        # An update keeps what the AI left out; links of new items are known before contents are checked.
        change["item"] = {**item_payload(current[item_id], ctx), **given} if op == "UPDATE" else given
        if op == "ADD":
            tests_of[item_id] = r.tests(given.get("tests")) + r.tests(given.get("test"))
    result: list[Change] = []
    titles = {(i.kind, i.title.lower()) for i in current.values() if i.title}
    scoped = {i.test_ids[0] for i in current.values() if i.kind == "scope" and i.test_ids}
    for change, op, item_id in planned:
        kind, reason = change["kind"], clip(change.get("reason"), 300)
        if op == "RETIRE":
            target = current[item_id]
            if only_test and only_test not in target.test_ids:
                rejected += 1
                continue
            result.append(Change(id=uuid.uuid4().hex[:12], op=op, kind=kind, item_id=item_id, base_revision=target.revision, reason=reason))
            continue
        body = content(kind, change["item"], r, tests_of)
        if not body or (only_test and only_test not in body.test_ids):
            rejected += 1
            continue
        if op == "ADD":
            if (kind, body.title.lower()) in titles or (kind == "scope" and body.test_ids[0] in scoped):
                rejected += 1  # a duplicate of an existing item
                continue
            result.append(Change(id=uuid.uuid4().hex[:12], op=op, kind=kind, item_id=item_id, content=body, reason=reason))
        else:
            target = current[item_id]
            if body == ItemContent(**target.model_dump(include=set(ItemContent.model_fields))):
                continue  # no change: KEEP
            result.append(Change(id=uuid.uuid4().hex[:12], op=op, kind=kind, item_id=item_id, base_revision=target.revision, content=body, reason=reason))
    return clip(data.get("summary"), 800), result, rejected
