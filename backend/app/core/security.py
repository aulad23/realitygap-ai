"""Dev-mode authentication and role checks.

The acting user comes from the ``X-RG-User`` header (an email) or, when the header is absent and
``RG_DEV_AUTH_ENABLED=true``, the local dev user. The organization and role are always resolved
from the user's membership - never from client-supplied organization ids.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.bootstrap import ensure_local_dev_context
from app.core.config import settings
from app.core.database import get_session
from app.core.errors import AuthenticationError, ForbiddenError
from app.core.logging import get_logger
from app.models import ROLE_RANK, Organization, Role, User
from app.repositories import organizations as org_repo

USER_HEADER = "X-RG-User"
logger = get_logger(__name__)


@dataclass(frozen=True)
class RequestContext:
    user: User
    organization: Organization
    role: str

    @property
    def org_id(self) -> str:
        return self.organization.id


def has_min_role(role: str, minimum: str | Role) -> bool:
    return ROLE_RANK[Role(role)] >= ROLE_RANK[Role(minimum)]


def resolve_context(session: Session, header_email: str | None) -> RequestContext:
    """Resolve the request context for ``header_email`` (may be ``None``)."""
    if not settings.dev_auth_enabled:
        raise AuthenticationError("Authentication required", code="unauthenticated")

    email = (header_email or "").strip().lower()
    if not email:
        _org, user = ensure_local_dev_context(session)
        session.commit()
        email = user.email

    user = org_repo.get_user_by_email(session, email)
    if user is None or not user.is_active:
        raise AuthenticationError("Unknown or inactive user", code="unauthenticated")
    memberships = org_repo.list_memberships_for_user(session, user.id)
    if not memberships:
        raise ForbiddenError("User has no organization membership", code="no_membership")
    membership = memberships[0]
    return RequestContext(user=user, organization=membership.organization, role=membership.role)


def get_request_context(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> RequestContext:
    """FastAPI dependency returning the authenticated ``RequestContext``."""
    context = resolve_context(session, request.headers.get(USER_HEADER))
    request.state.org_id = context.organization.id
    return context


def require_role(*roles: str | Role) -> Callable[..., RequestContext]:
    """Dependency factory: allow only the listed roles (exact match)."""
    allowed = {Role(r).value for r in roles}

    def dependency(
        context: Annotated[RequestContext, Depends(get_request_context)],
    ) -> RequestContext:
        if context.role not in allowed:
            raise ForbiddenError("Insufficient role for this action", code="forbidden")
        return context

    return dependency


def require_min_role(minimum: str | Role) -> Callable[..., RequestContext]:
    """Dependency factory: allow ``minimum`` and any higher role (viewer < analyst < admin < owner)."""

    def dependency(
        context: Annotated[RequestContext, Depends(get_request_context)],
    ) -> RequestContext:
        if not has_min_role(context.role, minimum):
            raise ForbiddenError("Insufficient role for this action", code="forbidden")
        return context

    return dependency
