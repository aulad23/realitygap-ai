"""Shared repository helpers.

Conventions:
* Repositories take an open ``Session`` and call ``flush()`` (never ``commit()``) so that services
  own transaction boundaries. The one exception is ``jobs.claim_next`` which commits so the claim
  is immediately visible to other workers.
* Every tenant-private read/update takes ``org_id`` and filters on it; a record that belongs to
  another organization is indistinguishable from a missing one (``None`` / empty result).
"""

from typing import Any, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError

T = TypeVar("T")

DEFAULT_LIMIT = 20
MAX_LIMIT = 200


def clamp_page(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, MAX_LIMIT)), max(0, offset)


def paginate(session: Session, stmt: Select[Any], count_from: Any, *, limit: int, offset: int):
    """Run ``stmt`` with limit/offset and return ``(rows, total)``.

    ``count_from`` is the primary key column used for ``COUNT`` over the un-paginated filter.
    """
    limit, offset = clamp_page(limit, offset)
    total = session.execute(
        select(func.count()).select_from(stmt.with_only_columns(count_from).order_by(None).subquery())
    ).scalar_one()
    rows = list(session.execute(stmt.limit(limit).offset(offset)).scalars().all())
    return rows, int(total)


def get_in_org(session: Session, model: type[T], org_id: str, record_id: str) -> T | None:
    """Fetch ``model`` by id only if it belongs to ``org_id``."""
    return session.execute(
        select(model).where(model.id == record_id, model.organization_id == org_id)  # type: ignore[attr-defined]
    ).scalar_one_or_none()


def require_in_org(session: Session, model: type[T], org_id: str, record_id: str) -> T:
    record = get_in_org(session, model, org_id, record_id)
    if record is None:
        raise NotFoundError(f"{model.__name__} not found", code="not_found")  # type: ignore[attr-defined]
    return record
