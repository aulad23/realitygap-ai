"""Shared FastAPI dependencies for v1 routes (session, request context, paging, headers)."""

from typing import Annotated

from fastapi import Depends, Header, Query
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.core.security import RequestContext, get_request_context, require_min_role
from app.models import Role
from app.schemas import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT

SessionDep = Annotated[Session, Depends(get_session)]
#: Any member of the organization (read access).
ContextDep = Annotated[RequestContext, Depends(get_request_context)]
#: Members allowed to change data (analyst, admin, owner).
WriterDep = Annotated[RequestContext, Depends(require_min_role(Role.ANALYST))]
#: Members allowed to delete data (admin, owner).
AdminDep = Annotated[RequestContext, Depends(require_min_role(Role.ADMIN))]
IdempotencyKeyDep = Annotated[str | None, Header(alias="Idempotency-Key")]
LimitDep = Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)]
OffsetDep = Annotated[int, Query(ge=0)]

__all__ = [
    "DEFAULT_PAGE_LIMIT",
    "AdminDep",
    "ContextDep",
    "IdempotencyKeyDep",
    "LimitDep",
    "OffsetDep",
    "SessionDep",
    "WriterDep",
]
