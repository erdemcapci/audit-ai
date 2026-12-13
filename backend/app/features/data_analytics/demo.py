"""Demo mode: fixed rules instead of an AI model. Column roles are guessed from names, tests are matched by
keywords. The answers have the same shape as the AI's, so they go through the same checks."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.features.data_analytics.inputs import Context

ROLE_HINTS: dict[str, tuple[str, ...]] = {
    "amount": ("amount", "amt", "value", "net", "gross", "total", "wrbtr", "dmbtr", "price"),
    "party": ("vendor", "supplier", "creditor", "lifnr", "payee", "customer"),
    "document": ("invoice", "document", "doc", "belnr", "number", "_no", "reference", "po"),
    "date": ("date", "posted", "posting", "budat", "bldat", "_on", "time"),
    "creator": ("created_by", "creator", "entered_by", "ernam", "usnam", "user"),
    "approver": ("approv", "released_by", "authoris", "authoriz"),
    "created": ("created_on", "creation", "created_at", "erdat"),
}
ROLE_LABEL = {
    "amount": "Amount", "party": "Vendor or supplier number", "document": "Document or invoice number", "date": "Document or posting date",
    "creator": "User who created the record", "approver": "User who approved the record", "created": "Vendor creation date",
}
MANUAL_WORDS = ("walkthrough", "interview", "inspect", "observe", "understand", "policy review", "meeting")


@dataclass
class Check:
    title: str
    intent: str
    roles: tuple[str, ...]
    evidence: str
    extra_missing: tuple[str, ...] = ()
    action: tuple[str, str, str] = ("add_columns", "", "")  # type, title, fields


@dataclass
class Theme:
    key: str
    keywords: tuple[str, ...]
    requirement: str
    checks: tuple[Check, ...]
    manual: str = ""
    follow_up: tuple[str, str] | None = None  # procedure title, conditional question


THEMES = (
    Theme("dup", ("duplicate", "double", "paid twice", "only once"), "Each invoice is recorded and paid only once", (
        Check("Duplicate invoices", "Find invoices with the same vendor, amount and invoice number or date.", ("party", "amount", "document"),
              "A list of possible duplicate invoices with their amounts.",
              action=("add_columns", "Invoice list with vendor number, invoice number and amount", "Vendor number, invoice number, invoice amount")),),
        follow_up=("Ask accounts payable about confirmed duplicates", "For each duplicate found: was it paid twice, and was the money recovered?")),
    Theme("limit", ("approv", "authoris", "authoriz", "limit", "threshold", "split"), "Purchases above approval limits are approved by an authorised person", (
        Check("Amounts just below approval limits", "Find amounts just under an approval limit, and orders split to stay under it.", ("amount",),
              "Amounts clustered below each limit, and same-day orders to one vendor that add up above it.",
              extra_missing=("Approval limits per level (policy)",),
              action=("clarify_rule", "Approval limits per level from the purchasing policy", "Each approval level and its amount limit, valid for the audit period")),
        Check("Approver authority check", "Compare each approval with the approver's authority limit.", ("approver", "amount"),
              "Approvals made above the approver's limit.", extra_missing=("Approval matrix (approver and limit)",),
              action=("new_table", "Approval matrix", "Approver user, approval limit, valid from and valid to; linked by approver user")),)),
    Theme("sod", ("segregation", "duties", "same user", "conflict"), "No one creates and approves the same transaction", (
        Check("Same user creates and approves", "Find transactions created and approved by the same user.", ("creator", "approver"),
              "Transactions where creator and approver are the same person.",
              action=("add_columns", "Created-by and approved-by user for each transaction", "Created by (user), approved by (user)")),)),
    Theme("vendor", ("vendor master", "supplier master", "new vendor", "vendor creation", "master data", "bank detail"),
          "New vendors are genuine and authorised before they are paid", (
        Check("Payments soon after vendor creation", "Find vendors paid within days of being created.", ("party", "date", "created"),
              "New vendors with early or large payments.",
              action=("new_table", "Vendor master extract", "Vendor number, creation date, created by, bank account; linked by vendor number")),),
        manual="Inspect the creation forms of a sample of new vendors"),
    Theme("period", ("cut-off", "cutoff", "period end", "timely", "late", "year-end", "right period"), "Transactions are recorded in the right period", (
        Check("Postings around period end", "Look at postings in the days before and after period end.", ("date", "amount"),
              "Postings near period end whose dates fall in a different period."),)),
    Theme("complete", ("completeness", "complete", "sequence", "gap", "missing number"), "All documents of the period are recorded", (
        Check("Gaps in document numbers", "Find gaps and repeats in the document number sequence.", ("document",),
              "Missing or repeated document numbers."),)),
)


def _words(text: str) -> str:
    return " " + re.sub(r"\s+", " ", text.lower()) + " "


def find_roles(ctx: Context) -> dict[str, tuple[str, str]]:
    """role -> (table alias, column) for the first column that fits."""
    found: dict[str, tuple[str, str]] = {}
    for alias, table in ctx.tables.items():
        for column in table.columns:
            name = column.name.lower().replace(" ", "_")
            for role, hints in ROLE_HINTS.items():
                if role in found or not any(h in name for h in hints):
                    continue
                if role == "amount" and column.type != "number":
                    continue
                if role in ("date", "created") and column.type not in ("date", "text"):
                    continue
                if role == "document" and ("date" in name or column.type == "date"):
                    continue
                if role == "creator" and any(h in name for h in ROLE_HINTS["approver"]):
                    continue
                found[role] = (alias, column.name)
    return found


def _status(check: Check, roles: dict[str, tuple[str, str]]) -> tuple[str, list[dict[str, str]], list[str]]:
    present = [r for r in check.roles if r in roles]
    columns = [{"table": roles[r][0], "column": roles[r][1]} for r in present]
    missing = [ROLE_LABEL[r] for r in check.roles if r not in roles] + list(check.extra_missing)
    if not missing:
        return "feasible", columns, missing
    return ("partial" if present else "blocked"), columns, missing


def _theme_tests(theme: Theme, ctx: Context, text: dict[str, str]) -> list[str]:
    return [alias for alias in ctx.tests if any(k in text[alias] for k in theme.keywords)]


def demo_assess(ctx: Context) -> dict[str, Any]:
    roles = find_roles(ctx)
    text = {a: _words(f"{t.title} {t.objective_text} {t.description}") for a, t in ctx.tests.items()}
    out: dict[str, Any] = {"tests": [], "requirements": [], "analytics": [], "procedures": [], "actions": []}
    matched: set[str] = set()
    for theme in THEMES:
        tests = _theme_tests(theme, ctx, text)
        if not tests:
            continue
        matched.update(tests)
        requirements = [f"R_{theme.key}_{t}" for t in tests]
        out["requirements"] += [{"ref": f"R_{theme.key}_{t}", "test": t, "text": theme.requirement, "rationale": "Needed to conclude on this test."} for t in tests]
        for index, check in enumerate(theme.checks):
            ref = f"A_{theme.key}_{index}"
            status, columns, missing = _status(check, roles)
            out["analytics"].append({"ref": ref, "title": check.title, "intent": check.intent, "tests": tests, "requirements": requirements,
                                     "columns": columns, "missing": missing, "status": status, "evidence": check.evidence,
                                     "rationale": "A common, practical check for this risk.", "priority": "high" if index == 0 else "medium"})
            if missing:
                kind, title, fields = check.action
                out["actions"].append({"ref": f"Q_{theme.key}_{index}", "title": title or f"Data for “{check.title}”", "type": kind,
                                       "fields": fields or "; ".join(missing), "period": "The audit period", "reason": f"Needed for “{check.title}”.",
                                       "for": [ref], "tests": tests})
        if theme.manual:
            out["procedures"].append({"ref": f"M_{theme.key}", "title": theme.manual, "description": "This cannot be checked from the data.",
                                      "tests": tests, "requirements": requirements, "type": "manual", "rationale": "Evidence outside the tables."})
        if theme.follow_up:
            title, question = theme.follow_up
            out["procedures"].append({"ref": f"F_{theme.key}", "title": title, "description": "Only if the check finds exceptions.",
                                      "tests": tests, "type": "follow_up", "after": f"A_{theme.key}_0", "rationale": "Explains exceptions."})
            out["actions"].append({"ref": f"Q_{theme.key}_f", "title": question, "type": "question", "for": [f"F_{theme.key}"], "tests": tests,
                                   "reason": "Only needed if exceptions are found.", "conditional": True})
    for alias in ctx.tests:
        if alias in matched:
            out["tests"].append({"test": alias, "relevance": "analytics", "note": "The tables hold data this test can use."})
        else:
            manual = any(w in text[alias] for w in MANUAL_WORDS)
            out["tests"].append({"test": alias, "relevance": "not_analytics",
                                 "note": "A manual procedure." if manual else "No data analytics angle found in demo mode."})
    feasible = sum(a["status"] == "feasible" for a in out["analytics"])
    out["summary"] = (f"{feasible} of {len(out['analytics'])} checks are possible with these tables; "
                      f"{sum(not a.get('conditional') for a in out['actions'])} requests would close the gaps.")
    return out


def demo_reassess(ctx: Context) -> dict[str, Any]:
    """Compares a fresh demo answer with the current items by kind and title, and proposes only the differences."""
    fresh = demo_assess(ctx)
    existing = {(i.kind, i.title.lower(), tuple(i.test_ids) if i.kind == "requirement" else ()): alias for alias, i in ctx.items.items() if i.kind != "scope"}
    scoped = {i.test_ids[0]: alias for alias, i in ctx.items.items() if i.kind == "scope" and i.test_ids}
    rename: dict[str, str] = {}
    sections = (("requirements", "requirement"), ("analytics", "analytic"), ("procedures", "procedure"), ("actions", "action"))
    for section, kind in sections:
        for entry in fresh[section]:
            key_tests = (ctx.tests[entry["test"]].id,) if kind == "requirement" else ()
            alias = existing.get((kind, str(entry.get("title") or entry.get("text")).lower(), key_tests))
            if alias:
                rename[entry["ref"]] = alias

    def swap(value: Any) -> Any:
        if isinstance(value, list):
            return [rename.get(v, v) if isinstance(v, str) else v for v in value]
        return rename.get(value, value) if isinstance(value, str) else value

    changes: list[dict[str, Any]] = []
    for entry in fresh["tests"]:
        test_id = ctx.tests[entry["test"]].id
        if test_id not in scoped:
            changes.append({"op": "ADD", "kind": "scope", "ref": f"S_{entry['test']}", "item": entry, "reason": "This test had no assessment yet."})
    kept: set[str] = set()
    for section, kind in sections:
        for entry in fresh[section]:
            item = {k: swap(v) if k in ("requirements", "for", "after") else v for k, v in entry.items()}
            alias = rename.get(entry["ref"])
            if alias:
                kept.add(alias)
                changes.append({"op": "UPDATE", "kind": kind, "ref": alias, "item": item, "reason": "Re-checked against the selected tables."})
            else:
                changes.append({"op": "ADD", "kind": kind, "ref": entry["ref"], "item": item, "reason": "Possible with the new data."})
    feasible_now = {rename.get(a["ref"]) for a in fresh["analytics"] if a["status"] == "feasible"}
    for alias, item in ctx.items.items():
        if item.kind == "action" and item.source == "ai" and alias not in kept:
            served = [ctx.item_alias(f) for f in item.for_ids]
            if served and all(s in feasible_now for s in served):
                changes.append({"op": "RETIRE", "kind": "action", "ref": alias, "reason": "The new data provides what this request asked for."})
    return {"summary": "Demo mode: the checks were compared with the selected tables using fixed rules.", "changes": changes}


def demo_ask(ctx: Context, test_alias: str, request: str) -> dict[str, Any]:
    words = _words(request)
    theme = next((t for t in THEMES if any(k in words for k in t.keywords)), None)
    if theme:
        roles = find_roles(ctx)
        req_ref = f"N_{theme.key}_r"
        changes: list[dict[str, Any]] = [{"op": "ADD", "kind": "requirement", "ref": req_ref, "item": {"test": test_alias, "text": theme.requirement}, "reason": "Asked by the auditor."}]
        for index, check in enumerate(theme.checks):
            status, columns, missing = _status(check, roles)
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

