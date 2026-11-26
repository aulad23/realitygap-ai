"""Local development bootstrap: default organization, user and owner membership."""

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Organization, Role, User
from app.repositories import organizations as org_repo

LOCAL_ORG_NAME = "Local Organization"
LOCAL_ORG_SLUG = "local"


def ensure_local_dev_context(session: Session) -> tuple[Organization, User]:
    """Idempotently create "Local Organization" / ``local@localhost`` with an owner membership.

    Flushes but does not commit; the caller owns the transaction.
    """
    org = org_repo.get_organization_by_slug(session, LOCAL_ORG_SLUG)
    if org is None:
        org = org_repo.create_organization(session, name=LOCAL_ORG_NAME, slug=LOCAL_ORG_SLUG)
    user = org_repo.get_user_by_email(session, settings.dev_user_email)
    if user is None:
        user = org_repo.create_user(
            session, email=settings.dev_user_email, display_name="Local User"
        )
    if org_repo.get_membership(session, org.id, user.id) is None:
        org_repo.add_membership(session, org_id=org.id, user_id=user.id, role=Role.OWNER)
    return org, user
