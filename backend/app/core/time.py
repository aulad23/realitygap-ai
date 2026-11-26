"""UTC time and id helpers shared across the backend."""

import uuid
from datetime import UTC, datetime


def utcnow() -> datetime:
    """Current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def new_uuid() -> str:
    """New random UUID as a 36-char string (primary key format)."""
    return str(uuid.uuid4())


def ensure_utc(value: datetime) -> datetime:
    """Normalize a datetime to tz-aware UTC (naive values are assumed to be UTC)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
