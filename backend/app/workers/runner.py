"""DB-polling worker: ``py -m app.workers.runner [--once] [--interval SECONDS]``.

* On start, jobs left ``running`` by a crashed worker (heartbeat older than
  ``RG_JOB_STALE_AFTER_SECONDS``) are re-queued (or failed when out of attempts).
* Each iteration atomically claims the oldest runnable job (``jobs.claim_next``) and executes it.
* ``--once`` claims and processes at most one job, then exits (exit code 0 either way).
* Ctrl+C: the first press finishes the current job and exits; a second press aborts immediately
  (the interrupted job is re-queued so it is not stuck in ``running``).
* Logs are structured JSON (ids, statuses and error codes - never document contents).
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.time import utcnow
from app.models import InvestigationStatus, JobStatus, JobType
from app.repositories import investigations as inv_repo
from app.repositories import jobs as jobs_repo
from app.workers.job_handlers import HandlerDeps, execute_job

logger = get_logger("app.worker")

JOB_TYPES = (JobType.RUN_INVESTIGATION.value,)


class StopFlag:
    """Set by the first Ctrl+C; a second Ctrl+C raises ``KeyboardInterrupt``."""

    def __init__(self) -> None:
        self.stopping = False

    def request(self, *_args: object) -> None:
        if self.stopping:
            raise KeyboardInterrupt
        self.stopping = True
        logger.info("worker_stop_requested")


def recover_stale_jobs(session_factory: sessionmaker[Session], *, now: datetime | None = None) -> int:
    now = now or utcnow()
    with session_factory() as session:
        count = jobs_repo.requeue_stale(
            session, now - timedelta(seconds=settings.job_stale_after_seconds), now=now
        )
        session.commit()
    if count:
        logger.info("stale_jobs_recovered", extra={"count": count})
    return count


def run_once(
    session_factory: sessionmaker[Session],
    *,
    deps: HandlerDeps | None = None,
    now: datetime | None = None,
) -> str | None:
    """Claim and execute one job. Returns its resulting status, or ``None`` if none was runnable."""
    with session_factory() as session:
        job = jobs_repo.claim_next(session, now, job_types=JOB_TYPES)
        if job is None:
            return None
        job_id, org_id = job.id, job.organization_id
        logger.info(
            "job_claimed",
            extra={"job_id": job_id, "job_type": job.job_type, "attempts": job.attempts},
        )
        started = time.monotonic()
        try:
            status = execute_job(session, job, deps)
        except KeyboardInterrupt:
            session.rollback()
            interrupted = jobs_repo.mark_failed(
                session, org_id, job_id, error_code="worker_interrupted",
                error_message="Worker was stopped during the run", retryable=True,
            )
            if interrupted is not None and interrupted.investigation_id:
                requeued = interrupted.status == JobStatus.QUEUED.value
                inv_repo.update_investigation_status(
                    session, org_id, interrupted.investigation_id,
                    InvestigationStatus.QUEUED if requeued else InvestigationStatus.FAILED,
                )
            session.commit()
            logger.warning("job_interrupted", extra={"job_id": job_id})
            raise
        logger.info(
            "job_processed",
            extra={
                "job_id": job_id,
                "status": status,
                "duration_ms": int((time.monotonic() - started) * 1000),
            },
        )
        return status


def _sleep(seconds: float, stop: StopFlag) -> None:
    deadline = time.monotonic() + seconds
    while not stop.stopping:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.25, remaining))


def run_loop(
    session_factory: sessionmaker[Session],
    *,
    interval: float,
    deps: HandlerDeps | None = None,
    stop: StopFlag | None = None,
) -> None:
    stop = stop or StopFlag()
    while not stop.stopping:
        status = run_once(session_factory, deps=deps)
        if status is None:
            _sleep(interval, stop)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.runner", description="RealityGap AI job worker"
    )
    parser.add_argument("--once", action="store_true", help="process at most one job, then exit")
    parser.add_argument(
        "--interval", type=float, default=2.0, help="seconds between polls when idle (default 2)"
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    session_factory: sessionmaker[Session] | None = None,
    deps: HandlerDeps | None = None,
    install_signal_handler: bool = True,
) -> int:
    args = build_parser().parse_args(argv)
    if args.interval <= 0:
        print("--interval must be positive", file=sys.stderr)
        return 2
    configure_logging(settings.log_level)
    if session_factory is None:
        from app.core.database import SessionLocal

        session_factory = SessionLocal
    settings.storage_dir.mkdir(parents=True, exist_ok=True)

    stop = StopFlag()
    previous: Callable | int | None = None
    if install_signal_handler:
        previous = signal.signal(signal.SIGINT, stop.request)
    logger.info("worker_started", extra={"once": args.once, "interval": args.interval})
    try:
        recover_stale_jobs(session_factory)
        if args.once:
            run_once(session_factory, deps=deps)
        else:
            run_loop(session_factory, interval=args.interval, deps=deps, stop=stop)
    except KeyboardInterrupt:
        logger.info("worker_aborted")
        return 130
    finally:
        if install_signal_handler and previous is not None:
            signal.signal(signal.SIGINT, previous)
    logger.info("worker_stopped")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
