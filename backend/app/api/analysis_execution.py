from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from app.api.data_analytics import _guard, _guard_ai
from app.features.data_analytics.execution.models import Accept, AnalysisView, Approve, Ask, Decide, Rows, Write
from app.features.data_analytics.execution.service import execution_service as service
from app.runtime import actor_id_for_request, ensure_agent_execution_allowed, ensure_project_write_allowed

router = APIRouter(prefix="/api/projects/{project_id}/data-analytics/analyses", tags=["analysis-execution"])


@router.get("", response_model=list[AnalysisView])
def list_analyses(project_id: str) -> list[AnalysisView]:
    return service.list(project_id)


@router.get("/{analysis_id}", response_model=AnalysisView)
def get_analysis(project_id: str, analysis_id: str) -> AnalysisView:
    return service.get(project_id, analysis_id)


@router.post("/{analysis_id}/prepare", response_model=AnalysisView)
async def prepare(request: Request, project_id: str, analysis_id: str, body: Write) -> AnalysisView:
    ensure_project_write_allowed(request, project_id)
    ensure_agent_execution_allowed(request)
    return await _guard_ai(lambda: service.prepare(project_id, analysis_id, body.version, actor_id_for_request(request)))


@router.post("/{analysis_id}/ask", response_model=AnalysisView)
async def ask(request: Request, project_id: str, analysis_id: str, body: Ask) -> AnalysisView:
    ensure_project_write_allowed(request, project_id)
    ensure_agent_execution_allowed(request)
    return await _guard_ai(lambda: service.ask(project_id, analysis_id, body, actor_id_for_request(request)))


@router.post("/{analysis_id}/proposal", response_model=AnalysisView)
def decide(request: Request, project_id: str, analysis_id: str, body: Decide) -> AnalysisView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.decide(project_id, analysis_id, body))


@router.post("/{analysis_id}/approve", response_model=AnalysisView)
def approve(request: Request, project_id: str, analysis_id: str, body: Approve) -> AnalysisView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.approve(project_id, analysis_id, body, actor_id_for_request(request)))


@router.post("/{analysis_id}/run", response_model=AnalysisView)
def run(request: Request, project_id: str, analysis_id: str, body: Write) -> AnalysisView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.run(project_id, analysis_id, body.version))


@router.post("/{analysis_id}/cancel", response_model=AnalysisView)
def cancel(request: Request, project_id: str, analysis_id: str) -> AnalysisView:
    ensure_project_write_allowed(request, project_id)
    return service.cancel(project_id, analysis_id)


@router.post("/{analysis_id}/accept", response_model=AnalysisView)
def accept(request: Request, project_id: str, analysis_id: str, body: Accept) -> AnalysisView:
    ensure_project_write_allowed(request, project_id)
    return _guard(lambda: service.accept(project_id, analysis_id, body))


@router.get("/{analysis_id}/runs/{run_id}/rows", response_model=Rows)
def rows(project_id: str, analysis_id: str, run_id: str, step: str = "", offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)) -> Rows:
    """One page of the result, or the first rows of an earlier step."""
    return service.rows(project_id, analysis_id, run_id, step, offset, limit)


@router.get("/{analysis_id}/runs/{run_id}/file")
def download(project_id: str, analysis_id: str, run_id: str) -> StreamingResponse:
    name, lines = service.csv(project_id, analysis_id, run_id)
    return StreamingResponse(lines, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})
