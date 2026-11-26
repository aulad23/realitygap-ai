"""Typed data contracts of the deterministic engine (see docs/contracts.md section 2).

All types are frozen dataclasses so results are immutable and trivially serialisable
via :meth:`to_dict`. ``claim_ids`` / ``claim_a`` / ``claim_b`` reference
``ClaimCandidate.temp_id``; the integration layer maps them to database UUIDs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

ValueType = Literal["number", "date", "boolean", "text"]
ExtractionStatus = Literal["extracted", "needs_review", "unsupported"]
NormalizationStatus = Literal["normalized", "raw", "needs_review"]
MatchStatus = Literal["matched", "not_comparable", "needs_review"]
ContextState = Literal["same", "different", "unknown"]
Severity = Literal["info", "low", "medium", "high"]
Classification = Literal[
    "conflict",
    "consistent",
    "outdated_or_temporal_change",
    "not_comparable",
    "unverified",
    "insufficient_evidence",
]

CLASSIFICATIONS: tuple[str, ...] = (
    "conflict",
    "consistent",
    "outdated_or_temporal_change",
    "not_comparable",
    "unverified",
    "insufficient_evidence",
)

#: Context keys carried by every claim (value ``None`` = not stated in the source).
CONTEXT_KEYS: tuple[str, ...] = (
    "geography",
    "version",
    "condition",
    "period",
    "method",
    "measure_basis",
)


class _Serializable:
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)  # type: ignore[call-overload]


@dataclass(frozen=True)
class ChunkInput(_Serializable):
    chunk_id: str
    source_id: str
    snapshot_id: str
    text: str
    page_number: int | None = None
    section_title: str | None = None
    source_published_at: str | None = None
    source_label: str = ""


@dataclass(frozen=True)
class ClaimCandidate(_Serializable):
    temp_id: str
    subject: str
    attribute: str
    value_original: str
    value_normalized: float | str | bool | None
    unit: str | None
    value_type: ValueType
    valid_from: str | None
    valid_to: str | None
    published_at: str | None
    context: dict[str, str | None]
    claim_text: str
    evidence_excerpt: str
    chunk_id: str
    source_id: str
    snapshot_id: str
    page_number: int | None
    extraction_method: str
    extraction_confidence: float
    extraction_status: ExtractionStatus
    normalization_status: NormalizationStatus
    #: Engine-internal normalisation details (interval bounds, qualifier, date precision,
    #: original unit, reasons). Additive to the contract; safe to persist as JSON.
    normalization_details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ComparisonResult(_Serializable):
    claim_a: str
    claim_b: str
    match_status: MatchStatus
    match_reason: str
    context_check: dict[str, ContextState]


@dataclass(frozen=True)
class FindingResult(_Serializable):
    finding_type: Classification
    severity: Severity
    summary: str
    claim_ids: list[str]
    reason: str
    comparison_inputs: dict[str, Any]
    limitations: list[str]
    context_check: dict[str, Any]


@dataclass(frozen=True)
class AnalysisResult(_Serializable):
    claims: list[ClaimCandidate]
    comparisons: list[ComparisonResult]
    findings: list[FindingResult]
