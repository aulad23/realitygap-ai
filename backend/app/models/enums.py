"""String enums for status/type columns (stored as plain VARCHAR for portability)."""

from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    ANALYST = "analyst"
    VIEWER = "viewer"


ROLE_RANK = {Role.VIEWER: 0, Role.ANALYST: 1, Role.ADMIN: 2, Role.OWNER: 3}


class InvestigationStatus(StrEnum):
    DRAFT = "draft"
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class SourceType(StrEnum):
    URL = "url"
    PDF = "pdf"


class SourceStatus(StrEnum):
    PENDING = "pending"
    FETCHING = "fetching"
    EXTRACTED = "extracted"
    FAILED = "failed"


class JobType(StrEnum):
    RUN_INVESTIGATION = "run_investigation"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"


class JobStage(StrEnum):
    QUEUED = "queued"
    FETCHING = "fetching"
    EXTRACTING = "extracting"
    CLAIMS = "claims"
    COMPARING = "comparing"
    REPORTING = "reporting"
    DONE = "done"


class FindingStatus(StrEnum):
    OPEN = "open"
    REVIEWED = "reviewed"
    DISMISSED = "dismissed"


class ReviewAction(StrEnum):
    CONFIRM_CONTEXT = "confirm_context"
    FALSE_MATCH = "false_match"
    NOTE = "note"
