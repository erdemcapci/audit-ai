"""Files of the feature, under `<project>/data_analytics/`:
assessment.json (the current assessment), archive/<id>.json (earlier ones, kept after Start fresh),
handoffs.json (approved analytics handed to Analysis Execution), tables.json (column profiles, see tables.py)."""
from __future__ import annotations

import re
from pathlib import Path

from app.features.data_analytics.models import Assessment, Handoff
from app.store.project_store import project_store

ASSESSMENT_ID = re.compile(r"^as_[a-f0-9]{10}$")


def _root(project_id: str) -> Path:
    return project_store.project_dir(project_id) / "data_analytics"


def load(project_id: str) -> Assessment | None:
    raw = project_store.file_store.read_json(_root(project_id) / "assessment.json", None)
    return Assessment.model_validate(raw) if raw else None


def save(project_id: str, assessment: Assessment) -> None:
    project_store.file_store.write_json(_root(project_id) / "assessment.json", assessment.model_dump())


def archive(project_id: str, assessment: Assessment) -> None:
    """Keeps the whole assessment, with every revision, before a fresh one replaces it."""
    if not ASSESSMENT_ID.match(assessment.id):
        raise ValueError("Invalid assessment id.")
    project_store.file_store.write_json(_root(project_id) / "archive" / f"{assessment.id}.json", assessment.model_dump())


def archived(project_id: str) -> list[dict[str, str | int]]:
    folder = _root(project_id) / "archive"
    if not folder.exists():
        return []
    entries = []
    for path in folder.glob("as_*.json"):
        a = Assessment.model_validate(project_store.file_store.read_json(path, {}))
        entries.append({"id": a.id, "created_at": a.created_at, "updated_at": a.updated_at, "items": sum(not i.retired for i in a.items)})
    return sorted(entries, key=lambda e: str(e["created_at"]), reverse=True)


def handoffs(project_id: str) -> list[Handoff]:
    return [Handoff.model_validate(h) for h in project_store.file_store.read_json(_root(project_id) / "handoffs.json", [])]


def save_handoffs(project_id: str, records: list[Handoff]) -> None:
    project_store.file_store.write_json(_root(project_id) / "handoffs.json", [h.model_dump() for h in records])
