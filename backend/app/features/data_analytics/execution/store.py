"""Files of Analysis Execution, under `<project>/data_analytics/analyses/`:
<check id>.json (steps, approval and runs) and <check id>/<run id>.db (the result of one run, never changed)."""
from __future__ import annotations

import re
from pathlib import Path

from app.features.data_analytics.execution.models import Analysis
from app.store.project_store import project_store

SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def _root(project_id: str) -> Path:
    return project_store.project_dir(project_id) / "data_analytics" / "analyses"


def _safe(value: str) -> str:
    if not SAFE_ID.match(value):
        raise ValueError("Invalid id.")
    return value


def load(project_id: str, analysis_id: str) -> Analysis:
    raw = project_store.file_store.read_json(_root(project_id) / f"{_safe(analysis_id)}.json", None)
    return Analysis.model_validate(raw) if raw else Analysis(id=analysis_id)


def save(project_id: str, analysis: Analysis) -> None:
    project_store.file_store.write_json(_root(project_id) / f"{_safe(analysis.id)}.json", analysis.model_dump())


def result_path(project_id: str, analysis_id: str, run_id: str) -> Path:
    return _root(project_id) / _safe(analysis_id) / f"{_safe(run_id)}.db"
