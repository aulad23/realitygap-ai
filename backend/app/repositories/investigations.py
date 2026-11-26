"""Investigation repository (tenant scoped)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Investigation, InvestigationStatus
from app.repositories._common import DEFAULT_LIMIT, get_in_org, paginate


def create_investigation(
    session: Session,
    org_id: str,
    *,
    title: str,
    topic: str,
    description: str | None = None,
    created_by_user_id: str | None = None,
) -> Investigation:
    inv = Investigation(
        organization_id=org_id,
        title=title,
        topic=topic,
        description=description,
        created_by_user_id=created_by_user_id,
        status=InvestigationStatus.DRAFT.value,
    )
    session.add(inv)
    session.flush()
    return inv


def get_investigation(session: Session, org_id: str, investigation_id: str) -> Investigation | None:
    return get_in_org(session, Investigation, org_id, investigation_id)


def list_investigations(
    session: Session, org_id: str, *, limit: int = DEFAULT_LIMIT, offset: int = 0
) -> tuple[list[Investigation], int]:
    """Newest first. Returns ``(items, total)``."""
    stmt = (
        select(Investigation)
        .where(Investigation.organization_id == org_id)
        .order_by(Investigation.created_at.desc(), Investigation.id)
    )
    return paginate(session, stmt, Investigation.id, limit=limit, offset=offset)


def update_investigation_status(
    session: Session, org_id: str, investigation_id: str, status: str | InvestigationStatus
) -> Investigation | None:
    inv = get_investigation(session, org_id, investigation_id)
    if inv is None:
        return None
    inv.status = InvestigationStatus(status).value
    session.flush()
    return inv


def delete_investigation(session: Session, org_id: str, investigation_id: str) -> bool:
    """Delete an investigation (children cascade in the database). ``False`` if not in org."""
    inv = get_investigation(session, org_id, investigation_id)
    if inv is None:
        return False
    session.delete(inv)
    session.flush()
    return True
