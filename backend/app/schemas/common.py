"""Shared API schema pieces: pagination envelope and literal types (docs/api.md)."""

from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")

#: Upper bound for ``?limit=`` on every list endpoint.
MAX_PAGE_LIMIT = 100
DEFAULT_PAGE_LIMIT = 20

Classification = Literal[
    "conflict",
    "consistent",
    "outdated_or_temporal_change",
    "not_comparable",
    "unverified",
    "insufficient_evidence",
]
CLASSIFICATION_VALUES: tuple[str, ...] = (
    "conflict",
    "consistent",
    "outdated_or_temporal_change",
    "not_comparable",
    "unverified",
    "insufficient_evidence",
)
InvestigationStatusLiteral = Literal["draft", "queued", "processing", "completed", "partial", "failed"]
SourceTypeLiteral = Literal["url", "pdf"]
SourceStatusLiteral = Literal["pending", "fetching", "extracted", "failed"]
JobStatusLiteral = Literal["queued", "running", "succeeded", "partial", "failed"]
JobStageLiteral = Literal["queued", "fetching", "extracting", "claims", "comparing", "reporting", "done"]
SeverityLiteral = Literal["info", "low", "medium", "high"]
FindingStatusLiteral = Literal["open", "reviewed", "dismissed"]
ReviewActionLiteral = Literal["confirm_context", "false_match", "note"]
ContextStateLiteral = Literal["same", "different", "unknown"]


class ApiModel(BaseModel):
    """Base for response models (attribute access allowed, extra fields forbidden)."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class RequestModel(BaseModel):
    """Base for request bodies: unknown fields are rejected, strings are stripped."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Page(ApiModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class ItemList(ApiModel, Generic[T]):
    items: list[T]


def empty_classification_counts() -> dict[str, int]:
    return dict.fromkeys(CLASSIFICATION_VALUES, 0)
