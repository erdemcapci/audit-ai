"""Reads saved results of Analysis Execution for sampling. A result file never changes, so its summary can be kept."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from app.features.data_analytics.execution.engine import RESULT
from app.features.data_analytics.execution.loading import quote
from app.features.data_analytics.sampling.models import ColumnSummary, Group
from app.features.data_analytics.sampling.selection import MAX_GROUPS, group_of, label


def _open(path: Path):
    return closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True))


def max_groups(records: int) -> int:
    return min(MAX_GROUPS, records // 2)


@lru_cache(maxsize=32)
def summary(path: Path) -> tuple[ColumnSummary, ...]:
    """What each column holds, without the record id."""
    with _open(path) as db:
        total, *_ = db.execute(f"SELECT count(*) FROM {RESULT}").fetchone()
        found = []
        for name in [r[1] for r in db.execute(f"PRAGMA table_info({RESULT})")][1:]:
            c = quote(name)
            filled, distinct, numbers = db.execute(f"SELECT count({c}), count(DISTINCT {c}), count(CASE WHEN typeof({c}) IN ('integer', 'real') THEN 1 END) FROM {RESULT}").fetchone()
            column = ColumnSummary(name=name, number=0 < filled == numbers, filled=filled, distinct=distinct)
            if column.number:
                column.lowest, column.highest, column.total = db.execute(f"SELECT min({c}), max({c}), total({c}) FROM {RESULT}").fetchone()
            if distinct <= MAX_GROUPS:
                counts: dict[str, int] = {}
                for value, n in db.execute(f"SELECT {c}, count(*) FROM {RESULT} GROUP BY {c}"):
                    counts[label(value)] = counts.get(label(value), 0) + n
                if 2 <= len(counts) <= max_groups(total):
                    column.groups = [Group(value=v, records=n, selected=0) for v, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]
            found.append(column)
        return tuple(found)


def values(path: Path, columns: list[str]) -> tuple[list[str], list[tuple]]:
    """All record ids, in the order of the result, with the values of these columns."""
    with _open(path) as db:
        first = quote(next(iter(db.execute(f"PRAGMA table_info({RESULT})")))[1])
        rows = db.execute(f"SELECT {', '.join([first, *map(quote, columns)])} FROM {RESULT} ORDER BY rowid").fetchall()
    return [r[0] for r in rows], [r[1:] for r in rows]


def group_count(path: Path, columns: list[str]) -> int:
    """How many groups the values of these columns make together."""
    return len({group_of(row) for row in values(path, columns)[1]})


def records(path: Path, ids: list[str]) -> tuple[list[str], list[tuple]]:
    """The whole rows of these records, in the given order."""
    with _open(path) as db:
        names = [r[1] for r in db.execute(f"PRAGMA table_info({RESULT})")]
        found = {}
        for start in range(0, len(ids), 500):
            part = [int(i.rsplit("-", 1)[-1]) for i in ids[start:start + 500]]
            found.update((r[0], r) for r in db.execute(f"SELECT * FROM {RESULT} WHERE rowid IN ({','.join('?' * len(part))})", part))
    return names, [found[i] for i in ids]
