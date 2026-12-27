"""Selects the records. No AI and no chance: the same result, plan and seed always give the same records, on every computer."""
from __future__ import annotations

import hashlib
from collections import defaultdict

from app.features.data_analytics.sampling.models import Group, Plan

ALGORITHM = "sha256-order-1"
MAX_SIZE = 10_000  # to look at by hand; also keeps the Excel file usable
MAX_GROUPS = 50
EMPTY = "(empty)"
SEPARATOR = " · "  # between the values of a group of several columns


def label(value) -> str:
    return EMPTY if value is None or str(value).strip() == "" else str(value)


def group_of(row: tuple) -> tuple[str, ...]:
    return tuple(label(v) for v in row)


def select(ids: list[str], rows: list[tuple], plan: Plan) -> tuple[list[str], list[Group]]:
    """`rows`: the values of the plan's columns for each record. Returns the chosen ids in the order of the result."""
    if plan.size > len(ids):
        raise ValueError(f"The result has only {len(ids):,} records.")
    if plan.size > MAX_SIZE:
        raise ValueError(f"A sample can have up to {MAX_SIZE:,} records.")
    groups: list[Group] = []
    if plan.method == "all":
        chosen = set(ids)
    elif plan.method == "random":
        chosen = set(_shuffled(ids, plan.seed)[: plan.size])
    elif plan.method == "highest":
        chosen = {ids[i] for i in _highest(rows, plan)}
    else:
        members: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for record, row in zip(ids, rows):
            members[group_of(row)].append(record)
        order = sorted(members, key=lambda g: (-len(members[g]), g))
        counts = shares([len(members[g]) for g in order], plan.size, plan.share == "equal")
        chosen = {r for g, n in zip(order, counts) for r in _shuffled(members[g], plan.seed)[:n]}
        groups = [Group(value=SEPARATOR.join(g), records=len(members[g]), selected=n) for g, n in zip(order, counts)]
    return [i for i in ids if i in chosen], groups


def _highest(rows: list[tuple], plan: Plan) -> set[int]:
    """The columns take turns: each adds its highest record that is not chosen yet. Equal values: first in the result first."""
    filled = sum(any(v is not None for v in row) for row in rows)
    if plan.size > filled:
        raise ValueError(f"Only {filled:,} records have a value in {names(plan.columns, 'or')}.")
    orders = [iter(sorted((i for i, row in enumerate(rows) if row[c] is not None), key=lambda i: (-rows[i][c], i))) for c in range(len(plan.columns))]
    chosen: set[int] = set()
    while len(chosen) < plan.size:
        for order in orders:
            best = next((i for i in order if i not in chosen), None)
            if best is not None and len(chosen) < plan.size:
                chosen.add(best)
    return chosen


def names(columns: list[str], word: str = "and") -> str:
    quoted = [f"“{c}”" for c in columns]
    return f" {word} ".join([", ".join(quoted[:-1]), quoted[-1]] if len(quoted) > 1 else quoted)


def shares(sizes: list[int], total: int, equal: bool) -> list[int]:
    """How many records each group gets. Every group gets one while there are enough; the largest groups come first."""
    counts = [1 if i < total else 0 for i in range(len(sizes))]
    everything = sum(sizes)
    for _ in range(total - sum(counts)):
        room = [i for i, n in enumerate(counts) if n < sizes[i]]
        if equal:
            best = min(room, key=lambda i: (counts[i], i))
        else:  # the group that is furthest behind its share; whole numbers, so that nothing depends on rounding
            best = max(room, key=lambda i: (sizes[i] * total - counts[i] * everything, -i))
        counts[best] += 1
    return counts


def _shuffled(ids: list[str], seed: int | None) -> list[str]:
    """In an order that only depends on the seed. Uses the record's number, so it does not depend on the id of the table."""
    return sorted(ids, key=lambda i: (hashlib.sha256(f"{seed}:{i.rsplit('-', 1)[-1]}".encode()).hexdigest(), i))
