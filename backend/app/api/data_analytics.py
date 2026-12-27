from collections.abc import Awaitable, Callable
from typing import TypeVar

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.features.data_analytics import tables
from app.features.data_analytics.models import (
    Approve, AssessCreate, AssessmentView, AskAi, ChangeDecision, Handoff, HandoffCreate, ItemCreate, ItemUpdate, LibraryTable,
    LinksUpdate, OpenRun, StatusUpdate, TableVersion, Versioned,
)
from app.features.data_analytics.service import Conflict, data_analytics_service
from app.runtime import actor_id_for_request, ensure_agent_execution_allowed, ensure_project_write_allowed, source_upload_restricted

router = APIRouter(prefix="/api/projects/{project_id}/data-analytics", tags=["data-analytics"])
service = data_analytics_service
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
T = TypeVar("T")


def _guard(call: Callable[[], T]) -> T:
    try:
        return call()
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def _guard_ai(call: Callable[[], Awaitable[T]]) -> T:
    """Conflicts are 409, bad input 400, a missing item 404; anything else is an AI failure (502)."""
    try:
        return await call()
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError, HTTPException):
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"The AI step could not be completed: {exc}") from exc


@router.get("/tables", response_model=list[LibraryTable])
def list_tables(project_id: str) -> list[LibraryTable]:
    return tables.library(project_id)


@router.post("/tables", response_model=TableVersion)
async def upload_table(request: Request, project_id: str, name: str = Query(max_length=200)) -> TableVersion:
    """Body: the gzip-compressed CSV. Stored once in the project's shared file storage."""
    ensure_project_write_allowed(request, project_id)
    body = await request.body()
    if len(body) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The file is too large.")
    try:
        return tables.upload(project_id, body, name, source_upload_restricted(request))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.delete("/tables/{table_id}", response_model=list[LibraryTable])
def remove_table(request: Request, project_id: str, table_id: str) -> list[LibraryTable]:
    ensure_project_write_allowed(request, project_id)
    try:
        tables.remove(project_id, table_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return tables.library(project_id)


@router.get("/tables/{table_id}/file")
def open_table(project_id: str, table_id: str) -> FileResponse:
    """The CSV itself, as stored. Only tables of this project's library can be opened."""
    entry = next((t for t in tables.library(project_id) if t.id == table_id), None)
    if not entry:
        raise HTTPException(status_code=404, detail="This table is not in the project's library.")
    return FileResponse(tables.file_path(project_id, table_id), media_type="text/csv", filename=entry.name, headers={"Content-Encoding": "gzip"})


@router.get("/assessment", response_model=AssessmentView | None)
def get_assessment(project_id: str) -> AssessmentView | None:
    return service.view(project_id)


@router.post("/assessment", response_model=AssessmentView)
async def assess(request: Request, project_id: str, body: AssessCreate) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    ensure_agent_execution_allowed(request)
    return await _guard_ai(lambda: service.assess(project_id, body, actor_id_for_request(request)))


@router.post("/assessment/open", response_model=AssessmentView)
def open_run(request: Request, project_id: str, body: OpenRun) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.open_run(project_id, body.run_id, body.version))


@router.post("/assessment/ask", response_model=AssessmentView)
async def ask(request: Request, project_id: str, body: AskAi) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    ensure_agent_execution_allowed(request)
    return await _guard_ai(lambda: service.ask(project_id, body, actor_id_for_request(request)))


@router.post("/assessment/changes", response_model=AssessmentView)
def decide(request: Request, project_id: str, body: ChangeDecision) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.decide(project_id, body))


@router.post("/assessment/items", response_model=AssessmentView)
def add_item(request: Request, project_id: str, body: ItemCreate) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.add_item(project_id, body))


@router.put("/assessment/items/{item_id}", response_model=AssessmentView)
def update_item(request: Request, project_id: str, item_id: str, body: ItemUpdate) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.update_item(project_id, item_id, body))


@router.delete("/assessment/items/{item_id}", response_model=AssessmentView)
def retire_item(request: Request, project_id: str, item_id: str, version: int) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.retire_item(project_id, item_id, version))


@router.post("/assessment/undo", response_model=AssessmentView)
def undo_removal(request: Request, project_id: str, body: Versioned) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.undo_removal(project_id, body.version))


@router.put("/assessment/links", response_model=AssessmentView)
def set_links(request: Request, project_id: str, body: LinksUpdate) -> AssessmentView:
    """Replaces the links the auditor named; links found in the values are not touched."""
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.set_links(project_id, body))


@router.put("/assessment/items/{item_id}/status", response_model=AssessmentView)
def set_status(request: Request, project_id: str, item_id: str, body: StatusUpdate) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.set_status(project_id, item_id, body))


@router.post("/assessment/approve", response_model=AssessmentView)
def approve(request: Request, project_id: str, body: Approve) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.approve(project_id, body.test_ids, body.version, body.approved))


@router.post("/assessment/handoffs", response_model=AssessmentView)
def handoff(request: Request, project_id: str, body: HandoffCreate) -> AssessmentView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.handoff(project_id, body))


@router.get("/handoffs", response_model=list[Handoff])
def list_handoffs(project_id: str) -> list[Handoff]:
    return service.handoffs(project_id)
