"""Sources, snapshots and chunks (tenant scoped)."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Investigation,
    Source,
    SourceChunk,
    SourceSnapshot,
    SourceStatus,
    SourceType,
)
from app.repositories._common import get_in_org, require_in_org

_UPDATABLE_SOURCE_FIELDS = {
    "canonical_url",
    "title",
    "publisher",
    "published_at",
    "status",
    "error_code",
    "error_message",
    "storage_key",
    "filename",
    "current_snapshot_id",
    "retrieved_at",
}


# ---------------------------------------------------------------- sources
def create_source(
    session: Session,
    org_id: str,
    investigation_id: str,
    *,
    source_type: str | SourceType,
    submitted_url: str | None = None,
    filename: str | None = None,
    storage_key: str | None = None,
    idempotency_key: str | None = None,
) -> Source:
    """Create a source; raises ``NotFoundError`` if the investigation is not in ``org_id``."""
    require_in_org(session, Investigation, org_id, investigation_id)
    source = Source(
        organization_id=org_id,
        investigation_id=investigation_id,
        source_type=SourceType(source_type).value,
        submitted_url=submitted_url,
        filename=filename,
        storage_key=storage_key,
        idempotency_key=idempotency_key,
        status=SourceStatus.PENDING.value,
    )
    session.add(source)
    session.flush()
    return source


def get_source(session: Session, org_id: str, source_id: str) -> Source | None:
    return get_in_org(session, Source, org_id, source_id)


def get_source_by_idempotency_key(
    session: Session, org_id: str, investigation_id: str, idempotency_key: str
) -> Source | None:
    return session.execute(
        select(Source).where(
            Source.organization_id == org_id,
            Source.investigation_id == investigation_id,
            Source.idempotency_key == idempotency_key,
        )
    ).scalar_one_or_none()


def list_sources(session: Session, org_id: str, investigation_id: str) -> list[Source]:
    return list(
        session.execute(
            select(Source)
            .where(Source.organization_id == org_id, Source.investigation_id == investigation_id)
            .order_by(Source.created_at, Source.id)
        )
        .scalars()
        .all()
    )


def count_sources(session: Session, org_id: str, investigation_id: str) -> int:
    return int(
        session.execute(
            select(func.count(Source.id)).where(
                Source.organization_id == org_id, Source.investigation_id == investigation_id
            )
        ).scalar_one()
    )


def source_counts(session: Session, org_id: str, investigation_ids: Iterable[str]) -> dict[str, int]:
    """Number of sources per investigation id (ids with none map to 0)."""
    ids = list(investigation_ids)
    counts = dict.fromkeys(ids, 0)
    if ids:
        rows = session.execute(
            select(Source.investigation_id, func.count(Source.id))
            .where(Source.organization_id == org_id, Source.investigation_id.in_(ids))
            .group_by(Source.investigation_id)
        ).all()
        counts.update({inv_id: int(n) for inv_id, n in rows})
    return counts


def update_source(session: Session, org_id: str, source_id: str, **fields: Any) -> Source | None:
    """Update allow-listed columns. Returns ``None`` if the source is not in ``org_id``."""
    unknown = set(fields) - _UPDATABLE_SOURCE_FIELDS
    if unknown:
        raise ValueError(f"Unsupported source fields: {sorted(unknown)}")
    source = get_source(session, org_id, source_id)
    if source is None:
        return None
    for key, value in fields.items():
        if key == "status":
            value = SourceStatus(value).value
        setattr(source, key, value)
    session.flush()
    return source


# ---------------------------------------------------------------- snapshots
def get_snapshot(session: Session, org_id: str, snapshot_id: str) -> SourceSnapshot | None:
    return get_in_org(session, SourceSnapshot, org_id, snapshot_id)


def get_snapshot_by_hash(
    session: Session, org_id: str, source_id: str, content_hash: str
) -> SourceSnapshot | None:
    return session.execute(
        select(SourceSnapshot).where(
            SourceSnapshot.organization_id == org_id,
            SourceSnapshot.source_id == source_id,
            SourceSnapshot.content_hash == content_hash,
        )
    ).scalar_one_or_none()


def get_or_create_snapshot(
    session: Session,
    org_id: str,
    source_id: str,
    *,
    content_hash: str,
    retrieved_at: datetime,
    http_status: int | None = None,
    final_url: str | None = None,
    content_type: str | None = None,
    raw_storage_key: str | None = None,
    text_storage_key: str | None = None,
    extraction_status: str = "extracted",
    warnings: list[str] | None = None,
) -> tuple[SourceSnapshot, bool]:
    """Snapshots are unique per ``(source_id, content_hash)``; re-fetching identical content
    returns the existing snapshot. Returns ``(snapshot, created)``."""
    require_in_org(session, Source, org_id, source_id)
    existing = get_snapshot_by_hash(session, org_id, source_id, content_hash)
    if existing is not None:
        return existing, False
    snapshot = SourceSnapshot(
        organization_id=org_id,
        source_id=source_id,
        content_hash=content_hash,
        retrieved_at=retrieved_at,
        http_status=http_status,
        final_url=final_url,
        content_type=content_type,
        raw_storage_key=raw_storage_key,
        text_storage_key=text_storage_key,
        extraction_status=extraction_status,
        warnings=list(warnings or []),
    )
    try:
        with session.begin_nested():
            session.add(snapshot)
            session.flush()
    except IntegrityError:
        existing = get_snapshot_by_hash(session, org_id, source_id, content_hash)
        if existing is None:
            raise
        return existing, False
    return snapshot, True


def latest_snapshot(session: Session, org_id: str, source_id: str) -> SourceSnapshot | None:
    return (
        session.execute(
            select(SourceSnapshot)
            .where(SourceSnapshot.organization_id == org_id, SourceSnapshot.source_id == source_id)
            .order_by(SourceSnapshot.retrieved_at.desc(), SourceSnapshot.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )


def latest_snapshots(
    session: Session, org_id: str, source_ids: Iterable[str]
) -> dict[str, SourceSnapshot]:
    """Most recent snapshot per source id (sources without snapshots are absent)."""
    ids = list(source_ids)
    if not ids:
        return {}
    rows = (
        session.execute(
            select(SourceSnapshot)
            .where(SourceSnapshot.organization_id == org_id, SourceSnapshot.source_id.in_(ids))
            .order_by(SourceSnapshot.retrieved_at.asc(), SourceSnapshot.created_at.asc())
        )
        .scalars()
        .all()
    )
    return {snap.source_id: snap for snap in rows}  # later (newer) rows overwrite earlier


# ---------------------------------------------------------------- chunks
def add_chunks(
    session: Session, org_id: str, snapshot_id: str, chunks: Iterable[Any]
) -> list[SourceChunk]:
    """Store chunks for a snapshot. Items need ``chunk_index``, ``text``, ``page_number`` and
    ``section_title`` attributes (e.g. ``app.ingestion.Chunk``). Idempotent: if the snapshot
    already has chunks (content is immutable per hash) the existing ones are returned."""
    snapshot = require_in_org(session, SourceSnapshot, org_id, snapshot_id)
    existing = list_chunks(session, org_id, snapshot_id)
    if existing:
        return existing
    rows = [
        SourceChunk(
            organization_id=org_id,
            source_id=snapshot.source_id,
            snapshot_id=snapshot_id,
            chunk_index=c.chunk_index,
            text=c.text,
            page_number=getattr(c, "page_number", None),
            section_title=getattr(c, "section_title", None),
        )
        for c in chunks
    ]
    session.add_all(rows)
    session.flush()
    return rows


def list_chunks(session: Session, org_id: str, snapshot_id: str) -> list[SourceChunk]:
    return list(
        session.execute(
            select(SourceChunk)
            .where(SourceChunk.organization_id == org_id, SourceChunk.snapshot_id == snapshot_id)
            .order_by(SourceChunk.chunk_index)
        )
        .scalars()
        .all()
    )


def get_chunk(session: Session, org_id: str, chunk_id: str) -> SourceChunk | None:
    return get_in_org(session, SourceChunk, org_id, chunk_id)


def get_snapshots(
    session: Session, org_id: str, snapshot_ids: Iterable[str | None]
) -> dict[str, SourceSnapshot]:
    """Snapshots by id (ids of other organizations / unknown ids are absent)."""
    ids = list({sid for sid in snapshot_ids if sid})
    if not ids:
        return {}
    rows = session.execute(
        select(SourceSnapshot).where(
            SourceSnapshot.organization_id == org_id, SourceSnapshot.id.in_(ids)
        )
    ).scalars()
    return {snap.id: snap for snap in rows}
