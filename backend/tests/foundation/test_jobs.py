from datetime import timedelta

from app.core.time import utcnow
from app.repositories import investigations, jobs


def make_job(session, org_id, **kw):
    inv = investigations.create_investigation(session, org_id, title="t", topic="x")
    job, created = jobs.enqueue(session, org_id, investigation_id=inv.id, **kw)
    session.commit()
    return job, created


def test_enqueue_defaults(session, org_a):
    job, created = make_job(session, org_a[0].id)
    assert created
    assert (job.status, job.stage, job.progress, job.attempts) == ("queued", "queued", 0, 0)
    assert job.job_type == "run_investigation" and job.max_attempts == 3


def test_enqueue_idempotency_key(session, org_a, org_b):
    inv = investigations.create_investigation(session, org_a[0].id, title="t", topic="x")
    j1, c1 = jobs.enqueue(session, org_a[0].id, investigation_id=inv.id, idempotency_key="run-1")
    j2, c2 = jobs.enqueue(session, org_a[0].id, investigation_id=inv.id, idempotency_key="run-1")
    session.commit()
    assert c1 and not c2 and j1.id == j2.id
    # keys are per organization
    inv_b = investigations.create_investigation(session, org_b[0].id, title="t", topic="x")
    j3, c3 = jobs.enqueue(session, org_b[0].id, investigation_id=inv_b.id, idempotency_key="run-1")
    assert c3 and j3.id != j1.id


def test_claim_next_marks_running_and_is_exclusive(session, session_factory, org_a):
    job, _ = make_job(session, org_a[0].id)
    now = utcnow()
    claimed = jobs.claim_next(session, now)
    assert claimed.id == job.id
    assert (claimed.status, claimed.attempts) == ("running", 1)
    assert claimed.locked_at is not None and claimed.started_at is not None
    # a second worker (own session) gets nothing
    with session_factory() as other:
        assert jobs.claim_next(other, now) is None
    assert jobs.claim_next(session, now) is None


def test_claim_order_and_available_at(session, org_a):
    org = org_a[0].id
    now = utcnow()
    inv = investigations.create_investigation(session, org, title="t", topic="x")
    later, _ = jobs.enqueue(session, org, investigation_id=inv.id, now=now + timedelta(hours=1))
    first, _ = jobs.enqueue(session, org, investigation_id=inv.id, now=now - timedelta(minutes=2))
    second, _ = jobs.enqueue(session, org, investigation_id=inv.id, now=now - timedelta(minutes=1))
    session.commit()
    assert jobs.claim_next(session, now).id == first.id
    assert jobs.claim_next(session, now).id == second.id
    assert jobs.claim_next(session, now) is None  # `later` not yet available
    assert jobs.claim_next(session, now + timedelta(hours=2)).id == later.id


def test_progress_and_success(session, org_a):
    org = org_a[0].id
    job, _ = make_job(session, org)
    jobs.claim_next(session, utcnow())
    jobs.update_progress(session, org, job.id, stage="extracting", progress=40)
    assert (job.stage, job.progress) == ("extracting", 40)
    jobs.mark_succeeded(session, org, job.id)
    session.commit()
    assert (job.status, job.stage, job.progress) == ("succeeded", "done", 100)
    assert job.finished_at is not None and job.locked_at is None


def test_partial(session, org_a):
    org = org_a[0].id
    job, _ = make_job(session, org)
    jobs.claim_next(session, utcnow())
    jobs.mark_partial(session, org, job.id, error_code="source_failed", error_message="1 failed")
    assert job.status == "partial" and job.error_code == "source_failed"


def test_retry_until_max_attempts_then_fail(session, org_a):
    org = org_a[0].id
    job, _ = make_job(session, org, max_attempts=2)
    now = utcnow()

    jobs.claim_next(session, now)
    jobs.mark_failed(
        session, org, job.id, error_code="fetch_timeout", error_message="t", retryable=True,
        backoff_seconds=30, now=now,
    )
    session.commit()
    assert job.status == "queued" and job.attempts == 1 and job.error_code == "fetch_timeout"
    assert jobs.claim_next(session, now) is None  # still backing off
    assert jobs.claim_next(session, now + timedelta(seconds=31)).id == job.id
    assert job.attempts == 2

    jobs.mark_failed(session, org, job.id, error_code="fetch_timeout", retryable=True)
    session.commit()
    assert job.status == "failed" and job.finished_at is not None  # attempts exhausted
    assert jobs.claim_next(session, now + timedelta(hours=1)) is None


def test_non_retryable_failure_is_terminal(session, org_a):
    org = org_a[0].id
    job, _ = make_job(session, org)
    jobs.claim_next(session, utcnow())
    jobs.mark_failed(session, org, job.id, error_code="bad_pdf", error_message="x" * 5000)
    assert job.status == "failed" and len(job.error_message) == 2000


def test_requeue_stale(session, org_a):
    org = org_a[0].id
    stale, _ = make_job(session, org, max_attempts=3)
    fresh, _ = make_job(session, org)
    exhausted, _ = make_job(session, org, max_attempts=1)
    now = utcnow()

    for _ in range(3):
        assert jobs.claim_next(session, now) is not None
    for j in (stale, exhausted):  # simulate workers that died an hour ago
        j.locked_at = now - timedelta(hours=1)
    fresh.locked_at = now
    session.commit()

    count = jobs.requeue_stale(session, now - timedelta(minutes=10), now=now)
    session.commit()
    assert count == 2
    assert stale.status == "queued" and stale.error_code == "worker_lost" and stale.locked_at is None
    assert fresh.status == "running"
    assert exhausted.status == "failed" and exhausted.error_code == "worker_lost"
    # the re-queued job can be claimed again
    assert jobs.claim_next(session, now).id == stale.id
    assert stale.attempts == 2


def test_active_job_lookup(session, org_a):
    org = org_a[0].id
    job, _ = make_job(session, org)
    assert jobs.active_job_for_investigation(session, org, job.investigation_id).id == job.id
    jobs.claim_next(session, utcnow())
    jobs.mark_succeeded(session, org, job.id)
    assert jobs.active_job_for_investigation(session, org, job.investigation_id) is None
    assert jobs.latest_job_for_investigation(session, org, job.investigation_id).id == job.id
