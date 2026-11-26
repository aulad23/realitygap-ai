"""Job queue repository (DB-backed, portable SQL, safe for multiple workers).

Transaction note: all helpers ``flush`` only, except :func:`claim_next` which ``commit``s so a
claim is immediately visible to other workers. Workers should ``commit`` after ``mark_*``.
"""

from collections.abc import Collection
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.models import Investigation, Job, JobStage, JobStatus, JobType
from app.repositories._common import get_in_org, require_in_org

_MAX_ERROR_MESSAGE = 2000


def _clip(message: str | None) -> str | None:
    return None if message is None else message[:_MAX_ERROR_MESSAGE]


def get_job(session: Session, org_id: str, job_id: str) -> Job | None:
    return get_in_org(session, Job, org_id, job_id)


def get_job_by_idempotency_key(session: Session, org_id: str, key: str) -> Job | None:
    return session.execute(
        select(Job).where(Job.organization_id == org_id, Job.idempotency_key == key)
    ).scalar_one_or_none()


def latest_job_for_investigation(
    session: Session, org_id: str, investigation_id: str
) -> Job | None:
    return (
        session.execute(
            select(Job)
            .where(Job.organization_id == org_id, Job.investigation_id == investigation_id)
            .order_by(Job.created_at.desc(), Job.id)
            .limit(1)
        )
        .scalars()
        .first()
    )


