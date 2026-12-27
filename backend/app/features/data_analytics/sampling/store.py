"""Files of Sampling: `<project>/data_analytics/samples/<check id>.json`."""
from __future__ import annotations

from pathlib import Path

from app.features.data_analytics.execution.store import SAFE_ID
from app.features.data_analytics.sampling.models import Sampling
from app.store.project_store import project_store


def _path(project_id: str, check_id: str) -> Path:
    if not SAFE_ID.match(check_id):
        raise ValueError("Invalid id.")
    return project_store.project_dir(project_id) / "data_analytics" / "samples" / f"{check_id}.json"


def load(project_id: str, check_id: str) -> Sampling:
    raw = project_store.file_store.read_json(_path(project_id, check_id), None)
    return Sampling.model_validate(raw) if raw else Sampling(id=check_id)


def save(project_id: str, sampling: Sampling) -> None:
    project_store.file_store.write_json(_path(project_id, sampling.id), sampling.model_dump())
