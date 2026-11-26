"""Org A must never see or modify org B's data through the repositories."""

import pytest

from app.core.errors import NotFoundError
from app.core.time import utcnow
from app.repositories import audit, claims, findings, investigations, jobs, sources


class Chunk:
    def __init__(self, i, text):
        self.chunk_index, self.text, self.page_number, self.section_title = i, text, None, None


def seed(session, org_id):
    inv = investigations.create_investigation(session, org_id, title="T", topic="topic")
    src = sources.create_source(
        session, org_id, inv.id, source_type="url", submitted_url="https://example.test/a"
    )
    snap, _ = sources.get_or_create_snapshot(
        session, org_id, src.id, content_hash="h" * 64, retrieved_at=utcnow()
    )
    chunk = sources.add_chunks(session, org_id, snap.id, [Chunk(0, "price is 10")])[0]
    claim = claims.create_claim(
        session, org_id, investigation_id=inv.id, source_id=src.id, snapshot_id=snap.id,
        chunk_id=chunk.id, subject="widget", attribute="price", value_original="$10",
        value_normalized=10.0, unit="USD", value_type="number", valid_from=None, valid_to=None,
        published_at=None, context={"geography": None}, claim_text="price is 10",
        extraction_method="regex", extraction_confidence=0.9, extraction_status="extracted",
        normalization_status="normalized",
    )
    claims.add_evidence(
        session, org_id, claim_id=claim.id, source_id=src.id, snapshot_id=snap.id,
        chunk_id=chunk.id, excerpt="price is 10", page_number=None, locator={"chunk_index": 0},
    )
    finding = findings.create_finding(
        session, org_id, investigation_id=inv.id, finding_type="unverified", severity="info",
        summary="s", reason="r", claim_ids=[claim.id],
    )
    job, _ = jobs.enqueue(session, org_id, investigation_id=inv.id)
    session.commit()
    return inv, src, snap, chunk, claim, finding, job


@pytest.fixture
def seeded(session, org_a, org_b):
    return seed(session, org_a[0].id), seed(session, org_b[0].id), org_a[0].id, org_b[0].id


def test_own_org_can_read(session, seeded):
    (inv, src, snap, chunk, claim, finding, job), _, a, _ = seeded
    assert investigations.get_investigation(session, a, inv.id) is not None
    assert sources.get_source(session, a, src.id) is not None
    assert sources.get_snapshot(session, a, snap.id) is not None
    assert sources.get_chunk(session, a, chunk.id) is not None
    assert claims.get_claim(session, a, claim.id) is not None
    assert findings.get_finding(session, a, finding.id) is not None
    assert jobs.get_job(session, a, job.id) is not None


def test_get_by_id_of_other_org_is_none(session, seeded):
    (inv, src, snap, chunk, claim, finding, job), _, _, b = seeded
    assert investigations.get_investigation(session, b, inv.id) is None
    assert sources.get_source(session, b, src.id) is None
    assert sources.get_snapshot(session, b, snap.id) is None
    assert sources.get_chunk(session, b, chunk.id) is None
    assert claims.get_claim(session, b, claim.id) is None
    assert findings.get_finding(session, b, finding.id) is None
    assert jobs.get_job(session, b, job.id) is None


def test_lists_are_scoped(session, seeded):
    (inv_a, *_), (inv_b, *_), a, b = seeded
    items, total = investigations.list_investigations(session, a)
    assert [i.id for i in items] == [inv_a.id] and total == 1
    assert sources.list_sources(session, b, inv_a.id) == []
    assert claims.list_claims(session, b, inv_a.id) == ([], 0)
    assert claims.list_all_claims(session, b, inv_a.id) == []
    assert findings.list_findings(session, b, inv_a.id) == ([], 0)
    assert sources.list_chunks(session, b, seeded[0][2].id) == []
    assert jobs.latest_job_for_investigation(session, b, inv_a.id) is None
    assert sources.count_sources(session, b, inv_a.id) == 0
    assert sources.source_counts(session, b, [inv_a.id]) == {inv_a.id: 0}
    assert findings.count_findings_by_type(session, b, [inv_a.id]) == {inv_a.id: {}}
    assert claims.get_claims(session, b, [seeded[0][4].id]) == []
    assert claims.evidence_for_claims(session, b, [seeded[0][4].id]) == {seeded[0][4].id: []}
    assert findings.claim_ids_for_findings(session, b, [seeded[0][5].id]) == {seeded[0][5].id: []}
    assert sources.latest_snapshots(session, b, [seeded[0][1].id]) == {}


