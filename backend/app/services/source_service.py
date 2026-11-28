"""Adding sources to an investigation: URLs and PDF uploads.

URL submission only performs *syntactic* safety checks (scheme, credentials, literal IPs, blocked
host names) via ``validate_url`` with a placeholder resolver - DNS resolution and the full SSRF
checks happen again at fetch time in the worker (a hostname that resolves to a private address
is therefore recorded as a per-source failure with ``error_code='unsafe_url'``).
"""

import re
from dataclasses import dataclass
from typing import BinaryIO

from sqlalchemy.orm import Session

from app import schemas
from app.core.config import settings
from app.core.errors import AppError, ConflictError, ValidationError
from app.core.sanitize import public_error_message
from app.core.security import RequestContext
from app.ingestion import ExtractionError, IngestionError, validate_pdf_bytes, validate_url
from app.models import Source, SourceType
from app.repositories import audit as audit_repo
from app.repositories import sources as sources_repo
from app.services import presenters, storage
from app.services.investigation_service import require_investigation

#: Placeholder "resolution" for submission-time validation: any public address, so only the
#: syntax/scheme/literal-IP/host-name rules apply here. Real DNS is checked at fetch time.
_PLACEHOLDER_PUBLIC_IP = "93.184.216.34"
PDF_MIME_TYPES = frozenset({"application/pdf", "application/x-pdf"})
MAX_IDEMPOTENCY_KEY_LENGTH = 100
_IDEMPOTENCY_KEY_RE = re.compile(rf"^[\x21-\x7e]{{1,{MAX_IDEMPOTENCY_KEY_LENGTH}}}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class PayloadTooLargeError(AppError):
    status_code = 413
    code = "too_large"


class UnsupportedMediaTypeError(AppError):
    status_code = 415
    code = "unsupported_media_type"


@dataclass(frozen=True)
class IncomingFile:
    filename: str | None
    content_type: str | None
    stream: BinaryIO


def check_idempotency_key(key: str | None) -> str | None:
    if key is None:
        return None
    key = key.strip()
    if not _IDEMPOTENCY_KEY_RE.match(key):
        raise ValidationError(
            f"Idempotency-Key must be 1-{MAX_IDEMPOTENCY_KEY_LENGTH} printable ASCII characters",
            code="invalid_idempotency_key",
        )
    return key


def _placeholder_resolver(_host: str) -> list[str]:
    return [_PLACEHOLDER_PUBLIC_IP]


def _replayed_sources(
    session: Session, org_id: str, investigation_id: str, key: str
) -> list[Source] | None:
    """Sources created by an earlier request with the same Idempotency-Key, or ``None``."""
    found: list[Source] = []
    for i in range(settings.max_sources_per_investigation):
        row = sources_repo.get_source_by_idempotency_key(
            session, org_id, investigation_id, f"{key}:{i}"
        )
        if row is None:
            break
        found.append(row)
    return found or None


def _check_capacity(session: Session, org_id: str, investigation_id: str, adding: int) -> None:
    existing = sources_repo.count_sources(session, org_id, investigation_id)
    limit = settings.max_sources_per_investigation
    if existing + adding > limit:
        raise ValidationError(
            f"An investigation can have at most {limit} sources "
            f"({existing} present, {adding} submitted)",
            code="source_limit_exceeded",
        )


def _audit_added(session: Session, ctx: RequestContext, investigation_id: str, rows: list[Source]) -> None:
    audit_repo.record_event(
        session,
        ctx.org_id,
        event_type="sources.added",
        actor_user_id=ctx.user.id,
        entity_type="investigation",
        entity_id=investigation_id,
        details={"source_ids": [r.id for r in rows], "source_type": rows[0].source_type},
    )


# ---------------------------------------------------------------- URLs
def add_urls(
    session: Session,
    ctx: RequestContext,
    investigation_id: str,
    urls: list[str],
    *,
    idempotency_key: str | None = None,
) -> list[schemas.Source]:
    require_investigation(session, ctx.org_id, investigation_id)
    key = check_idempotency_key(idempotency_key)

    cleaned: list[str] = []
    for index, raw in enumerate(urls, start=1):
        try:
            cleaned.append(validate_url(raw, resolver=_placeholder_resolver).url)
        except IngestionError as exc:
            raise ValidationError(
                f"URL #{index} rejected: {public_error_message(exc.code, exc.message)}",
                code=exc.code,
            ) from exc

    if key is not None:
        replay = _replayed_sources(session, ctx.org_id, investigation_id, key)
        if replay is not None:
            if [r.submitted_url for r in replay] != cleaned:
                raise ConflictError(
                    "Idempotency-Key was already used with a different request",
                    code="idempotency_conflict",
                )
            return presenters.sources(session, ctx.org_id, replay)

    if len(set(cleaned)) != len(cleaned):
        raise ConflictError("The same URL was submitted more than once", code="duplicate_source")
    existing_urls = {
        s.submitted_url
        for s in sources_repo.list_sources(session, ctx.org_id, investigation_id)
        if s.submitted_url
    }
    if existing_urls.intersection(cleaned):
        raise ConflictError("This URL is already a source of the investigation", code="duplicate_source")
    _check_capacity(session, ctx.org_id, investigation_id, len(cleaned))

    rows = [
        sources_repo.create_source(
            session,
            ctx.org_id,
            investigation_id,
            source_type=SourceType.URL,
            submitted_url=url,
            idempotency_key=f"{key}:{i}" if key is not None else None,
        )
        for i, url in enumerate(cleaned)
    ]
    _audit_added(session, ctx, investigation_id, rows)
    session.commit()
    return presenters.sources(session, ctx.org_id, rows)


# ---------------------------------------------------------------- PDF uploads
def _safe_filename(name: str | None) -> str:
    base = re.split(r"[\\/]", name or "")[-1]
    base = _CONTROL.sub("", base).strip()
    return base[:255] or "upload.pdf"


def _read_bounded(stream: BinaryIO, limit: int) -> bytes:
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise PayloadTooLargeError(f"File exceeds the upload limit of {limit} bytes")
    return data


def _validated_pdf(file: IncomingFile, index: int) -> tuple[str, bytes]:
    filename = _safe_filename(file.filename)
    if not filename.lower().endswith(".pdf"):
        raise UnsupportedMediaTypeError(f"File #{index}: only .pdf files are accepted")
    mime = (file.content_type or "").split(";", 1)[0].strip().lower()
    if mime not in PDF_MIME_TYPES:
        raise UnsupportedMediaTypeError(
            f"File #{index}: content type must be application/pdf"
        )
    data = _read_bounded(file.stream, settings.max_upload_bytes)
    if not data:
        raise ValidationError(f"File #{index} is empty", code="bad_pdf")
    try:
        validate_pdf_bytes(data, max_bytes=settings.max_upload_bytes)
    except ExtractionError as exc:
        if exc.code == "too_large":
            raise PayloadTooLargeError(f"File #{index}: {exc.message}") from exc
        raise ValidationError(f"File #{index}: {exc.message}", code=exc.code) from exc
    return filename, data


def add_pdfs(
    session: Session,
    ctx: RequestContext,
    investigation_id: str,
    files: list[IncomingFile],
    *,
    idempotency_key: str | None = None,
) -> list[schemas.Source]:
    require_investigation(session, ctx.org_id, investigation_id)
    key = check_idempotency_key(idempotency_key)
    if not files:
        raise ValidationError("At least one PDF file is required", code="validation_error")
    if len(files) > settings.max_sources_per_investigation:
        raise ValidationError(
            f"At most {settings.max_sources_per_investigation} files per request",
            code="source_limit_exceeded",
        )

    validated = [_validated_pdf(f, i) for i, f in enumerate(files, start=1)]

    if key is not None:
        replay = _replayed_sources(session, ctx.org_id, investigation_id, key)
        if replay is not None:
            if [r.filename for r in replay] != [name for name, _ in validated]:
                raise ConflictError(
                    "Idempotency-Key was already used with a different request",
                    code="idempotency_conflict",
                )
            return presenters.sources(session, ctx.org_id, replay)

    _check_capacity(session, ctx.org_id, investigation_id, len(validated))

    written: list[str] = []
    try:
        rows = []
        for i, (filename, data) in enumerate(validated):
            storage_key = storage.upload_key(ctx.org_id)
            storage.write_bytes(storage_key, data)
            written.append(storage_key)
            rows.append(
                sources_repo.create_source(
                    session,
                    ctx.org_id,
                    investigation_id,
                    source_type=SourceType.PDF,
                    filename=filename,
                    storage_key=storage_key,
                    idempotency_key=f"{key}:{i}" if key is not None else None,
                )
            )
        _audit_added(session, ctx, investigation_id, rows)
        session.commit()
    except BaseException:
        session.rollback()
        for storage_key in written:
            storage.delete_key(storage_key)
        raise
    return presenters.sources(session, ctx.org_id, rows)
