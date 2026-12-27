"""Demo mode: no AI writes the steps. One fixed, honest check that works on any table: records with blank fields."""
from __future__ import annotations

from typing import Any

from app.features.data_analytics.execution.loading import ROW, Column, quote


def demo_steps(schema: dict[str, list[Column]], used: dict[str, list[str]]) -> dict[str, Any]:
    name = max(used, key=lambda t: len(used[t])) if used else next(iter(schema))
    columns = used.get(name) or [c.sql for c in schema[name][:5]]
    shown = ", ".join([f'{ROW} AS "Row in file"', *(quote(c) for c in columns)])
    blank = " + ".join(f"({quote(c)} IS NULL)" for c in columns)
    return {
        "explanation": "Demo mode has no AI, so this only lists records with blank fields among the columns of the check.",
        "steps": [
            {"name": "needed_fields", "title": "Take the fields of the check", "summary": "Keeps the columns the check uses, for every record, and counts the blank ones.",
             "sql": f'SELECT {shown}, {blank} AS "Blank fields" FROM {quote(name)}'},
            {"name": "blank_fields", "title": "Records with blank fields", "summary": "Lists the records where at least one of these fields is blank.",
             "sql": 'SELECT * FROM needed_fields WHERE "Blank fields" > 0 ORDER BY "Blank fields" DESC, "Row in file"'},
        ],
        "population": name, "result": "exceptions", "assumptions": [],
    }