def active_job_for_investigation(
    session: Session, org_id: str, investigation_id: str
) -> Job | None:
    """A queued or running job for the investigation, if any."""
    return (
        session.execute(
            select(Job)
            .where(
                Job.organization_id == org_id,
                Job.investigation_id == investigation_id,
                Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )


def enqueue(
    session: Session,
    org_id: str,
    *,
    investigation_id: str | None = None,
    job_type: str | JobType = JobType.RUN_INVESTIGATION,
    idempotency_key: str | None = None,
    max_attempts: int = 3,
    payload: dict | None = None,
    now: datetime | None = None,
) -> tuple[Job, bool]:
    """Queue a job. With an ``idempotency_key`` already used in ``org_id`` the existing job is
    returned instead. Returns ``(job, created)``."""
    if investigation_id is not None:
        require_in_org(session, Investigation, org_id, investigation_id)
    if idempotency_key is not None:
        existing = get_job_by_idempotency_key(session, org_id, idempotency_key)
        if existing is not None:
            return existing, False
    now = now or utcnow()
    job = Job(
        organization_id=org_id,
        investigation_id=investigation_id,
        job_type=JobType(job_type).value,
        status=JobStatus.QUEUED.value,
        stage=JobStage.QUEUED.value,
        progress=0,
        attempts=0,
        max_attempts=max_attempts,
        idempotency_key=idempotency_key,
        payload=dict(payload or {}),
        available_at=now,
    )
    try:
        with session.begin_nested():
            session.add(job)
            session.flush()
    except IntegrityError:
        # Lost a race on the idempotency key: return the winner.
        if idempotency_key is None:
            raise
        existing = get_job_by_idempotency_key(session, org_id, idempotency_key)
        if existing is None:
            raise
        return existing, False
    return job, True


def claim_next(
    session: Session,
    now: datetime | None = None,
    *,
    job_types: Collection[str] | None = None,
    max_candidates: int = 5,
) -> Job | None:
    """Atomically claim the oldest runnable queued job (cross-tenant; for workers).

    Selects a candidate then ``UPDATE ... WHERE id=:id AND status='queued'`` and checks the
    rowcount, so two workers can never claim the same job. Increments ``attempts``, sets
    ``status='running'``, ``locked_at`` and ``started_at``, and commits.
    """
    now = now or utcnow()
    for _ in range(max_candidates):
        candidate = select(Job.id).where(
            Job.status == JobStatus.QUEUED.value, Job.available_at <= now
        )
        if job_types:
            candidate = candidate.where(Job.job_type.in_(list(job_types)))
        job_id = session.execute(
            candidate.order_by(Job.available_at, Job.created_at, Job.id).limit(1)
        ).scalar_one_or_none()
        if job_id is None:
            session.rollback()
            return None
        result = session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == JobStatus.QUEUED.value)
            .values(
                status=JobStatus.RUNNING.value,
                attempts=Job.attempts + 1,
                locked_at=now,
                started_at=func.coalesce(Job.started_at, now),
                finished_at=None,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            session.commit()
            return session.execute(
                select(Job).where(Job.id == job_id).execution_options(populate_existing=True)
            ).scalar_one()
        session.rollback()  # someone else won the race; try the next candidate
    return None


def update_progress(
    session: Session,
    org_id: str,
    job_id: str,
    *,
    stage: str | JobStage,
    progress: int,
    now: datetime | None = None,
) -> Job | None:
    """Record stage/progress for a running job; also refreshes ``locked_at`` as a heartbeat."""
    job = get_job(session, org_id, job_id)
    if job is None:
        return None
    job.stage = JobStage(stage).value
    job.progress = max(0, min(100, int(progress)))
    job.locked_at = now or utcnow()
    session.flush()
    return job


def _finish(
    session: Session,
    org_id: str,
    job_id: str,
    *,
    status: JobStatus,
    error_code: str | None,
    error_message: str | None,
    now: datetime | None,
) -> Job | None:
    job = get_job(session, org_id, job_id)
    if job is None:
        return None
    job.status = status.value
    job.error_code = error_code
    job.error_message = _clip(error_message)
    job.finished_at = now or utcnow()
    job.locked_at = None
    if status in (JobStatus.SUCCEEDED, JobStatus.PARTIAL):
        job.stage = JobStage.DONE.value
        job.progress = 100
    session.flush()
    return job


def mark_succeeded(
    session: Session, org_id: str, job_id: str, *, now: datetime | None = None
) -> Job | None:
    return _finish(
        session, org_id, job_id, status=JobStatus.SUCCEEDED, error_code=None,
        error_message=None, now=now,
    )


def mark_partial(
    session: Session,
    org_id: str,
    job_id: str,
    *,
    error_code: str | None = None,
    error_message: str | None = None,
    now: datetime | None = None,
) -> Job | None:
    """Finished, but some sources failed (results are usable)."""
    return _finish(
        session, org_id, job_id, status=JobStatus.PARTIAL, error_code=error_code,
        error_message=error_message, now=now,
    )


def mark_failed(
    session: Session,
    org_id: str,
    job_id: str,
    *,
    error_code: str,
    error_message: str | None = None,
    retryable: bool = False,
    backoff_seconds: float = 0,
    now: datetime | None = None,
) -> Job | None:
    """Record a failure. If ``retryable`` and ``attempts < max_attempts`` the job is re-queued
    (available after ``backoff_seconds``); otherwise it becomes terminally ``failed``."""
    job = get_job(session, org_id, job_id)
    if job is None:
        return None
    now = now or utcnow()
    if retryable and job.attempts < job.max_attempts:
        job.status = JobStatus.QUEUED.value
        job.stage = JobStage.QUEUED.value
        job.progress = 0
        job.error_code = error_code
        job.error_message = _clip(error_message)
        job.available_at = now + timedelta(seconds=backoff_seconds)
        job.locked_at = None
        session.flush()
        return job
    return _finish(
        session, org_id, job_id, status=JobStatus.FAILED, error_code=error_code,
        error_message=error_message, now=now,
    )


def requeue_stale(
    session: Session, older_than: datetime, *, now: datetime | None = None
) -> int:
    """Recover jobs left ``running`` by a crashed worker (``locked_at < older_than``).

    Jobs with attempts left go back to ``queued``; exhausted ones become ``failed`` with
    ``error_code='worker_lost'``. Returns the number of jobs touched (cross-tenant; for workers).
    """
    now = now or utcnow()
    stale = (
        session.execute(
            select(Job).where(
                Job.status == JobStatus.RUNNING.value,
                (Job.locked_at.is_(None)) | (Job.locked_at < older_than),
            )
        )
        .scalars()
        .all()
    )
    for job in stale:
        if job.attempts < job.max_attempts:
            job.status = JobStatus.QUEUED.value
            job.stage = JobStage.QUEUED.value
            job.progress = 0
            job.available_at = now
            job.locked_at = None
            job.error_code = "worker_lost"
            job.error_message = "Worker stopped before finishing; job re-queued."
        else:
            job.status = JobStatus.FAILED.value
            job.error_code = "worker_lost"
            job.error_message = "Worker stopped before finishing and no attempts remain."
            job.finished_at = now
            job.locked_at = None
    session.flush()
    return len(stale)
