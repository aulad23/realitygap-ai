"""Investigations, sources, snapshots, chunks."""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UTCDateTime
from app.models.base import CreatedMixin, IdMixin, TenantMixin, TimestampMixin
from app.models.enums import InvestigationStatus, SourceStatus


class Investigation(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "investigations"
    __table_args__ = (
        Index("ix_investigations_org_created", "organization_id", "created_at"),
        Index("ix_investigations_org_status", "organization_id", "status"),
    )

    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    topic: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=InvestigationStatus.DRAFT.value
    )


class Source(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "sources"
    __table_args__ = (
        Index("ix_sources_investigation_status", "investigation_id", "status"),
        Index("ix_sources_org_created", "organization_id", "created_at"),
        UniqueConstraint(
            "investigation_id", "idempotency_key", name="uq_sources_investigation_id_idempotency_key"
        ),
    )

    investigation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_type: Mapped[str] = mapped_column(String(10), nullable=False)  # url | pdf
    submitted_url: Mapped[str | None] = mapped_column(Text)
    canonical_url: Mapped[str | None] = mapped_column(Text)
    filename: Mapped[str | None] = mapped_column(String(500))
    title: Mapped[str | None] = mapped_column(Text)
    publisher: Mapped[str | None] = mapped_column(String(500))
    # ISO date string exactly as extracted from the source (never invented).
    published_at: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SourceStatus.PENDING.value
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    storage_key: Mapped[str | None] = mapped_column(String(500))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    # Snapshot produced by the latest successful fetch/extraction (migration 0002). Plain
    # column (no FK) to avoid a sources <-> source_snapshots foreign-key cycle.
    current_snapshot_id: Mapped[str | None] = mapped_column(String(36))
    retrieved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class SourceSnapshot(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "source_snapshots"
    __table_args__ = (
        UniqueConstraint("source_id", "content_hash", name="uq_source_snapshots_source_id_content_hash"),
        Index("ix_source_snapshots_source_retrieved", "source_id", "retrieved_at"),
    )

    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    retrieved_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer)
    final_url: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str | None] = mapped_column(String(200))
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_storage_key: Mapped[str | None] = mapped_column(String(500))
    text_storage_key: Mapped[str | None] = mapped_column(String(500))
    extraction_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    warnings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class SourceChunk(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "source_chunks"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "chunk_index", name="uq_source_chunks_snapshot_id_chunk_index"
        ),
    )

    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    snapshot_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_snapshots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer)
    section_title: Mapped[str | None] = mapped_column(Text)
