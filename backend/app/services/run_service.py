"""Queueing investigation runs and reading jobs."""

from sqlalchemy.orm import Session

from app import schemas
from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.security import RequestContext
from app.models import InvestigationStatus, JobType
from app.repositories import audit as audit_repo
from app.repositories import investigations as inv_repo
from app.repositories import jobs as jobs_repo
from app.repositories import sources as sources_repo
from app.services import presenters
from app.services.investigation_service import require_investigation
from app.services.source_service import check_idempotency_key

MIN_SOURCES_TO_RUN = 2


def request_run(
    session: Session,
    ctx: RequestContext,
    investigation_id: str,
    *,
    idempotency_key: str | None = None,
) -> schemas.RunJobResponse:
    """Queue a ``run_investigation`` job (HTTP 202).

    Idempotent: the same ``Idempotency-Key`` returns the job it created; without a key, an
    already queued/running job for the investigation is returned instead of a duplicate.
    """
    require_investigation(session, ctx.org_id, investigation_id)
    key = check_idempotency_key(idempotency_key)
    job_key = f"run:{key}" if key is not None else None

    if job_key is not None:
        existing = jobs_repo.get_job_by_idempotency_key(session, ctx.org_id, job_key)
        if existing is not None:
            if existing.investigation_id != investigation_id:
                raise ConflictError(
                    "Idempotency-Key was already used for another investigation",
                    code="idempotency_conflict",
                )
            return schemas.RunJobResponse(job_id=existing.id, status=existing.status)

    active = jobs_repo.active_job_for_investigation(session, ctx.org_id, investigation_id)
    if active is not None:
        return schemas.RunJobResponse(job_id=active.id, status=active.status)

    n_sources = sources_repo.count_sources(session, ctx.org_id, investigation_id)
    if n_sources < MIN_SOURCES_TO_RUN:
        raise ValidationError(
            f"At least {MIN_SOURCES_TO_RUN} sources are required to run an investigation "
            f"({n_sources} present)",
            code="not_enough_sources",
        )

    job, created = jobs_repo.enqueue(
        session,
        ctx.org_id,
        investigation_id=investigation_id,
        job_type=JobType.RUN_INVESTIGATION,
        idempotency_key=job_key,
        max_attempts=settings.job_max_attempts,
        payload={"requested_by_user_id": ctx.user.id},
    )
    if created:
        inv_repo.update_investigation_status(
            session, ctx.org_id, investigation_id, InvestigationStatus.QUEUED
        )
        audit_repo.record_event(
            session,
            ctx.org_id,
            event_type="investigation.run_requested",
            actor_user_id=ctx.user.id,
            entity_type="investigation",
            entity_id=investigation_id,
            details={"job_id": job.id},
        )
    session.commit()
    return schemas.RunJobResponse(job_id=job.id, status=job.status)


def get_job(session: Session, ctx: RequestContext, job_id: str) -> schemas.Job:
    job = jobs_repo.get_job(session, ctx.org_id, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    return presenters.job(job)
