"""Investigations: create / list / detail / delete (tenant scoped by ``RequestContext``)."""

from sqlalchemy.orm import Session

from app import schemas
from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.core.security import RequestContext
from app.models import Investigation
from app.repositories import audit as audit_repo
from app.repositories import investigations as inv_repo
from app.repositories import sources as sources_repo
from app.services import presenters, storage

logger = get_logger(__name__)


def require_investigation(session: Session, org_id: str, investigation_id: str) -> Investigation:
    inv = inv_repo.get_investigation(session, org_id, investigation_id)
    if inv is None:
        raise NotFoundError("Investigation not found")
    return inv


def create_investigation(
    session: Session, ctx: RequestContext, body: schemas.InvestigationCreate
) -> schemas.Investigation:
    inv = inv_repo.create_investigation(
        session,
        ctx.org_id,
        title=body.title,
        topic=body.topic,
        description=body.description or None,
        created_by_user_id=ctx.user.id,
    )
    audit_repo.record_event(
        session,
        ctx.org_id,
        event_type="investigation.created",
        actor_user_id=ctx.user.id,
        entity_type="investigation",
        entity_id=inv.id,
    )
    session.commit()
    return presenters.investigations(session, ctx.org_id, [inv])[0]


def list_investigations(
    session: Session, ctx: RequestContext, *, limit: int, offset: int
) -> schemas.Page[schemas.Investigation]:
    rows, total = inv_repo.list_investigations(session, ctx.org_id, limit=limit, offset=offset)
    return schemas.Page[schemas.Investigation](
        items=presenters.investigations(session, ctx.org_id, rows),
        total=total,
        limit=limit,
        offset=offset,
    )


def get_investigation_detail(
    session: Session, ctx: RequestContext, investigation_id: str
) -> schemas.InvestigationDetail:
    inv = require_investigation(session, ctx.org_id, investigation_id)
    return presenters.investigation_detail(session, ctx.org_id, inv)


def delete_investigation(session: Session, ctx: RequestContext, investigation_id: str) -> None:
    """Delete an investigation with all its data and stored uploads."""
    require_investigation(session, ctx.org_id, investigation_id)
    source_rows = sources_repo.list_sources(session, ctx.org_id, investigation_id)
    keys = [s.storage_key for s in source_rows if s.storage_key]
    source_ids = [s.id for s in source_rows]
    inv_repo.delete_investigation(session, ctx.org_id, investigation_id)
    audit_repo.record_event(
        session,
        ctx.org_id,
        event_type="investigation.deleted",
        actor_user_id=ctx.user.id,
        entity_type="investigation",
        entity_id=investigation_id,
    )
    session.commit()
    try:
        for key in keys:
            storage.delete_key(key)
        for source_id in source_ids:
            storage.delete_source_snapshots(ctx.org_id, source_id)
    except OSError:
        # The database rows are gone; leftover files are logged for manual cleanup.
        logger.warning(
            "stored_file_delete_failed", exc_info=True, extra={"investigation_id": investigation_id}
        )
