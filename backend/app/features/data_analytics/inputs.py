"""What the AI sees: column summaries (never rows), the plan's tests and, on later calls, the current items.
Everything gets a short alias (D1, T1, R1, A1, M1, Q1, S1) that normalisation maps back to real ids."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.features.data_analytics.models import Item, TableVersion
from app.features.data_analytics.plan import PlanTest
from app.models import AuditProject

MAX_COLUMNS = 150
MAX_TESTS = 80
PREFIX = {"scope": "S", "requirement": "R", "analytic": "A", "procedure": "M", "action": "Q"}


@dataclass
class Context:
    tables: dict[str, TableVersion]  # alias -> table
    tests: dict[str, PlanTest]  # alias -> test
    items: dict[str, Item] = field(default_factory=dict)  # alias -> current item
    columns_left_out: int = 0
    tests_left_out: int = 0

    def table_alias(self, table_id: str) -> str:
        return next((a for a, t in self.tables.items() if t.id == table_id), table_id)

    def test_alias(self, test_id: str) -> str:
        return next((a for a, t in self.tests.items() if t.id == test_id), test_id)

    def item_alias(self, item_id: str) -> str:
        return next((a for a, i in self.items.items() if i.id == item_id), item_id)


def build_context(tables: list[TableVersion], tests: list[PlanTest], items: list[Item] | None = None) -> Context:
    ctx = Context(tables={f"D{i + 1}": t for i, t in enumerate(tables)}, tests={f"T{i + 1}": t for i, t in enumerate(tests[:MAX_TESTS])})
    ctx.tests_left_out = max(0, len(tests) - MAX_TESTS)
    ctx.columns_left_out = sum(max(0, len(t.columns) - MAX_COLUMNS) for t in tables)
    counters: dict[str, int] = {}
    for item in items or []:
        if item.retired:
            continue
        counters[item.kind] = counters.get(item.kind, 0) + 1
        ctx.items[f"{PREFIX[item.kind]}{counters[item.kind]}"] = item
    return ctx


def tables_payload(ctx: Context) -> list[dict[str, Any]]:
    return [{
        "ref": alias, "name": table.name, "rows": table.rows,
        "columns": [{"name": c.name, "type": c.type, "blank_percent": c.blank_percent, "distinct": c.distinct, "examples": c.examples}
                    for c in table.columns[:MAX_COLUMNS]],
    } for alias, table in ctx.tables.items()]


def tests_payload(ctx: Context) -> list[dict[str, str]]:
    return [{"ref": alias, "title": t.title, "objective": t.objective_text, "description": t.description, "path": t.path}
            for alias, t in ctx.tests.items()]


def item_payload(item: Item, ctx: Context) -> dict[str, Any]:
    """An existing item in the same shape the AI answers in."""
    tests = [ctx.test_alias(t) for t in item.test_ids]
    base: dict[str, Any] = {"ref": ctx.item_alias(item.id), "approved": item.approved_revision == item.revision}
    if item.kind == "scope":
        return {**base, "test": tests[0] if tests else "", "relevance": item.relevance, "note": item.text}
    if item.kind == "requirement":
        return {**base, "test": tests[0] if tests else "", "text": item.title, "rationale": item.rationale}
    if item.kind == "analytic":
        return {**base, "title": item.title, "intent": item.text, "tests": tests, "requirements": [ctx.item_alias(r) for r in item.requirement_ids],
                "columns": [{"table": ctx.table_alias(c.table), "column": c.column} for c in item.columns], "missing": item.missing,
                "status": item.status, "evidence": item.evidence, "rationale": item.rationale, "priority": item.priority}
    if item.kind == "procedure":
        return {**base, "title": item.title, "description": item.text, "tests": tests, "requirements": [ctx.item_alias(r) for r in item.requirement_ids],
                "type": item.procedure_type, "after": ctx.item_alias(item.after_id) if item.after_id else "", "rationale": item.rationale}
    return {**base, "title": item.title, "type": item.action_type, "fields": item.fields, "period": item.period, "reason": item.rationale,
            "for": [ctx.item_alias(f) for f in item.for_ids], "tests": tests, "conditional": item.conditional, "status": item.request_status}


def payload(ctx: Context, audit: AuditProject, context: str, with_items: bool) -> dict[str, Any]:
    data: dict[str, Any] = {
        "audit": {"title": audit.title, "description": audit.description, "process_area": audit.process_area, "business_context": context},
        "tables": tables_payload(ctx),
        "tests": tests_payload(ctx),
    }
    if with_items:
        data["existing"] = [item_payload(item, ctx) for item in ctx.items.values()]
    return data
