"""What the AI sees: column summaries (never rows), the plan's tests and, on later calls, the current items.
Everything gets a short alias (D1, T1, R1, A1, Q1, S1) that normalisation maps back to real ids."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.features.data_analytics.models import ColumnInfo, Item, TableLink, TableVersion
from app.features.data_analytics.plan import PlanTest
from app.models import AuditProject

MAX_COLUMNS = 150
MAX_TESTS = 80
PREFIX = {"scope": "S", "requirement": "R", "analytic": "A", "action": "Q"}


@dataclass
class Context:
    tables: dict[str, TableVersion]  # alias -> table
    tests: dict[str, PlanTest]  # alias -> test
    items: dict[str, Item] = field(default_factory=dict)  # alias -> current item
    links: list[TableLink] = field(default_factory=list)

    def table_alias(self, table_id: str) -> str:
        return next((a for a, t in self.tables.items() if t.id == table_id), table_id)

    def test_alias(self, test_id: str) -> str:
        return next((a for a, t in self.tests.items() if t.id == test_id), test_id)

    def item_alias(self, item_id: str) -> str:
        return next((a for a, i in self.items.items() if i.id == item_id), item_id)


def build_context(tables: list[TableVersion], tests: list[PlanTest], items: list[Item] | None = None,
                  links: list[TableLink] | None = None) -> Context:
    ctx = Context(tables={f"D{i + 1}": t for i, t in enumerate(tables)}, tests={f"T{i + 1}": t for i, t in enumerate(tests[:MAX_TESTS])},
                  links=links or [])
    counters: dict[str, int] = {}
    for item in items or []:
        if item.retired:
            continue
        counters[item.kind] = counters.get(item.kind, 0) + 1
        ctx.items[f"{PREFIX[item.kind]}{counters[item.kind]}"] = item
    return ctx


def filled_columns(table: TableVersion) -> list[ColumnInfo]:
    return [c for c in table.columns if c.type != "empty"]


def columns_left_out(table: TableVersion) -> int:
    """Wide tables: columns beyond the limit. Empty columns are sent by name only and do not count."""
    return max(0, len(filled_columns(table)) - MAX_COLUMNS)


def links_payload(ctx: Context) -> list[dict[str, Any]]:
    result = []
    for link in ctx.links:
        a, b = ctx.table_alias(link.left.table), ctx.table_alias(link.right.table)
        result.append({"tables": [a, b], "same_columns": True} if link.kind == "same_columns" else
                      {"tables": [a, b], "columns": [link.left.column, link.right.column], "match_percent": link.match_percent})
    return result


def tables_payload(ctx: Context) -> list[dict[str, Any]]:
    return [{
        "ref": alias, "name": table.name, "rows": table.rows,
        "columns": [{"name": c.name, "type": c.type, "blank_percent": c.blank_percent, "distinct": c.distinct, "examples": c.examples}
                    for c in filled_columns(table)[:MAX_COLUMNS]],
        "empty_columns": [c.name for c in table.columns if c.type == "empty"][:MAX_COLUMNS],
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
    return {**base, "title": item.title, "type": item.action_type, "fields": item.fields, "period": item.period, "reason": item.rationale,
            "for": [ctx.item_alias(f) for f in item.for_ids], "tests": tests, "status": item.request_status}


def payload(ctx: Context, audit: AuditProject, context: str, with_items: bool, other_tests: list[str] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "audit": {"title": audit.title, "description": audit.description, "process_area": audit.process_area, "business_context": context},
        "tables": tables_payload(ctx),
        "links": links_payload(ctx),
        "tests": tests_payload(ctx),
    }
    if other_tests:
        data["other_tests_of_the_plan"] = other_tests  # assessed apart; their checks are not repeated here
    if with_items:
        data["existing"] = [item_payload(item, ctx) for item in ctx.items.values()]
    return data
