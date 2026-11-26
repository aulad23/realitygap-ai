"""Read access to findings."""

from sqlalchemy.orm import Session

from app import schemas
from app.core.errors import NotFoundError
from app.core.security import RequestContext
from app.models import Finding
from app.repositories import findings as findings_repo
from app.services import presenters
from app.services.investigation_service import require_investigation


def require_finding(session: Session, org_id: str, finding_id: str) -> Finding:
    finding = findings_repo.get_finding(session, org_id, finding_id)
    if finding is None:
        raise NotFoundError("Finding not found")
    return finding


def list_findings(
    session: Session,
    ctx: RequestContext,
    investigation_id: str,
    *,
    finding_type: str | None,
    limit: int,
    offset: int,
) -> schemas.Page[schemas.Finding]:
    require_investigation(session, ctx.org_id, investigation_id)
    rows, total = findings_repo.list_findings(
        session, ctx.org_id, investigation_id, finding_type=finding_type, limit=limit, offset=offset
    )
    return schemas.Page[schemas.Finding](
        items=presenters.findings(session, ctx.org_id, rows), total=total, limit=limit, offset=offset
    )


def get_finding_detail(session: Session, ctx: RequestContext, finding_id: str) -> schemas.FindingDetail:
    finding = require_finding(session, ctx.org_id, finding_id)
    return presenters.finding_details(session, ctx.org_id, [finding])[0]
