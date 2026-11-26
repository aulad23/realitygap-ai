"""Human review of findings.

Status transitions: ``false_match`` -> ``dismissed``; ``confirm_context`` -> ``reviewed``;
``note`` -> ``reviewed`` when the finding is still ``open`` (a note never re-opens or
un-dismisses a finding). Every review is appended to ``finding_reviews`` and audited.
"""

from sqlalchemy.orm import Session

from app import schemas
from app.core.errors import NotFoundError
from app.core.security import RequestContext
from app.models import FindingStatus, ReviewAction
from app.repositories import audit as audit_repo
from app.repositories import findings as findings_repo
from app.services import presenters
from app.services.finding_service import require_finding


def review_finding(
    session: Session, ctx: RequestContext, finding_id: str, body: schemas.ReviewCreate
) -> schemas.Review:
    finding = require_finding(session, ctx.org_id, finding_id)
    action = ReviewAction(body.action)
    review = findings_repo.add_review(
        session, ctx.org_id, finding_id, actor_user_id=ctx.user.id, action=action, note=body.note
    )
    if review is None:  # pragma: no cover - require_finding already checked the tenant
        raise NotFoundError("Finding not found")

    previous = finding.status
    if action is ReviewAction.FALSE_MATCH:
        new_status = FindingStatus.DISMISSED
    elif action is ReviewAction.CONFIRM_CONTEXT:
        new_status = FindingStatus.REVIEWED
    elif previous == FindingStatus.OPEN.value:
        new_status = FindingStatus.REVIEWED
    else:
        new_status = FindingStatus(previous)
    findings_repo.update_finding_status(session, ctx.org_id, finding_id, new_status)

    audit_repo.record_event(
        session,
        ctx.org_id,
        event_type="finding.reviewed",
        actor_user_id=ctx.user.id,
        entity_type="finding",
        entity_id=finding_id,
        details={
            "review_id": review.id,
            "action": action.value,
            "status_before": previous,
            "status_after": new_status.value,
        },
    )
    session.commit()
    session.refresh(review)
    return presenters.review(review)
