"""Job status endpoint."""

from fastapi import APIRouter

from app import schemas
from app.api.v1.deps import ContextDep, SessionDep
from app.services import run_service

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=schemas.Job)
def get_job(job_id: str, session: SessionDep, ctx: ContextDep) -> schemas.Job:
    return run_service.get_job(session, ctx, job_id)
