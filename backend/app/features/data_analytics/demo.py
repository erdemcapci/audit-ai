"""Demo mode: fixed rules instead of an AI model. Column roles are guessed from names, tests are matched by
keywords. The answers have the same shape as the AI's, so they go through the same checks."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.features.data_analytics.inputs import Context
from app.features.data_analytics.links import path
from app.features.data_analytics.models import TableVersion

ROLE_HINTS: dict[str, tuple[str, ...]] = {
    "amount": ("amount", "amt", "value", "net", "gross", "total", "wrbtr", "dmbtr", "price"),
    "party": ("vendor", "supplier", "creditor", "lifnr", "payee", "customer"),
    "document": ("invoice", "document", "doc", "belnr", "number", "_no", "reference", "po"),
    "date": ("date", "posted", "posting", "budat", "bldat", "_on", "time"),
    "creator": ("created_by", "creator", "entered_by", "ernam", "usnam", "user"),
    "approver": ("approv", "released_by", "authoris", "authoriz"),
    "created": ("created_on", "creation", "created_at", "erdat"),
    "limit": ("limit", "threshold"),
    "approver_group": ("approver_group", "approver_material_group"),
    "material_group": ("material_group", "matkl"),
}
# Words that show a column is something else, although its name fits the role.
NOT_ROLE: dict[str, tuple[str, ...]] = {
    "amount": ("weight", "limit"),
    "document": ("date", "tax", "material", "batch"),
    "date": ("creat", "chang", "approv", "ersda", "erdat"),
    "creator": ROLE_HINTS["approver"],
    "approver": ("limit", "date", "_on", "level", "group", "status", "number", "_id", "amount"),
    "material_group": ("approver",),
}
VENDOR_HINTS = ("vendor", "supplier", "creditor", "lfa1")
ROLE_LABEL = {
    "amount": "Amount", "party": "Vendor or supplier number", "document": "Document or invoice number", "date": "Document or posting date",
    "creator": "User who created the record", "approver": "User who approved the record", "created": "Vendor creation date",
    "limit": "Approval limit per approver or level", "approver_group": "Material groups each approver is responsible for", "material_group": "Material group",
}


@dataclass
class Check:
    title: str
    intent: str
    roles: tuple[str, ...]
    evidence: str
    action: tuple[str, str, str] = ("add_columns", "", "")  # type, title, fields
    optional: bool = False  # proposed only when the data allows it; no gap when it does not


@dataclass
class Theme:
    key: str
    keywords: tuple[str, ...]
    requirement: str
    checks: tuple[Check, ...]


THEMES = (
    Theme("dup", ("duplicate", "double", "paid twice", "only once"), "Each invoice is recorded and paid only once", (
        Check("Duplicate invoices", "Find invoices with the same vendor, amount and invoice number or date.", ("party", "amount", "document"),
              "A list of possible duplicate invoices with their amounts.",
              action=("add_columns", "Invoice list with vendor number, invoice number and amount", "Vendor number, invoice number, invoice amount")),)),
    Theme("limit", ("approv", "authoris", "authoriz", "limit", "threshold", "split"), "Purchases above approval limits are approved by an authorised person", (
        Check("Amounts just below approval limits", "Find amounts just under an approval limit, and orders split to stay under it.", ("amount", "limit"),
              "Amounts clustered below each limit, and same-day orders to one vendor that add up above it.",
              action=("clarify_rule", "Approval limits per level from the purchasing policy", "Each approval level and its amount limit, valid for the audit period")),
        Check("Approver authority check", "Compare each approval with the approver's authority limit.", ("approver", "amount", "limit"),
              "Approvals made above the approver's limit.",
              action=("new_table", "Approval matrix", "Approver user, approval limit, valid from and valid to; linked by approver user")),
        Check("Approvals outside the approver's area", "Compare the material group that was bought with the group its approver is responsible for.",
              ("approver", "approver_group", "material_group", "amount"), "Invoices approved by someone who is not responsible for that material group, with their amounts.", optional=True),)),
    Theme("sod", ("segregation", "duties", "same user", "conflict"), "No one creates and approves the same transaction", (
        Check("Same user creates and approves", "Find transactions created and approved by the same user.", ("creator", "approver"),
              "Transactions where creator and approver are the same person.",
              action=("add_columns", "Created-by and approved-by user for each transaction", "Created by (user), approved by (user)")),)),
    Theme("vendor", ("vendor master", "supplier master", "new vendor", "vendor creation", "master data", "bank detail"),
          "New vendors are genuine and authorised before they are paid", (
        Check("Payments soon after vendor creation", "Find vendors paid within days of being created.", ("party", "date", "created"),
              "Vendors that were paid within days of being created.",
              action=("new_table", "Vendor master extract", "Vendor number, creation date, created by, bank account; linked by vendor number")),)),
    Theme("period", ("cut-off", "cutoff", "period end", "timely", "late", "year-end", "right period"), "Transactions are recorded in the right period", (
        Check("Postings around period end", "Look at postings in the days before and after period end.", ("date", "amount"),
              "Postings near period end whose dates fall in a different period."),)),
    Theme("complete", ("completeness", "complete", "sequence", "gap", "missing number"), "All documents of the period are recorded", (
        Check("Gaps in document numbers", "Find gaps and repeats in the document number sequence.", ("document",),
              "Missing or repeated document numbers."),)),
)


def _words(text: str) -> str:
    return " " + re.sub(r"\s+", " ", text.lower()) + " "


def find_roles(ctx: Context) -> dict[str, dict[str, str]]:
    """table alias -> role -> the first column of that table that fits."""
    return {alias: _table_roles(table) for alias, table in ctx.tables.items()}


def _table_roles(table: TableVersion) -> dict[str, str]:
    found: dict[str, str] = {}
    for column in table.columns:
        name = column.name.lower().replace(" ", "_")
        for role, hints in ROLE_HINTS.items():
            if role in found or not any(h in name for h in hints):
                continue
            if any(w in name for w in NOT_ROLE.get(role, ())) or (role in ("amount", "limit") and column.type != "number"):
                continue
            if role in ("date", "created") and column.type not in ("date", "text"):
                continue
            if role == "created" and not any(h in f"{table.name} {name}".lower() for h in VENDOR_HINTS):
                continue  # the creation date of a material or an order says nothing about a vendor
            if role == "document" and column.type == "date":
                continue
            found[role] = column.name
    return found


def _pick(check: Check, roles: dict[str, dict[str, str]], ctx: Context) -> dict[str, tuple[str, str]]:
    """The table that holds most of what the check needs, completed only from tables that can be joined with it.
    Of two equal choices, the one with fewer tables."""
    size = lambda picked: (len(picked), -len({table for table, _ in picked.values()}))
    best: dict[str, tuple[str, str]] = {}
    for start in ctx.tables:
        picked = {r: (start, roles[start][r]) for r in check.roles if r in roles[start]}
        if not picked:
            continue
        for other in ctx.tables:
            if other != start and not path([ctx.tables[start].id, ctx.tables[other].id], ctx.links)[1]:
                picked.update({r: (other, roles[other][r]) for r in check.roles if r in roles[other] and r not in picked})
        if size(picked) > size(best):
            best = picked
    return best


def _status(check: Check, found: dict[str, dict[str, str]], ctx: Context) -> tuple[str, list[dict[str, str]], list[str]]:
    roles = _pick(check, found, ctx)
    present = [r for r in check.roles if r in roles]
    columns = [{"table": roles[r][0], "column": roles[r][1]} for r in present]
    missing = [ROLE_LABEL[r] for r in check.roles if r not in roles]
    if not missing:
        return "feasible", columns, missing
    return ("partial" if present else "blocked"), columns, missing


def _theme_tests(theme: Theme, ctx: Context, text: dict[str, str]) -> list[str]:
    return [alias for alias in ctx.tests if any(k in text[alias] for k in theme.keywords)]


def demo_assess(ctx: Context) -> dict[str, Any]:
    roles = find_roles(ctx)
    text = {a: _words(f"{t.title} {t.objective_text} {t.description}") for a, t in ctx.tests.items()}
    out: dict[str, Any] = {"tests": [], "requirements": [], "analytics": [], "actions": []}
    matched: set[str] = set()
    for theme in THEMES:
        tests = _theme_tests(theme, ctx, text)
        if not tests:  # no test asks for it: only the checks the data allows, for the auditor to decide
            for check in theme.checks:
                status, columns, _ = _status(check, roles, ctx)
                if status == "feasible":
                    out["analytics"].append({"title": check.title, "intent": check.intent, "tests": [], "columns": columns, "status": status, "evidence": check.evidence})
            continue
        matched.update(tests)
        requirements = [f"R_{theme.key}_{t}" for t in tests]
        out["requirements"] += [{"ref": f"R_{theme.key}_{t}", "test": t, "text": theme.requirement, "rationale": "Needed to conclude on this test."} for t in tests]
        for index, check in enumerate(theme.checks):
            ref = f"A_{theme.key}_{index}"
            status, columns, missing = _status(check, roles, ctx)
            if check.optional and missing:
                continue
            out["analytics"].append({"ref": ref, "title": check.title, "intent": check.intent, "tests": tests, "requirements": requirements,
                                     "columns": columns, "missing": missing, "status": status, "evidence": check.evidence,
                                     "rationale": "A common, practical check for this risk.", "priority": "high" if index == 0 else "medium"})
            if missing:
                kind, title, fields = check.action
                out["actions"].append({"ref": f"Q_{theme.key}_{index}", "title": title or f"Data for “{check.title}”", "type": kind,
                                       "fields": fields or "; ".join(missing), "period": "The audit period", "reason": f"Needed for “{check.title}”.",
                                       "for": [ref], "tests": tests})
    for alias in ctx.tests:
        if alias in matched:
            out["tests"].append({"test": alias, "relevance": "analytics", "note": "The tables hold data this test can use."})
        else:
            out["tests"].append({"test": alias, "relevance": "not_analytics", "note": "No data analytics angle found in demo mode."})
    planned = [a for a in out["analytics"] if a["tests"]]
    feasible = sum(a["status"] == "feasible" for a in planned)
    out["summary"] = (f"{feasible} of {len(planned)} checks are possible with these tables; "
                      f"{len(out['actions'])} requests would close the gaps.")
    return out


def demo_ask(ctx: Context, test_alias: str, request: str) -> dict[str, Any]:
    words = _words(request)
    theme = next((t for t in THEMES if any(k in words for k in t.keywords)), None)
    if theme:
        roles = find_roles(ctx)
        req_ref = f"N_{theme.key}_r"
        changes: list[dict[str, Any]] = [{"op": "ADD", "kind": "requirement", "ref": req_ref, "item": {"test": test_alias, "text": theme.requirement}, "reason": "Asked by the auditor."}]
        for index, check in enumerate(theme.checks):
            status, columns, missing = _status(check, roles, ctx)
            if check.optional and missing:
                continue
            ref = f"N_{theme.key}_{index}"
            changes.append({"op": "ADD", "kind": "analytic", "ref": ref, "reason": "Asked by the auditor.", "item": {
                "title": check.title, "intent": check.intent, "tests": [test_alias], "requirements": [req_ref], "columns": columns,
                "missing": missing, "status": status, "evidence": check.evidence, "priority": "medium"}})
            if missing:
                kind, title, fields = check.action
                changes.append({"op": "ADD", "kind": "action", "ref": f"{ref}_q", "reason": "Needed for the requested check.", "item": {
                    "title": title or f"Data for “{check.title}”", "type": kind, "fields": fields or "; ".join(missing), "for": [ref], "tests": [test_alias]}})
        return {"summary": f"Demo mode: did you mean “{theme.checks[0].title}”? Matched by keywords.", "changes": changes}
    return {"summary": "Demo mode: no fixed rule fits this request, so it is added as an uncertain check to review yourself.", "changes": [
        {"op": "ADD", "kind": "analytic", "ref": "N1", "reason": "Asked by the auditor.", "item": {
            "title": request[:120], "intent": request, "tests": [test_alias], "status": "uncertain",
            "missing": ["Demo mode cannot judge which columns this needs"], "priority": "medium"}}]}

