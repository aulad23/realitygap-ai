"""Claims, evidence, comparisons, findings, reviews."""

from sqlalchemy import JSON, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import CreatedMixin, IdMixin, TenantMixin, TimestampMixin
from app.models.enums import FindingStatus
from app.models.tenancy import User


class Claim(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "claims"
    __table_args__ = (
        Index("ix_claims_investigation_source", "investigation_id", "source_id"),
        Index("ix_claims_org_created", "organization_id", "created_at"),
    )

    investigation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    snapshot_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_snapshots.id", ondelete="CASCADE"), index=True
    )
    chunk_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_chunks.id", ondelete="SET NULL")
    )
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    attribute: Mapped[str] = mapped_column(Text, nullable=False)
    value_original: Mapped[str] = mapped_column(Text, nullable=False)
    # float | str | bool | None, stored as JSON.
    value_normalized: Mapped[float | str | bool | None] = mapped_column(JSON, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(64))
    value_type: Mapped[str] = mapped_column(String(16), nullable=False)
    valid_from: Mapped[str | None] = mapped_column(String(32))
    valid_to: Mapped[str | None] = mapped_column(String(32))
    published_at: Mapped[str | None] = mapped_column(String(32))
    context: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False)
    extraction_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    extraction_status: Mapped[str] = mapped_column(String(20), nullable=False)
    normalization_status: Mapped[str] = mapped_column(String(20), nullable=False)


class Evidence(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "evidence"

    claim_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    snapshot_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_snapshots.id", ondelete="CASCADE"), index=True
    )
    chunk_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_chunks.id", ondelete="SET NULL")
    )
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer)
    locator: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class ClaimComparison(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "claim_comparisons"

    investigation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    claim_a_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    claim_b_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    match_status: Mapped[str] = mapped_column(String(20), nullable=False)
    match_reason: Mapped[str] = mapped_column(Text, nullable=False)
    context_check: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class Finding(IdMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "findings"
    __table_args__ = (
        Index("ix_findings_investigation_status", "investigation_id", "status"),
        Index("ix_findings_org_created", "organization_id", "created_at"),
        Index("ix_findings_investigation_type", "investigation_id", "finding_type"),
    )

    investigation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    finding_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=FindingStatus.OPEN.value
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    comparison_inputs: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    limitations: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    context_check: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    subject: Mapped[str | None] = mapped_column(Text)
    attribute: Mapped[str | None] = mapped_column(Text)
    confidence_notes: Mapped[str | None] = mapped_column(Text)


class FindingClaim(TenantMixin, Base):
    """Link table: which claims a finding is about."""

    __tablename__ = "finding_claims"

    finding_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("findings.id", ondelete="CASCADE"), primary_key=True
    )
    claim_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("claims.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class FindingReview(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "finding_reviews"

    finding_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)

    actor: Mapped[User | None] = relationship(lazy="joined")
