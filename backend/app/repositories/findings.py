"""Findings, comparisons and reviews (tenant scoped)."""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models import (
    Claim,
    ClaimComparison,
    Evidence,
    Finding,
    FindingClaim,
    FindingReview,
    FindingStatus,
    Investigation,
    ReviewAction,
)
from app.repositories._common import DEFAULT_LIMIT, get_in_org, paginate, require_in_org


# ---------------------------------------------------------------- comparisons
def create_comparison(
    session: Session,
    org_id: str,
    *,
    investigation_id: str,
    claim_a_id: str,
    claim_b_id: str,
    match_status: str,
    match_reason: str,
    context_check: dict[str, Any] | None = None,
) -> ClaimComparison:
    require_in_org(session, Investigation, org_id, investigation_id)
    require_in_org(session, Claim, org_id, claim_a_id)
    require_in_org(session, Claim, org_id, claim_b_id)
    comparison = ClaimComparison(
        organization_id=org_id,
        investigation_id=investigation_id,
        claim_a_id=claim_a_id,
        claim_b_id=claim_b_id,
        match_status=match_status,
        match_reason=match_reason,
        context_check=dict(context_check or {}),
    )
    session.add(comparison)
    session.flush()
    return comparison


def list_comparisons(
    session: Session, org_id: str, investigation_id: str
) -> list[ClaimComparison]:
    return list(
        session.execute(
            select(ClaimComparison)
            .where(
                ClaimComparison.organization_id == org_id,
                ClaimComparison.investigation_id == investigation_id,
            )
            .order_by(ClaimComparison.created_at, ClaimComparison.id)
        )
        .scalars()
        .all()
    )


# ---------------------------------------------------------------- findings
def create_finding(
    session: Session,
    org_id: str,
    *,
    investigation_id: str,
    finding_type: str,
    severity: str,
    summary: str,
    reason: str,
    claim_ids: Iterable[str],
    comparison_inputs: dict[str, Any] | None = None,
    limitations: list[str] | None = None,
    context_check: dict[str, Any] | None = None,
    subject: str | None = None,
    attribute: str | None = None,
    confidence_notes: str | None = None,
) -> Finding:
    """Create a finding linked to claims. All claims must belong to ``org_id`` and the
    investigation, otherwise ``NotFoundError`` is raised and nothing is written."""
    require_in_org(session, Investigation, org_id, investigation_id)
    ordered_ids = list(dict.fromkeys(claim_ids))
    if ordered_ids:
        found = set(
            session.execute(
                select(Claim.id).where(
                    Claim.organization_id == org_id,
                    Claim.investigation_id == investigation_id,
                    Claim.id.in_(ordered_ids),
                )
            )
            .scalars()
            .all()
        )
        if found != set(ordered_ids):
            raise NotFoundError("Claim not found", code="not_found")
    finding = Finding(
        organization_id=org_id,
        investigation_id=investigation_id,
        finding_type=finding_type,
        severity=severity,
        summary=summary,
        reason=reason,
        status=FindingStatus.OPEN.value,
        comparison_inputs=dict(comparison_inputs or {}),
        limitations=list(limitations or []),
        context_check=dict(context_check or {}),
        subject=subject,
        attribute=attribute,
        confidence_notes=confidence_notes,
    )
    session.add(finding)
    session.flush()
    for position, claim_id in enumerate(ordered_ids):
        session.add(
            FindingClaim(
                organization_id=org_id, finding_id=finding.id, claim_id=claim_id, position=position
            )
        )
    session.flush()
    return finding


def get_finding(session: Session, org_id: str, finding_id: str) -> Finding | None:
    return get_in_org(session, Finding, org_id, finding_id)


