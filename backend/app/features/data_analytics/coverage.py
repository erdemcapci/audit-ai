"""Coverage is calculated by code, per audit test, from its requirements:
- a requirement is supported by data when a feasible analytic links it, partly when only a partial one does,
  otherwise it is a gap;
- several analytics on one requirement count once;
- the count is "supported of total", with partial support shown apart and never as a fraction."""
from __future__ import annotations

from app.features.data_analytics.models import Item, RequirementSupport, TestCoverage, Totals


def is_approved(item: Item) -> bool:
    return item.approved_revision == item.revision


def test_items(items: list[Item], test_id: str) -> list[Item]:
    return [i for i in items if not i.retired and test_id in i.test_ids]


def test_coverage(items: list[Item], test_id: str, unlinked: set[str] = frozenset()) -> TestCoverage:
    linked = test_items(items, test_id)
    scope = next((i for i in linked if i.kind == "scope"), None)
    approved = bool(linked) and all(is_approved(i) for i in linked)
    changed = any(i.approved_revision and not is_approved(i) for i in linked)
    if not scope:
        return TestCoverage(test_id=test_id, state="not_assessed")
    analytics = [i for i in linked if i.kind == "analytic"]
    if scope.relevance == "not_analytics" and not analytics:
        return TestCoverage(test_id=test_id, state="not_analytics", approved=approved, changed=changed)
    supports = []
    for requirement in (i for i in linked if i.kind == "requirement"):
        # Tables that cannot be joined never support a requirement fully, whatever the item says.
        statuses = {"partial" if a.id in unlinked and a.status == "feasible" else a.status for a in analytics if requirement.id in a.requirement_ids}
        if "feasible" in statuses:
            support = "data"
        elif "partial" in statuses:
            support = "partial"
        else:
            support = "gap"
        supports.append(RequirementSupport(requirement_id=requirement.id, support=support))
    counts = {k: sum(s.support == k for s in supports) for k in ("data", "partial", "gap")}
    if counts["data"] == len(supports) and (supports or {a.status for a in analytics if a.id not in unlinked} == {"feasible"} and len(analytics)):
        state = "covered"
    elif counts["data"] or counts["partial"] or any(a.status in ("feasible", "partial") for a in analytics):  # a check that can run is never "needs data"
        state = "partly"
    else:
        state = "no_data"
    return TestCoverage(test_id=test_id, state=state, requirements=supports, supported=counts["data"], partial=counts["partial"], gaps=counts["gap"], total=len(supports), approved=approved, changed=changed)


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
        additional=sum(i.kind == "analytic" and i.status != "feasible" for i in live),
        open_actions=sum(i.kind == "action" and i.request_status == "pending" for i in live),
        approved_tests=sum(c.approved and c.state != "not_assessed" for c in coverage),
    )


def affected(items: list[Item], table_ids: list[str]) -> list[str]:
    """Analytics that use a table no longer selected: they need a review, nothing else is touched."""
    selected = set(table_ids)
    return [i.id for i in items if not i.retired and i.kind == "analytic" and any(c.table not in selected for c in i.columns)]
