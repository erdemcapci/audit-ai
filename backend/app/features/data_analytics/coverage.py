"""Coverage is calculated by code, per audit test, from its requirements:
- a requirement is supported by data when a feasible analytic links it, partly when only a partial one does,
  manual when only a manual procedure does, otherwise it is a gap;
- several analytics on one requirement count once; conditional follow-ups are not requirements;
- the count is "supported of total", with partial support shown apart and never as a fraction."""
from __future__ import annotations

from app.features.data_analytics.models import Item, RequirementSupport, TestCoverage, Totals


def is_approved(item: Item) -> bool:
    return item.approved_revision == item.revision


def test_items(items: list[Item], test_id: str) -> list[Item]:
    return [i for i in items if not i.retired and test_id in i.test_ids]


def test_coverage(items: list[Item], test_id: str) -> TestCoverage:
    linked = test_items(items, test_id)
    scope = next((i for i in linked if i.kind == "scope"), None)
    approved = bool(linked) and all(is_approved(i) for i in linked)
    changed = any(i.approved_revision and not is_approved(i) for i in linked)
    if not scope:
        return TestCoverage(test_id=test_id, state="not_assessed")
    if scope.relevance == "not_analytics":
        return TestCoverage(test_id=test_id, state="not_analytics", approved=approved, changed=changed)
    analytics = [i for i in linked if i.kind == "analytic"]
    manual = [i for i in linked if i.kind == "procedure" and i.procedure_type == "manual"]
    supports = []
    for requirement in (i for i in linked if i.kind == "requirement"):
        statuses = {a.status for a in analytics if requirement.id in a.requirement_ids}
        if "feasible" in statuses:
            support = "data"
        elif "partial" in statuses:
            support = "partial"
        elif any(requirement.id in p.requirement_ids for p in manual):
            support = "manual"
        else:
            support = "gap"
        supports.append(RequirementSupport(requirement_id=requirement.id, support=support))
    counts = {k: sum(s.support == k for s in supports) for k in ("data", "partial", "manual", "gap")}
    if supports and counts["data"] == len(supports):
        state = "covered"
    elif counts["data"] or counts["partial"] or (not supports and any(a.status in ("feasible", "partial") for a in analytics)):
        state = "partly"
    else:
        state = "no_data"
    return TestCoverage(test_id=test_id, state=state, requirements=supports, supported=counts["data"], partial=counts["partial"],
                        manual=counts["manual"], gaps=counts["gap"], total=len(supports), approved=approved, changed=changed)


def totals(items: list[Item], coverage: list[TestCoverage]) -> Totals:
    in_plan = {c.test_id for c in coverage}
    live = [i for i in items if not i.retired and set(i.test_ids) & in_plan]
    return Totals(
        tests=len(coverage),
        analytics_relevant=sum(c.state in ("no_data", "partly", "covered") for c in coverage),
        not_analytics=sum(c.state == "not_analytics" for c in coverage),
        not_assessed=sum(c.state == "not_assessed" for c in coverage),
        requirements=sum(c.total for c in coverage),
        supported=sum(c.supported for c in coverage),
        partial=sum(c.partial for c in coverage),
        feasible_analytics=sum(i.kind == "analytic" and i.status == "feasible" for i in live),
        additional=sum((i.kind == "analytic" and i.status != "feasible") or i.kind == "procedure" for i in live),
        open_actions=sum(i.kind == "action" and i.request_status == "pending" and not i.conditional for i in live),
        approved_tests=sum(c.approved and c.state != "not_assessed" for c in coverage),
    )


def affected(items: list[Item], table_ids: list[str]) -> list[str]:
    """Analytics that use a table no longer selected: they need a review, nothing else is touched."""
    selected = set(table_ids)
    return [i.id for i in items if not i.retired and i.kind == "analytic" and any(c.table not in selected for c in i.columns)]