def list_findings(
    session: Session,
    org_id: str,
    investigation_id: str,
    *,
    finding_type: str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> tuple[list[Finding], int]:
    stmt = select(Finding).where(
        Finding.organization_id == org_id, Finding.investigation_id == investigation_id
    )
    if finding_type is not None:
        stmt = stmt.where(Finding.finding_type == finding_type)
    stmt = stmt.order_by(Finding.created_at, Finding.id)
    return paginate(session, stmt, Finding.id, limit=limit, offset=offset)


def list_all_findings(session: Session, org_id: str, investigation_id: str) -> list[Finding]:
    return list(
        session.execute(
            select(Finding)
            .where(Finding.organization_id == org_id, Finding.investigation_id == investigation_id)
            .order_by(Finding.created_at, Finding.id)
        )
        .scalars()
        .all()
    )


def claim_ids_for_findings(
    session: Session, org_id: str, finding_ids: Iterable[str]
) -> dict[str, list[str]]:
    """Linked claim ids per finding id, in link order (every requested id is present)."""
    ids = list(finding_ids)
    grouped: dict[str, list[str]] = {fid: [] for fid in ids}
    if ids:
        rows = session.execute(
            select(FindingClaim.finding_id, FindingClaim.claim_id)
            .where(FindingClaim.organization_id == org_id, FindingClaim.finding_id.in_(ids))
            .order_by(FindingClaim.finding_id, FindingClaim.position)
        ).all()
        for finding_id, claim_id in rows:
            grouped[finding_id].append(claim_id)
    return grouped


def count_findings_by_type(
    session: Session, org_id: str, investigation_ids: Iterable[str]
) -> dict[str, dict[str, int]]:
    """``{investigation_id: {finding_type: count}}``; investigations without findings map to {}."""
    ids = list(investigation_ids)
    result: dict[str, dict[str, int]] = {i: {} for i in ids}
    if ids:
        rows = session.execute(
            select(Finding.investigation_id, Finding.finding_type, func.count(Finding.id))
            .where(Finding.organization_id == org_id, Finding.investigation_id.in_(ids))
            .group_by(Finding.investigation_id, Finding.finding_type)
        ).all()
        for inv_id, finding_type, n in rows:
            result[inv_id][finding_type] = int(n)
    return result


def update_finding_status(
    session: Session, org_id: str, finding_id: str, status: str | FindingStatus
) -> Finding | None:
    finding = get_finding(session, org_id, finding_id)
    if finding is None:
        return None
    finding.status = FindingStatus(status).value
    session.flush()
    return finding


# ---------------------------------------------------------------- reviews
def add_review(
    session: Session,
    org_id: str,
    finding_id: str,
    *,
    actor_user_id: str | None,
    action: str | ReviewAction,
    note: str | None = None,
) -> FindingReview | None:
    """Append a review. Returns ``None`` if the finding is not in ``org_id``."""
    if get_finding(session, org_id, finding_id) is None:
        return None
    review = FindingReview(
        organization_id=org_id,
        finding_id=finding_id,
        actor_user_id=actor_user_id,
        action=ReviewAction(action).value,
        note=note,
    )
    session.add(review)
    session.flush()
    return review


def list_reviews(session: Session, org_id: str, finding_id: str) -> list[FindingReview]:
    return list(
        session.execute(
            select(FindingReview)
            .where(FindingReview.organization_id == org_id, FindingReview.finding_id == finding_id)
            .order_by(FindingReview.created_at, FindingReview.id)
        )
        .scalars()
        .all()
    )


# ---------------------------------------------------------------- re-run support
def clear_analysis(session: Session, org_id: str, investigation_id: str) -> None:
    """Delete claims, evidence, comparisons, findings (and their links/reviews) of an
    investigation so a re-run starts clean. Sources, snapshots and chunks are kept."""
    finding_ids = select(Finding.id).where(
        Finding.organization_id == org_id, Finding.investigation_id == investigation_id
    )
    claim_ids = select(Claim.id).where(
        Claim.organization_id == org_id, Claim.investigation_id == investigation_id
    )
    session.execute(
        delete(FindingReview).where(
            FindingReview.organization_id == org_id, FindingReview.finding_id.in_(finding_ids)
        )
    )
    session.execute(
        delete(FindingClaim).where(
            FindingClaim.organization_id == org_id, FindingClaim.finding_id.in_(finding_ids)
        )
    )
    session.execute(
        delete(Finding).where(
            Finding.organization_id == org_id, Finding.investigation_id == investigation_id
        )
    )
    session.execute(
        delete(ClaimComparison).where(
            ClaimComparison.organization_id == org_id,
            ClaimComparison.investigation_id == investigation_id,
        )
    )
    session.execute(
        delete(Evidence).where(Evidence.organization_id == org_id, Evidence.claim_id.in_(claim_ids))
    )
    session.execute(
        delete(Claim).where(
            Claim.organization_id == org_id, Claim.investigation_id == investigation_id
        )
    )
    session.flush()
    session.expire_all()
