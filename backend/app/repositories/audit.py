"""Audit events (append-only, tenant scoped). Never put secrets or document text in ``details``."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import redact, request_id_ctx
from app.models import AuditEvent
from app.repositories._common import DEFAULT_LIMIT, paginate


def record_event(
    session: Session,
    org_id: str,
    *,
    event_type: str,
    actor_user_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        organization_id=org_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        request_id=request_id or request_id_ctx.get(),
        details=redact(details or {}),
    )
    session.add(event)
    session.flush()
    return event


def list_events(
    session: Session,
    org_id: str,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> tuple[list[AuditEvent], int]:
    stmt = select(AuditEvent).where(AuditEvent.organization_id == org_id)
    if entity_type is not None:
        stmt = stmt.where(AuditEvent.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(AuditEvent.entity_id == entity_id)
    stmt = stmt.order_by(AuditEvent.created_at.desc(), AuditEvent.id)
    return paginate(session, stmt, AuditEvent.id, limit=limit, offset=offset)
