"""Files of the feature, under `<project>/data_analytics/`:
assessment.json (the current assessment), archive/<id>.json (runs that were replaced),
handoffs.json (approved analytics handed to Analysis Execution), tables.json (column profiles, see tables.py)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.features.data_analytics.models import Assessment, Handoff
from app.store.project_store import project_store

ASSESSMENT_ID = re.compile(r"^as_[a-f0-9]{10}$")


def _root(project_id: str) -> Path:
    return project_store.project_dir(project_id) / "data_analytics"


def _read(raw: dict[str, Any]) -> Assessment:
    """Earlier assessments also held work by hand: procedures, and requests for documents, interviews or inspections.
    They are left out, with the requests that only served them."""
    def outside(i: dict[str, Any]) -> bool:
        body = i.get("content") or i
        return i.get("kind") == "procedure" or body.get("action_type") in ("document", "interview", "inspection") or bool(body.get("conditional"))

    gone = {i["id"] for i in raw.get("items", []) if outside(i)}
    for key in ("items", "undo", "pending"):
        kept = [i for i in raw.get(key, []) if not outside(i) and not (i.get("for_ids") and set(i["for_ids"]) <= gone)]
        for i in kept:
            i["for_ids"] = [f for f in i.get("for_ids", []) if f not in gone]
            i["history"] = [h for h in i.get("history", []) if not outside({"content": h["content"]})]
        raw[key] = kept
    for i in raw.get("items", []):  # runs saved before each revision kept its model
        for h in i["history"]:
            if h["source"] == "ai" and h["op"] == "ADD" and not h.get("model") and h["at"][:16] == raw["created_at"][:16]:
                h["model"] = raw.get("model", "")
    return Assessment.model_validate(raw)


def load(project_id: str) -> Assessment | None:
    raw = project_store.file_store.read_json(_root(project_id) / "assessment.json", None)
    return _read(raw) if raw else None


def save(project_id: str, assessment: Assessment) -> None:
    project_store.file_store.write_json(_root(project_id) / "assessment.json", assessment.model_dump())


def archive(project_id: str, assessment: Assessment) -> None:
    """Keeps the whole assessment, with every revision, before another run replaces it."""
    if not ASSESSMENT_ID.match(assessment.id):
        raise ValueError("Invalid assessment id.")
    project_store.file_store.write_json(_root(project_id) / "archive" / f"{assessment.id}.json", assessment.model_dump())


def archived(project_id: str, assessment_id: str) -> Assessment | None:
    if not ASSESSMENT_ID.match(assessment_id):
        return None
    raw = project_store.file_store.read_json(_root(project_id) / "archive" / f"{assessment_id}.json", None)
    return _read(raw) if raw else None


def runs(project_id: str, current: Assessment) -> list[tuple[str, str, int]]:
    """Id, date and number of tables of every run that is kept, oldest first."""
    found = {current.id: (current.id, current.created_at, len(current.table_ids))}
    for path in (_root(project_id) / "archive").glob("as_*.json"):
        raw = project_store.file_store.read_json(path, None)
        if raw and raw["id"] not in found:
            found[raw["id"]] = (raw["id"], raw["created_at"], len(raw["table_ids"]))
    return sorted(found.values(), key=lambda r: r[1])


def handoffs(project_id: str) -> list[Handoff]:
    return [Handoff.model_validate(h) for h in project_store.file_store.read_json(_root(project_id) / "handoffs.json", [])]


def save_handoffs(project_id: str, records: list[Handoff]) -> None:
    project_store.file_store.write_json(_root(project_id) / "handoffs.json", [h.model_dump() for h in records])
