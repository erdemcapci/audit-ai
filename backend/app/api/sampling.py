from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from app.api.data_analytics import _guard, _guard_ai
from app.features.data_analytics.execution.models import Rows
from app.features.data_analytics.sampling.models import Create, SamplingView, Write
from app.features.data_analytics.sampling.service import sampling_service as service
from app.runtime import actor_id_for_request, ensure_agent_execution_allowed, ensure_project_write_allowed

router = APIRouter(prefix="/api/projects/{project_id}/data-analytics/samples", tags=["sampling"])


@router.get("", response_model=list[SamplingView])
def list_results(project_id: str) -> list[SamplingView]:
    return service.list(project_id)


@router.get("/{check_id}", response_model=SamplingView)
def get_result(project_id: str, check_id: str) -> SamplingView:
    return service.get(project_id, check_id)


@router.post("/{check_id}/suggest", response_model=SamplingView)
async def suggest(request: Request, project_id: str, check_id: str, body: Write) -> SamplingView:
    ensure_project_write_allowed(request, project_id)
    ensure_agent_execution_allowed(request)
    return await _guard_ai(lambda: service.suggest(project_id, check_id, body, actor_id_for_request(request)))


@router.post("/{check_id}", response_model=SamplingView)
def create(request: Request, project_id: str, check_id: str, body: Create) -> SamplingView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.create(project_id, check_id, body, actor_id_for_request(request)))


@router.get("/{check_id}/{sample_id}/rows", response_model=Rows)
def rows(project_id: str, check_id: str, sample_id: str, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)) -> Rows:
    return service.rows(project_id, check_id, sample_id, offset, limit)


@router.get("/{check_id}/{sample_id}/file")
def download(project_id: str, check_id: str, sample_id: str) -> Response:
    name, content = service.excel(project_id, check_id, sample_id)
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{name}"'})
