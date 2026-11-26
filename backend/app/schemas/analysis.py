"""Claims, evidence, findings, reviews and the report (docs/api.md)."""

from datetime import datetime
from typing import Any

from pydantic import Field, model_validator

from app.schemas.common import (
    ApiModel,
    Classification,
    FindingStatusLiteral,
    RequestModel,
    ReviewActionLiteral,
    SeverityLiteral,
)
from app.schemas.resources import InvestigationDetail, Source

REPORT_DISCLAIMER = (
    "Findings are discrepancies between sources requiring human review, not truth verdicts."
)


class Evidence(ApiModel):
    id: str
    source_id: str
    source_label: str
    excerpt: str
    page_number: int | None
    section_title: str | None
    url: str | None
    retrieved_at: datetime | None


class Claim(ApiModel):
    id: str
    source_id: str
    subject: str
    attribute: str
    value_original: str
    value_normalized: float | str | bool | None
    unit: str | None
    value_type: str
    context: dict[str, str | None]
    published_at: str | None
    claim_text: str
    extraction_status: str
    normalization_status: str
    extraction_confidence: float
    evidence: list[Evidence]


class Finding(ApiModel):
    id: str
    investigation_id: str
    finding_type: Classification
    severity: SeverityLiteral
    summary: str
    status: FindingStatusLiteral
    attribute: str | None
    subject: str | None
    claim_ids: list[str]
    created_at: datetime


class Review(ApiModel):
    id: str
    finding_id: str
    action: ReviewActionLiteral
    note: str | None
    created_at: datetime
    actor: str


class FindingDetail(Finding):
    reason: str
    comparison_inputs: dict[str, Any]
    limitations: list[str]
    context_check: dict[str, Any]
    claims: list[Claim]
    reviews: list[Review]


class ReviewCreate(RequestModel):
    action: ReviewActionLiteral
    note: str | None = Field(default=None, max_length=5000)

    @model_validator(mode="after")
    def _note_required_for_note_action(self) -> "ReviewCreate":
        if self.note is not None and not self.note:
            self.note = None
        if self.action == "note" and not self.note:
            raise ValueError("a non-empty note is required for action 'note'")
        return self


class ReportSummary(ApiModel):
    total_claims: int
    by_classification: dict[Classification, int]


class Report(ApiModel):
    investigation: InvestigationDetail
    generated_at: datetime
    summary: ReportSummary
    findings: list[FindingDetail]
    sources: list[Source]
    limitations: list[str]
    disclaimer: str = REPORT_DISCLAIMER