def test_updates_of_other_org_are_noops(session, seeded):
    (inv, src, _snap, _chunk, _claim, finding, job), _, _, b = seeded
    assert investigations.update_investigation_status(session, b, inv.id, "failed") is None
    assert sources.update_source(session, b, src.id, status="failed") is None
    assert findings.update_finding_status(session, b, finding.id, "dismissed") is None
    assert findings.add_review(
        session, b, finding.id, actor_user_id=None, action="note", note="x"
    ) is None
    assert jobs.mark_succeeded(session, b, job.id) is None
    assert jobs.mark_failed(session, b, job.id, error_code="x") is None
    assert jobs.update_progress(session, b, job.id, stage="fetching", progress=10) is None
    session.commit()
    session.expire_all()
    assert investigations.get_investigation(session, seeded[2], inv.id).status == "draft"
    assert sources.get_source(session, seeded[2], src.id).status == "pending"
    assert findings.get_finding(session, seeded[2], finding.id).status == "open"
    assert jobs.get_job(session, seeded[2], job.id).status == "queued"


def test_cannot_attach_children_across_orgs(session, seeded):
    (inv, src, snap, chunk, claim, *_), _, _, b = seeded
    with pytest.raises(NotFoundError):
        sources.create_source(session, b, inv.id, source_type="url", submitted_url="https://x.test")
    with pytest.raises(NotFoundError):
        sources.get_or_create_snapshot(
            session, b, src.id, content_hash="z" * 64, retrieved_at=utcnow()
        )
    with pytest.raises(NotFoundError):
        sources.add_chunks(session, b, snap.id, [Chunk(0, "x")])
    with pytest.raises(NotFoundError):
        findings.create_finding(
            session, b, investigation_id=inv.id, finding_type="unverified", severity="info",
            summary="s", reason="r", claim_ids=[claim.id],
        )
    with pytest.raises(NotFoundError):
        jobs.enqueue(session, b, investigation_id=inv.id)


def test_clear_analysis_only_affects_own_org(session, seeded):
    (inv_a, _s, _sn, _c, claim_a, finding_a, _j), (inv_b, _, _, _, claim_b, finding_b, _), a, b = (
        seeded
    )
    claim_a_id, finding_a_id = claim_a.id, finding_a.id
    claim_b_id, finding_b_id = claim_b.id, finding_b.id
    findings.clear_analysis(session, b, inv_a.id)  # wrong org: nothing happens
    session.commit()
    assert claims.get_claim(session, a, claim_a_id) is not None
    findings.clear_analysis(session, a, inv_a.id)
    session.commit()
    assert claims.get_claim(session, a, claim_a_id) is None
    assert findings.get_finding(session, a, finding_a_id) is None
    assert claims.get_claim(session, b, claim_b_id) is not None
    assert findings.get_finding(session, b, finding_b_id) is not None


def test_audit_events_scoped(session, seeded):
    _, _, a, b = seeded
    audit.record_event(session, a, event_type="investigation.created", details={"content": "secret doc"})
    session.commit()
    events, total = audit.list_events(session, a)
    assert total == 1 and events[0].details == {"content": "[redacted]"}
    assert audit.list_events(session, b) == ([], 0)


def _claim_kwargs(inv_id, src_id, snap_id, chunk_id):
    return dict(
        investigation_id=inv_id, source_id=src_id, snapshot_id=snap_id, chunk_id=chunk_id,
        subject="widget", attribute="price", value_original="$10", value_normalized=10.0,
        unit="USD", value_type="number", valid_from=None, valid_to=None, published_at=None,
        context={}, claim_text="price is 10", extraction_method="regex",
        extraction_confidence=0.9, extraction_status="extracted", normalization_status="normalized",
    )


def test_qa_claim_cannot_link_other_orgs_snapshot_or_chunk(session, seeded):
    (inv_a, src_a, snap_a, chunk_a, *_), (inv_b, src_b, snap_b, chunk_b, *_), a, b = seeded
    # B's own investigation/source, but A's snapshot / chunk.
    with pytest.raises(NotFoundError):
        claims.create_claim(session, b, **_claim_kwargs(inv_b.id, src_b.id, snap_a.id, chunk_b.id))
    session.rollback()
    with pytest.raises(NotFoundError):
        claims.create_claim(session, b, **_claim_kwargs(inv_b.id, src_b.id, snap_b.id, chunk_a.id))
    session.rollback()


def test_qa_evidence_cannot_link_other_orgs_snapshot_or_chunk(session, seeded):
    (_inv_a, _src_a, snap_a, chunk_a, *_), (_inv_b, src_b, snap_b, chunk_b, claim_b, *_), a, b = seeded
    with pytest.raises(NotFoundError):
        claims.add_evidence(session, b, claim_id=claim_b.id, source_id=src_b.id,
                            snapshot_id=snap_a.id, chunk_id=chunk_b.id, excerpt="price is 10")
    session.rollback()
    with pytest.raises(NotFoundError):
        claims.add_evidence(session, b, claim_id=claim_b.id, source_id=src_b.id,
                            snapshot_id=snap_b.id, chunk_id=chunk_a.id, excerpt="price is 10")
    session.rollback()
