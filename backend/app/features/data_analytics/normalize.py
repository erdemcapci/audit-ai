"""Turns the AI's answer (in aliases) into items or proposed changes. Unknown tables, columns, tests and
items are never kept: a column that is not in the file becomes a missing field, a link to nothing is dropped."""
from __future__ import annotations

import re
import uuid
from typing import Any

from app.features.data_analytics.inputs import Context, item_payload
from app.features.data_analytics.links import KEY_GAP, key_gaps, key_request, with_links
from app.features.data_analytics.models import ACTION_TYPES, FEASIBILITY, Change, ColumnRef, Item, ItemContent, ItemRevision
from app.time_utils import utc_now

KINDS = ("scope", "requirement", "analytic", "action")
ID_PREFIX = {"scope": "sc", "requirement": "rq", "analytic": "an", "action": "ac"}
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


TEXTS = {"title", "text", "intent", "evidence", "rationale", "reason", "note", "fields", "period", "missing", "summary", "unused"}


def named(value: Any, ctx: Context, prose: bool = False) -> Any:
    """The answer with table names instead of D1, D2 in every text: people read them, and requests go to people outside."""
    if isinstance(value, dict):
        return {k: named(v, ctx, k in TEXTS) for k, v in value.items()}
    if isinstance(value, list):
        return [named(v, ctx, prose) for v in value]
    if prose and isinstance(value, str):
        return re.sub(r"\bD\d+\b", lambda m: ctx.tables[m[0]].name if m[0] in ctx.tables else m[0], value)
    return value


def _by_id(ctx: Context) -> dict:
    return {t.id: t for t in ctx.tables.values()}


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
    """One item of the answer, checked. Returns None when it cannot be linked to an audit test; only an analytic may stand alone."""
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
        if status == "partial" and columns and not missing:
            status = "feasible"  # nothing is missing, so nothing keeps it from running
        if status == "feasible" and not columns:
            status = "uncertain"
        priority = raw.get("priority") if raw.get("priority") in ("high", "medium", "low") else "medium"
        result = ItemContent(test_ids=_unique(tests), title=title, text=clip(raw.get("intent")), requirement_ids=requirements,
                             columns=columns, missing=_unique(missing), status=status, evidence=clip(raw.get("evidence")),
                             rationale=clip(raw.get("rationale")), priority=priority)
        result = with_links(result, _by_id(r.ctx), r.ctx.links)
    else:
        serves = r.items(raw.get("for"), "analytic")
        tests += [t for s in serves for t in tests_of.get(s, [])]
        action_type = raw.get("type") if raw.get("type") in ACTION_TYPES else "question"
        result = ItemContent(test_ids=_unique(tests), title=title, action_type=action_type, fields=clip(raw.get("fields"), 400),
                             period=clip(raw.get("period"), 200), rationale=clip(raw.get("reason") or raw.get("rationale")),
                             for_ids=serves)
    return result if result.test_ids or kind == "analytic" else None


def make_item(item_id: str, kind: str, body: ItemContent, source: str, reason: str = "", model: str = "") -> Item:
    now = utc_now()
    return Item(id=item_id, kind=kind, source=source, request_status="pending" if kind == "action" else "",
                history=[ItemRevision(revision=1, op="ADD", source=source, reason=reason, at=now, model=model, content=body)], **body.model_dump())


def _tests_of(items: list[Item]) -> dict[str, list[str]]:
    return {item.id: item.test_ids for item in items}


SECTIONS = (("tests", "scope"), ("requirements", "requirement"), ("analytics", "analytic"), ("actions", "action"))


def assessment(data: dict[str, Any], ctx: Context) -> tuple[str, list[Item], list[ItemContent], dict[str, str]]:
    """A first assessment: every item is new and waits for approval. Returns (summary, items, checks that fit no test,
    why a table is not used)."""
    data = named(data, ctx)
    r = Resolver(ctx)
    planned: list[tuple[str, str, dict]] = []
    for section, kind in SECTIONS:
        entries = [e for e in _list(data.get(section)) if isinstance(e, dict)][:MAX_PER_KIND if kind != "scope" else len(ctx.tests)]
        for entry in entries:
            planned.append((r.add(str(entry.get("ref") or ""), kind), kind, entry))
    items: list[Item] = []
    extras: list[ItemContent] = []
    per_test: dict[str, int] = {}
    scoped: set[str] = set()
    for item_id, kind, entry in planned:
        body = content(kind, entry, r, _tests_of(items))
        if not body:
            continue
        if not body.test_ids:
            if body.status == "feasible":
                extras.append(body)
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
    for gap, bodies in waiting_for_keys({i.id: i for i in items if i.kind == "analytic"}).items():
        items.append(make_item(new_id("action"), "action", key_request(gap, bodies), "ai"))
    notes = {ctx.tables[ref].id: clip(entry.get("unused"), 300) for entry in _list(data.get("tables")) if isinstance(entry, dict)
             and (ref := str(entry.get("table") or "").strip()) in ctx.tables and entry.get("unused")}
    return clip(data.get("summary"), 800), clean_links(items), extras, notes


