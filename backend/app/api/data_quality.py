from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.features.data_quality.ai_plan import data_quality_ai_plan_service
from app.features.data_quality.interpret import data_quality_interpretation_service
from app.features.data_quality.models import AiPlanRequest, AiPlanResponse, DataQualityRun, DataQualityRunCreate, DataQualityRunSummary, SavedRule, StoredSourceFile
from app.features.data_quality.store import data_quality_store
from app.models import MessageResponse
from app.features.data_quality.samples import SAMPLE_FILE_HASHES, SAMPLE_MAX_BYTES
from app.runtime import actor_id_for_request, ensure_agent_execution_allowed, ensure_data_quality_write_allowed, source_upload_restricted


router = APIRouter(prefix="/api/projects/{project_id}/data-quality", tags=["data-quality"])

MAX_UPLOAD_BYTES = 200 * 1024 * 1024


@router.get("/runs", response_model=list[DataQualityRunSummary])
def list_runs(project_id: str) -> list[DataQualityRunSummary]:
    return data_quality_store.list_runs(project_id)


@router.get("/runs/{run_id}", response_model=DataQualityRun)
def get_run(project_id: str, run_id: str) -> DataQualityRun:
    return data_quality_store.get_run(project_id, run_id)


@router.post("/runs", response_model=DataQualityRun)
def create_run(request: Request, project_id: str, payload: DataQualityRunCreate) -> DataQualityRun:
    ensure_data_quality_write_allowed(request, project_id)
    return data_quality_store.create_run(project_id, payload)


@router.delete("/runs/{run_id}", response_model=MessageResponse)
def delete_run(request: Request, project_id: str, run_id: str) -> MessageResponse:
    ensure_data_quality_write_allowed(request, project_id)
    data_quality_store.delete_run(project_id, run_id)
    return MessageResponse(message="Run deleted")


@router.post("/files", response_model=StoredSourceFile)
async def upload_file(request: Request, project_id: str) -> StoredSourceFile:
    """Body: the gzip-compressed source file. Returns the SHA-256 of its uncompressed content.
    Hosted visitors can only store the bundled sample files."""
    ensure_data_quality_write_allowed(request, project_id)
    restricted = source_upload_restricted(request)
    limit = SAMPLE_MAX_BYTES if restricted else MAX_UPLOAD_BYTES
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(status_code=413, detail="The source file is too large to store.")
    body = await request.body()
    if len(body) > limit:
        raise HTTPException(status_code=413, detail="The source file is too large to store.")
    if not restricted:
        return data_quality_store.store_file(project_id, body)
    try:
        return data_quality_store.store_file(project_id, body, allowed_hashes=SAMPLE_FILE_HASHES, max_bytes=SAMPLE_MAX_BYTES)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/files/{content_hash}")
def download_file(project_id: str, content_hash: str) -> FileResponse:
    return FileResponse(data_quality_store.file_path(project_id, content_hash), media_type="application/gzip")


@router.post("/plan", response_model=AiPlanResponse)
async def ai_plan(request: Request, project_id: str, payload: AiPlanRequest) -> AiPlanResponse:
    """AI review of the proposed test plan. Nothing is saved here; the run saves what the auditor accepts."""
    ensure_data_quality_write_allowed(request, project_id)
    ensure_agent_execution_allowed(request)
    try:
        return await data_quality_ai_plan_service.review(project_id, payload, actor_id_for_request(request))
    except FileNotFoundError:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"The AI review could not be completed: {exc}") from exc


@router.post("/runs/{run_id}/interpret", response_model=DataQualityRun)
async def interpret_run(request: Request, project_id: str, run_id: str) -> DataQualityRun:
    """AI interpretation of a saved run's results; the run is saved with it and returned."""
    ensure_data_quality_write_allowed(request, project_id)
    ensure_agent_execution_allowed(request)
    data_quality_store.get_run(project_id, run_id)  # unknown run -> 404, invalid id -> 400, before any AI call
    try:
        return await data_quality_interpretation_service.interpret(project_id, run_id, actor_id_for_request(request))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"The AI interpretation could not be completed: {exc}") from exc


@router.get("/rules", response_model=list[SavedRule])
def list_rules(project_id: str) -> list[SavedRule]:
    return data_quality_store.list_rules(project_id)


@router.put("/rules", response_model=list[SavedRule])
def save_rules(request: Request, project_id: str, rules: list[SavedRule]) -> list[SavedRule]:
    ensure_data_quality_write_allowed(request, project_id)
    return data_quality_store.save_rules(project_id, rules)


@router.delete("/runs/{run_id}/file", response_model=DataQualityRun)
def delete_run_file(request: Request, project_id: str, run_id: str) -> DataQualityRun:
    ensure_data_quality_write_allowed(request, project_id)
    return data_quality_store.delete_run_file(project_id, run_id)
