"""Claims and evidence (tenant scoped)."""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models import Claim, Evidence, Investigation, Source, SourceChunk, SourceSnapshot
from app.repositories._common import DEFAULT_LIMIT, get_in_org, paginate, require_in_org


def _require_snapshot_and_chunk(
    session: Session, org_id: str, source_id: str, snapshot_id: str | None, chunk_id: str | None
) -> None:
    """Snapshot / chunk must be in ``org_id`` and belong to ``source_id`` (no cross-tenant links)."""
    if snapshot_id is not None:
        snap = require_in_org(session, SourceSnapshot, org_id, snapshot_id)
        if snap.source_id != source_id:
            raise NotFoundError("SourceSnapshot not found", code="not_found")
    if chunk_id is not None:
        chunk = require_in_org(session, SourceChunk, org_id, chunk_id)
        if chunk.source_id != source_id or (snapshot_id is not None and chunk.snapshot_id != snapshot_id):
            raise NotFoundError("SourceChunk not found", code="not_found")


def create_claim(
    session: Session,
    org_id: str,
    *,
    investigation_id: str,
    source_id: str,
    snapshot_id: str | None,
    chunk_id: str | None,
    subject: str,
    attribute: str,
    value_original: str,
    value_normalized: float | str | bool | None,
    unit: str | None,
    value_type: str,
    valid_from: str | None,
    valid_to: str | None,
    published_at: str | None,
    context: dict[str, Any],
    claim_text: str,
    extraction_method: str,
    extraction_confidence: float,
    extraction_status: str,
    normalization_status: str,
) -> Claim:
    """Create a claim; raises ``NotFoundError`` if the investigation/source are not in ``org_id``."""
    require_in_org(session, Investigation, org_id, investigation_id)
    require_in_org(session, Source, org_id, source_id)
    _require_snapshot_and_chunk(session, org_id, source_id, snapshot_id, chunk_id)
    claim = Claim(
        organization_id=org_id,
        investigation_id=investigation_id,
        source_id=source_id,
        snapshot_id=snapshot_id,
        chunk_id=chunk_id,
        subject=subject,
        attribute=attribute,
        value_original=value_original,
        value_normalized=value_normalized,
        unit=unit,
        value_type=value_type,
        valid_from=valid_from,
        valid_to=valid_to,
        published_at=published_at,
        context=dict(context or {}),
        claim_text=claim_text,
        extraction_method=extraction_method,
        extraction_confidence=extraction_confidence,
        extraction_status=extraction_status,
        normalization_status=normalization_status,
    )
    session.add(claim)
    session.flush()
    return claim


def add_evidence(
    session: Session,
    org_id: str,
    *,
    claim_id: str,
    source_id: str,
    snapshot_id: str | None,
    chunk_id: str | None,
    excerpt: str,
    page_number: int | None = None,
    locator: dict[str, Any] | None = None,
) -> Evidence:
    require_in_org(session, Claim, org_id, claim_id)
    require_in_org(session, Source, org_id, source_id)
    _require_snapshot_and_chunk(session, org_id, source_id, snapshot_id, chunk_id)
    evidence = Evidence(
        organization_id=org_id,
        claim_id=claim_id,
        source_id=source_id,
        snapshot_id=snapshot_id,
        chunk_id=chunk_id,
        excerpt=excerpt,
        page_number=page_number,
        locator=dict(locator or {}),
    )
    session.add(evidence)
    session.flush()
    return evidence


def get_claim(session: Session, org_id: str, claim_id: str) -> Claim | None:
    return get_in_org(session, Claim, org_id, claim_id)


def get_claims(session: Session, org_id: str, claim_ids: Iterable[str]) -> list[Claim]:
    ids = list(claim_ids)
    if not ids:
        return []
    return list(
        session.execute(
            select(Claim)
            .where(Claim.organization_id == org_id, Claim.id.in_(ids))
            .order_by(Claim.created_at, Claim.id)
        )
        .scalars()
        .all()
    )


def list_claims(
    session: Session,
    org_id: str,
    investigation_id: str,
    *,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> tuple[list[Claim], int]:
    stmt = (
        select(Claim)
        .where(Claim.organization_id == org_id, Claim.investigation_id == investigation_id)
        .order_by(Claim.created_at, Claim.id)
    )
    return paginate(session, stmt, Claim.id, limit=limit, offset=offset)


def list_all_claims(session: Session, org_id: str, investigation_id: str) -> list[Claim]:
    return list(
        session.execute(
            select(Claim)
            .where(Claim.organization_id == org_id, Claim.investigation_id == investigation_id)
            .order_by(Claim.created_at, Claim.id)
        )
        .scalars()
        .all()
    )


def count_claims(session: Session, org_id: str, investigation_id: str) -> int:
    return int(
        session.execute(
            select(func.count(Claim.id)).where(
                Claim.organization_id == org_id, Claim.investigation_id == investigation_id
            )
        ).scalar_one()
    )


def evidence_for_claims(
    session: Session, org_id: str, claim_ids: Iterable[str]
) -> dict[str, list[Evidence]]:
    """Evidence rows grouped by claim id (every requested id is present, possibly empty)."""
    ids = list(claim_ids)
    grouped: dict[str, list[Evidence]] = {cid: [] for cid in ids}
    if ids:
        rows = session.execute(
            select(Evidence)
            .where(Evidence.organization_id == org_id, Evidence.claim_id.in_(ids))
            .order_by(Evidence.created_at, Evidence.id)
        ).scalars()
        for row in rows:
            grouped[row.claim_id].append(row)
    return grouped
