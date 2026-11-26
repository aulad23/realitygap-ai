"""Current organization and organization creation."""

from sqlalchemy.orm import Session

from app import schemas
from app.core.security import RequestContext
from app.models import Role
from app.repositories import audit as audit_repo
from app.repositories import organizations as org_repo
from app.services import presenters


def current_organization(ctx: RequestContext) -> schemas.CurrentOrganization:
    return schemas.CurrentOrganization(
        organization=presenters.organization(ctx.organization), role=ctx.role
    )


def create_organization(
    session: Session, ctx: RequestContext, body: schemas.OrganizationCreate
) -> schemas.Organization:
    """Create an organization with the caller as owner. The caller's *current* organization is
    unchanged (it is always resolved from the oldest membership)."""
    org = org_repo.create_organization(session, name=body.name)
    org_repo.add_membership(session, org_id=org.id, user_id=ctx.user.id, role=Role.OWNER)
    audit_repo.record_event(
        session,
        org.id,
        event_type="organization.created",
        actor_user_id=ctx.user.id,
        entity_type="organization",
        entity_id=org.id,
    )
    session.commit()
    return presenters.organization(org)
