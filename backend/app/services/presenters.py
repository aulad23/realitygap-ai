"""Turn ORM rows into API schema objects. Read-only helpers shared by the services.

All functions take ``org_id`` explicitly and only read tenant-scoped data through repositories.
"""

from collections.abc import Iterable, Sequence

from sqlalchemy.orm import Session

from app import schemas
from app.models import Claim as ClaimRow
from app.models import Finding as FindingRow
from app.models import FindingReview, Investigation, Job, Organization, Source, SourceSnapshot
from app.repositories import claims as claims_repo
from app.repositories import findings as findings_repo
from app.repositories import jobs as jobs_repo
from app.repositories import sources as sources_repo


# ---------------------------------------------------------------- simple rows
def organization(org: Organization) -> schemas.Organization:
    return schemas.Organization(id=org.id, name=org.name, slug=org.slug)


def job(row: Job) -> schemas.Job:
    return schemas.Job(
        id=row.id,
        investigation_id=row.investigation_id,
        job_type=row.job_type,
        status=row.status,
        stage=row.stage,
        progress=row.progress,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        error_code=row.error_code,
        error_message=row.error_message,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


def source(row: Source, snapshot: SourceSnapshot | None) -> schemas.Source:
    return schemas.Source(
        id=row.id,
        source_type=row.source_type,
        submitted_url=row.submitted_url,
        filename=row.filename,
        canonical_url=row.canonical_url,
        title=row.title,
        publisher=row.publisher,
        published_at=row.published_at,
        status=row.status,
        error_code=row.error_code,
        error_message=row.error_message,
        retrieved_at=row.retrieved_at,
        content_hash=snapshot.content_hash if snapshot is not None else None,
    )


def source_label(row: Source) -> str:
    """Human label for a source: extracted title, else filename, else URL."""
    return row.title or row.filename or row.canonical_url or row.submitted_url or row.id


def sources(session: Session, org_id: str, rows: Sequence[Source]) -> list[schemas.Source]:
    snaps = sources_repo.get_snapshots(session, org_id, (r.current_snapshot_id for r in rows))
    return [source(r, snaps.get(r.current_snapshot_id or "")) for r in rows]


# ---------------------------------------------------------------- investigations
def investigations(
    session: Session, org_id: str, rows: Sequence[Investigation]
) -> list[schemas.Investigation]:
    ids = [r.id for r in rows]
    counts = sources_repo.source_counts(session, org_id, ids)
    by_type = findings_repo.count_findings_by_type(session, org_id, ids)
    out = []
    for r in rows:
        finding_counts = schemas.empty_classification_counts()
        for key, n in by_type.get(r.id, {}).items():
            if key in finding_counts:
                finding_counts[key] = n
        out.append(
            schemas.Investigation(
                id=r.id,
                title=r.title,
                topic=r.topic,
                description=r.description,
                status=r.status,
                created_at=r.created_at,
                source_count=counts.get(r.id, 0),
                finding_counts=finding_counts,
            )
        )
    return out


def investigation_detail(
    session: Session, org_id: str, row: Investigation
) -> schemas.InvestigationDetail:
    base = investigations(session, org_id, [row])[0]
    source_rows = sources_repo.list_sources(session, org_id, row.id)
    latest = jobs_repo.latest_job_for_investigation(session, org_id, row.id)
    return schemas.InvestigationDetail(
        **base.model_dump(),
        sources=sources(session, org_id, source_rows),
        latest_job=job(latest) if latest is not None else None,
    )


# ---------------------------------------------------------------- claims
def claims(session: Session, org_id: str, rows: Sequence[ClaimRow]) -> list[schemas.Claim]:
    if not rows:
        return []
    evidence = claims_repo.evidence_for_claims(session, org_id, [r.id for r in rows])
    source_ids = {r.source_id for r in rows} | {
        e.source_id for items in evidence.values() for e in items
    }
    source_rows = {
        s.id: s
        for inv_id in {r.investigation_id for r in rows}
        for s in sources_repo.list_sources(session, org_id, inv_id)
        if s.id in source_ids
    }
    snaps = sources_repo.get_snapshots(
        session, org_id, (e.snapshot_id for items in evidence.values() for e in items)
    )
    out = []
    for r in rows:
        ev_out = []
        for e in evidence.get(r.id, []):
            src = source_rows.get(e.source_id)
            snap = snaps.get(e.snapshot_id or "")
            url = None
            if src is not None and src.source_type == "url":
                url = (snap.final_url if snap is not None else None) or src.canonical_url or src.submitted_url
            ev_out.append(
                schemas.Evidence(
                    id=e.id,
                    source_id=e.source_id,
                    source_label=source_label(src) if src is not None else e.source_id,
                    excerpt=e.excerpt,
                    page_number=e.page_number,
                    section_title=(e.locator or {}).get("section_title"),
                    url=url,
                    retrieved_at=snap.retrieved_at if snap is not None else None,
                )
            )
        out.append(
            schemas.Claim(
                id=r.id,
                source_id=r.source_id,
                subject=r.subject,
                attribute=r.attribute,
                value_original=r.value_original,
                value_normalized=r.value_normalized,
                unit=r.unit,
                value_type=r.value_type,
                context={k: (None if v is None else str(v)) for k, v in (r.context or {}).items()},
                published_at=r.published_at,
                claim_text=r.claim_text,
                extraction_status=r.extraction_status,
                normalization_status=r.normalization_status,
                extraction_confidence=r.extraction_confidence,
                evidence=ev_out,
            )
        )
    return out


# ---------------------------------------------------------------- findings
def _finding_fields(row: FindingRow, claim_ids: list[str]) -> dict:
    return {
        "id": row.id,
        "investigation_id": row.investigation_id,
        "finding_type": row.finding_type,
        "severity": row.severity,
        "summary": row.summary,
        "status": row.status,
        "attribute": row.attribute,
        "subject": row.subject,
        "claim_ids": claim_ids,
        "created_at": row.created_at,
    }


def findings(session: Session, org_id: str, rows: Sequence[FindingRow]) -> list[schemas.Finding]:
    links = findings_repo.claim_ids_for_findings(session, org_id, [r.id for r in rows])
    return [schemas.Finding(**_finding_fields(r, links.get(r.id, []))) for r in rows]


def review(row: FindingReview) -> schemas.Review:
    actor = row.actor.email if row.actor is not None else "unknown"
    return schemas.Review(
        id=row.id,
        finding_id=row.finding_id,
        action=row.action,
        note=row.note,
        created_at=row.created_at,
        actor=actor,
    )


def finding_details(
    session: Session, org_id: str, rows: Iterable[FindingRow]
) -> list[schemas.FindingDetail]:
    rows = list(rows)
    links = findings_repo.claim_ids_for_findings(session, org_id, [r.id for r in rows])
    all_claim_ids = list(dict.fromkeys(cid for ids in links.values() for cid in ids))
    claim_rows = claims_repo.get_claims(session, org_id, all_claim_ids)
    claim_map = {c.id: c for c in claims(session, org_id, claim_rows)}
    out = []
    for r in rows:
        ids = links.get(r.id, [])
        out.append(
            schemas.FindingDetail(
                **_finding_fields(r, ids),
                reason=r.reason,
                comparison_inputs=r.comparison_inputs or {},
                limitations=list(r.limitations or []),
                context_check=r.context_check or {},
                claims=[claim_map[cid] for cid in ids if cid in claim_map],
                reviews=[review(rv) for rv in findings_repo.list_reviews(session, org_id, r.id)],
            )
        )
    return out