def waiting_for_keys(analytics: dict[str, ItemContent]) -> dict[str, dict[str, ItemContent]]:
    """Missing key -> the checks that need it."""
    result: dict[str, dict[str, ItemContent]] = {}
    for item_id, body in analytics.items():
        for gap in key_gaps(body):
            result.setdefault(gap, {})[item_id] = body
    return result


def _key_changes(current: dict[str, Item], proposed: list[Change]) -> list[Change]:
    """Requests for keys follow the checks: one per missing key, removed when no check needs it any more."""
    touched = {c.item_id: c for c in proposed}
    extra: list[Change] = []

    def change(op: str, kind: str, item_id: str, body: ItemContent | None, reason: str) -> None:
        base = current[item_id].revision if item_id in current else 0
        extra.append(Change(id=uuid.uuid4().hex[:12], op=op, kind=kind, item_id=item_id, base_revision=base, content=body, reason=reason))

    after = {c.item_id: c.content for c in proposed if c.kind == "analytic" and c.content}
    for item in current.values():
        if item.kind != "analytic" or item.id in touched:
            continue
        after[item.id] = item
    waiting = waiting_for_keys(after)
    known = {i.title: i for i in current.values() if i.kind == "action"}
    added = {c.content.title for c in proposed if c.kind == "action" and c.content}
    for gap, bodies in waiting.items():
        if gap not in known and gap not in added:
            change("ADD", "action", new_id("action"), key_request(gap, bodies), "Needed to use the tables together.")
    for title, item in known.items():
        if title.startswith(KEY_GAP) and title not in waiting and item.id not in touched:
            change("RETIRE", "action", item.id, None, "No check waits for this key any more.")
    return extra


def carry_over(items: list[Item], keep: set[str]) -> list[Item]:
    """The items of the tests that stay as they are, without their links to the tests that run again."""
    kept = [i.model_copy(deep=True, update={"test_ids": [t for t in i.test_ids if t in keep]}) for i in items if not i.retired]
    return clean_links([i for i in kept if i.test_ids])


def merge(kept: list[Item], new: list[Item]) -> list[Item]:
    """Adds a new run to the items that stay. The same check or request in both stays one item, now used by more tests."""
    def key(i: Item) -> tuple:
        return (i.kind, i.title.lower(), i.status, i.fields, tuple(sorted(i.missing)), tuple(sorted((c.table, c.column) for c in i.columns)))

    known = {key(i): i for i in kept if i.kind in ("analytic", "action")}
    same = {i.id: known[key(i)] for i in new if key(i) in known}
    swap = lambda ids: _unique(same[x].id if x in same else x for x in ids)
    for item in new:
        item.requirement_ids, item.for_ids = swap(item.requirement_ids), swap(item.for_ids)
        if item.id in same:
            target = same[item.id]
            target.test_ids = _unique(target.test_ids + item.test_ids)
            target.requirement_ids = _unique(target.requirement_ids + item.requirement_ids)
            target.for_ids = _unique(target.for_ids + item.for_ids)
    return kept + [i for i in new if i.id not in same]


def clean_links(items: list[Item]) -> list[Item]:
    """Drops links to items that were not kept."""
    ids = {i.id for i in items if not i.retired}
    for item in items:
        item.requirement_ids = [x for x in item.requirement_ids if x in ids]
        item.for_ids = [x for x in item.for_ids if x in ids]
    return items


def changes(data: dict[str, Any], ctx: Context, items: list[Item], only_test: str) -> tuple[str, list[Change], int]:
    """A change proposal against the current items. Returns (summary, changes, number rejected).
    UPDATE and RETIRE must name an existing item of the same kind; nothing is replaced wholesale."""
    data = named(data, ctx)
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
            if only_test not in target.test_ids:
                rejected += 1
                continue
            result.append(Change(id=uuid.uuid4().hex[:12], op=op, kind=kind, item_id=item_id, base_revision=target.revision, reason=reason))
            continue
        body = content(kind, change["item"], r, tests_of)
        if not body or only_test not in body.test_ids:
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
    result += _key_changes(current, result)
    return clip(data.get("summary"), 800), result, rejected
