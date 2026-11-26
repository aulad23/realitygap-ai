"""Finding detail and human review."""

from fastapi import APIRouter, status

from app import schemas
from app.api.v1.deps import ContextDep, SessionDep, WriterDep
from app.services import finding_service, review_service

router = APIRouter(prefix="/findings", tags=["findings"])


@router.get("/{finding_id}", response_model=schemas.FindingDetail)
def get_finding(finding_id: str, session: SessionDep, ctx: ContextDep) -> schemas.FindingDetail:
    return finding_service.get_finding_detail(session, ctx, finding_id)


@router.post(
    "/{finding_id}/review", status_code=status.HTTP_201_CREATED, response_model=schemas.Review
)
def review_finding(
    finding_id: str, body: schemas.ReviewCreate, session: SessionDep, ctx: WriterDep
) -> schemas.Review:
    return review_service.review_finding(session, ctx, finding_id, body)
