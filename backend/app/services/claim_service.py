"""Read access to extracted claims (with their exact evidence excerpts)."""

from sqlalchemy.orm import Session

from app import schemas
from app.core.security import RequestContext
from app.repositories import claims as claims_repo
from app.services import presenters
from app.services.investigation_service import require_investigation


def list_claims(
    session: Session, ctx: RequestContext, investigation_id: str, *, limit: int, offset: int
) -> schemas.Page[schemas.Claim]:
    require_investigation(session, ctx.org_id, investigation_id)
    rows, total = claims_repo.list_claims(
        session, ctx.org_id, investigation_id, limit=limit, offset=offset
    )
    return schemas.Page[schemas.Claim](
        items=presenters.claims(session, ctx.org_id, rows), total=total, limit=limit, offset=offset
    )
