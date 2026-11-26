"""Request/response models for organizations, investigations, sources and jobs (docs/api.md)."""

from datetime import datetime

from pydantic import Field

from app.schemas.common import (
    ApiModel,
    Classification,
    InvestigationStatusLiteral,
    JobStageLiteral,
    JobStatusLiteral,
    RequestModel,
    SourceStatusLiteral,
    SourceTypeLiteral,
)


# ---------------------------------------------------------------- organizations
class Organization(ApiModel):
    id: str
    name: str
    slug: str


class CurrentOrganization(ApiModel):
    organization: Organization
    role: str


class OrganizationCreate(RequestModel):
    name: str = Field(min_length=1, max_length=200)


# ---------------------------------------------------------------- jobs
class Job(ApiModel):
    id: str
    investigation_id: str | None
    job_type: str
    status: JobStatusLiteral
    stage: JobStageLiteral
    progress: int
    attempts: int
    max_attempts: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunJobResponse(ApiModel):
    job_id: str
    status: JobStatusLiteral


# ---------------------------------------------------------------- sources
class Source(ApiModel):
    id: str
    source_type: SourceTypeLiteral
    submitted_url: str | None
    filename: str | None
    canonical_url: str | None
    title: str | None
    publisher: str | None
    published_at: str | None
    status: SourceStatusLiteral
    error_code: str | None
    error_message: str | None
    retrieved_at: datetime | None
    content_hash: str | None


class SourceUrlsCreate(RequestModel):
    urls: list[str] = Field(min_length=1, max_length=5)


# ---------------------------------------------------------------- investigations
class InvestigationCreate(RequestModel):
    title: str = Field(min_length=1, max_length=300)
    topic: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=5000)


class Investigation(ApiModel):
    id: str
    title: str
    topic: str
    description: str | None
    status: InvestigationStatusLiteral
    created_at: datetime
    source_count: int
    finding_counts: dict[Classification, int]


class InvestigationDetail(Investigation):
    sources: list[Source]
    latest_job: Job | None
