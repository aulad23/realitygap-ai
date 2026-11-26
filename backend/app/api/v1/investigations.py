"""Investigation endpoints: CRUD, run, claims, findings list, report."""

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import JSONResponse

from app import schemas
from app.api.v1.deps import (
    DEFAULT_PAGE_LIMIT,
    AdminDep,
    ContextDep,
    IdempotencyKeyDep,
    LimitDep,
    OffsetDep,
    SessionDep,
    WriterDep,
)
from app.services import (
    claim_service,
    finding_service,
    investigation_service,
    report_service,
    run_service,
)

router = APIRouter(prefix="/investigations", tags=["investigations"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=schemas.Investigation)
def create_investigation(
    body: schemas.InvestigationCreate, session: SessionDep, ctx: WriterDep
) -> schemas.Investigation:
    return investigation_service.create_investigation(session, ctx, body)


@router.get("", response_model=schemas.Page[schemas.Investigation])
def list_investigations(
    session: SessionDep,
    ctx: ContextDep,
    limit: LimitDep = DEFAULT_PAGE_LIMIT,
    offset: OffsetDep = 0,
) -> schemas.Page[schemas.Investigation]:
    return investigation_service.list_investigations(session, ctx, limit=limit, offset=offset)


@router.get("/{investigation_id}", response_model=schemas.InvestigationDetail)
def get_investigation(
    investigation_id: str, session: SessionDep, ctx: ContextDep
) -> schemas.InvestigationDetail:
    return investigation_service.get_investigation_detail(session, ctx, investigation_id)


@router.delete("/{investigation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_investigation(investigation_id: str, session: SessionDep, ctx: AdminDep) -> Response:
    investigation_service.delete_investigation(session, ctx, investigation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{investigation_id}/run",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=schemas.RunJobResponse,
)
def run_investigation(
    investigation_id: str,
    session: SessionDep,
    ctx: WriterDep,
    idempotency_key: IdempotencyKeyDep = None,
) -> schemas.RunJobResponse:
    return run_service.request_run(session, ctx, investigation_id, idempotency_key=idempotency_key)


@router.get("/{investigation_id}/claims", response_model=schemas.Page[schemas.Claim])
def list_claims(
    investigation_id: str,
    session: SessionDep,
    ctx: ContextDep,
    limit: LimitDep = DEFAULT_PAGE_LIMIT,
    offset: OffsetDep = 0,
) -> schemas.Page[schemas.Claim]:
    return claim_service.list_claims(session, ctx, investigation_id, limit=limit, offset=offset)


@router.get("/{investigation_id}/findings", response_model=schemas.Page[schemas.Finding])
def list_findings(
    investigation_id: str,
    session: SessionDep,
    ctx: ContextDep,
    finding_type: schemas.Classification | None = None,
    limit: LimitDep = DEFAULT_PAGE_LIMIT,
    offset: OffsetDep = 0,
) -> schemas.Page[schemas.Finding]:
    return finding_service.list_findings(
        session, ctx, investigation_id, finding_type=finding_type, limit=limit, offset=offset
    )


@router.get("/{investigation_id}/report", response_model=schemas.Report)
def get_report(
    investigation_id: str,
    session: SessionDep,
    ctx: ContextDep,
    download: bool = Query(default=False, description="1/true: send as a JSON file attachment"),
) -> Response:
    report = report_service.build_report(session, ctx, investigation_id)
    headers: dict[str, str] = {}
    if download:
        filename = f"realitygap-report-{report.investigation.id}.json"
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return JSONResponse(content=report.model_dump(mode="json"), headers=headers)
