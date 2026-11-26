"""Run queueing, idempotency, partial success, retries / max attempts, stale recovery."""

from datetime import timedelta

import httpx
from sqlalchemy import select

from app.core.time import utcnow
from app.models import AuditEvent, Job
from app.workers import runner

from .conftest import (
    MANUFACTURER_HTML,
    REVIEW_HTML,
    add_urls,
    create_investigation,
    run,
)


def _two_sources(client, web, *, fail_second: Exception | None = None, second_status: int = 200):
    inv = create_investigation(client)
    a = web.add("https://acme.example/x", MANUFACTURER_HTML)
    b = web.add("https://reviews.example/x", REVIEW_HTML, status=second_status)
    if fail_second is not None:
        web.errors[b] = fail_second
    add_urls(client, inv["id"], [a, b])
    return inv, a, b


def test_run_is_idempotent(client, web, work):
    inv, _, _ = _two_sources(client, web)
    r1 = run(client, inv["id"])
    r2 = run(client, inv["id"])  # no key: the active job is returned
    assert r1.status_code == r2.status_code == 202
    assert r1.json()["job_id"] == r2.json()["job_id"]
    assert work() == "succeeded"
    assert work() is None

    # With a key: the first request queues a job, replays (even after it finished) return it.
    k1 = run(client, inv["id"], headers={"Idempotency-Key": "run-1"})
    new_job = k1.json()["job_id"]
    assert new_job != r1.json()["job_id"]
    assert work() == "succeeded"
    again = run(client, inv["id"], headers={"Idempotency-Key": "run-1"})
    assert again.status_code == 202
    assert again.json() == {"job_id": new_job, "status": "succeeded"}
    assert work() is None  # no duplicate job was queued

    # Same key for another investigation -> conflict
    inv2 = create_investigation(client)
    add_urls(client, inv2["id"], ["https://one.example/a", "https://two.example/b"])
    other = run(client, inv2["id"], headers={"Idempotency-Key": "run-1"})
    assert other.status_code == 409 and other.json()["error"]["code"] == "idempotency_conflict"


def test_run_audit_event(client, web, session_factory):
    inv, _, _ = _two_sources(client, web)
    run(client, inv["id"])
    run(client, inv["id"])
    with session_factory() as s:
        types = [e.event_type for e in s.execute(select(AuditEvent)).scalars()]
    assert types.count("investigation.created") == 1
    assert types.count("investigation.run_requested") == 1
    assert types.count("sources.added") == 1


def test_partial_when_one_source_fails_permanently(client, web, work):
    inv, a, b = _two_sources(client, web, second_status=404)
    r = run(client, inv["id"])
    assert work() == "partial"
    job = client.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "partial" and job["stage"] == "done" and job["attempts"] == 1
    assert job["error_code"] == "some_sources_failed"
    detail = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert detail["status"] == "partial"
    by_url = {s["submitted_url"]: s for s in detail["sources"]}
    assert by_url[b]["status"] == "failed" and by_url[b]["error_code"] == "http_error"
    assert "404" in by_url[b]["error_message"]
    assert by_url[a]["status"] == "extracted"
    # only one source had claims -> insufficient_evidence, never a conflict
    assert detail["finding_counts"]["conflict"] == 0
    assert detail["finding_counts"]["insufficient_evidence"] >= 1
    report = client.get(f"/api/v1/investigations/{inv['id']}/report").json()
    assert any("could not be processed (http_error)" in lim for lim in report["limitations"])


def test_all_sources_failing_permanently_fails_job(client, web, work):
    inv = create_investigation(client)
    add_urls(client, inv["id"], ["https://gone.example/1", "https://gone.example/2"])  # 404s
    r = run(client, inv["id"])
    assert work() == "failed"
    job = client.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "failed" and job["error_code"] == "all_sources_failed"
    assert job["attempts"] == 1 and job["finished_at"]
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "failed"


def test_transient_error_retries_with_backoff_then_partial(client, web, work):
    inv, a, b = _two_sources(client, web, fail_second=httpx.ConnectError("refused"))
    r = run(client, inv["id"])
    job_id = r.json()["job_id"]

    assert work() == "queued"  # attempt 1: network error -> re-queued
    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "queued" and job["attempts"] == 1
    assert job["error_code"] == "network_error"
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "queued"
    assert work() is None  # backoff: not runnable yet

    later = utcnow() + timedelta(hours=1)
    assert work(now=later) == "queued"  # attempt 2
    assert client.get(f"/api/v1/jobs/{job_id}").json()["attempts"] == 2
    # attempt 3 == max_attempts: no more retries, continue with what succeeded
    assert work(now=later + timedelta(hours=1)) == "partial"
    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "partial" and job["attempts"] == job["max_attempts"] == 3
    srcs = {s["submitted_url"]: s for s in client.get(f"/api/v1/investigations/{inv['id']}").json()["sources"]}
    assert srcs[b]["error_code"] == "network_error"
    assert srcs[a]["status"] == "extracted"


def test_transient_error_on_all_sources_exhausts_attempts_and_fails(client, web, work):
    inv = create_investigation(client)
    urls = ["https://slow.example/1", "https://slow.example/2"]
    for u in urls:
        web.errors[u] = httpx.ConnectError("down")
    add_urls(client, inv["id"], urls)
    job_id = run(client, inv["id"]).json()["job_id"]
    t = utcnow()
    statuses = [work(now=t + timedelta(hours=i)) for i in range(4)]
    assert statuses == ["queued", "queued", "failed", None]
    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "failed" and job["attempts"] == 3
    assert job["error_code"] == "all_sources_failed"
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "failed"


def test_transient_recovers_on_retry(client, web, work):
    inv, a, b = _two_sources(client, web, fail_second=httpx.ReadTimeout("slow"))
    job_id = run(client, inv["id"]).json()["job_id"]
    assert work() == "queued"
    del web.errors[b]
    assert work(now=utcnow() + timedelta(hours=1)) == "succeeded"
    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "succeeded" and job["attempts"] == 2 and job["error_code"] is None
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["finding_counts"]["conflict"] == 1


def test_runner_main_once_recovers_stale_job(client, web, session_factory, deps):
    inv, _, _ = _two_sources(client, web)
    job_id = run(client, inv["id"]).json()["job_id"]
    with session_factory() as s:  # simulate a worker that crashed mid-run long ago
        job = s.get(Job, job_id)
        job.status, job.attempts = "running", 1
        job.locked_at = utcnow() - timedelta(hours=2)
        s.commit()
    code = runner.main(["--once"], session_factory=session_factory, deps=deps,
                       install_signal_handler=False)
    assert code == 0
    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "succeeded" and job["attempts"] == 2


def test_runner_main_once_with_empty_queue(session_factory, deps):
    assert runner.main(["--once"], session_factory=session_factory, deps=deps,
                       install_signal_handler=False) == 0
    assert runner.main(["--interval", "0"], session_factory=session_factory, deps=deps,
                       install_signal_handler=False) == 2


def test_unexpected_engine_error_marks_job_failed(client, web, work, monkeypatch):
    from app.workers import job_handlers

    def boom(*_a, **_k):
        raise RuntimeError("engine bug")

    monkeypatch.setattr(job_handlers, "analyze", boom)
    inv, _, _ = _two_sources(client, web)
    job_id = run(client, inv["id"]).json()["job_id"]
    assert work() == "failed"
    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "failed" and job["error_code"] == "internal_error"
    assert "engine bug" not in (job["error_message"] or "")
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "failed"


def test_unknown_job_404(client):
    r = client.get("/api/v1/jobs/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
