"""Job handlers executed by the worker (``app.workers.runner``).

``run_investigation`` pipeline
------------------------------
1. **Ingest every source** (stage ``fetching`` / ``extracting``): URL sources are fetched with
   the SSRF-hardened ``fetch_url`` (DNS + IP checks happen here), uploaded PDFs are loaded from
   local storage. The document is extracted, hashed (``content_hash``) and stored as an immutable
   snapshot (``get_or_create_snapshot`` - identical content re-uses the existing snapshot, old
   snapshots are never modified) with its chunks. A failure is recorded *on the source*
   (``status='failed'`` + ``error_code``/``error_message``) and the other sources continue.
2. **Retry**: if any source hit a transient error (network, timeout, HTTP 5xx/429) and the job
   still has attempts left, the job is re-queued with exponential backoff (``mark_failed(...,
   retryable=True)``). On the last attempt the run continues with whatever succeeded.
3. **Analyse** (stages ``claims`` -> ``comparing``): chunks of the current snapshot of every
   successfully extracted source go through ``app.engine.analyze``. Previous analysis results are
   cleared, then claims, evidence (the engine's exact excerpt + chunk/page/offset linkage),
   comparisons and findings are stored with engine temp ids mapped to database UUIDs.
4. **Finish** (stage ``reporting`` -> ``done``): job ``succeeded`` (all sources ok), ``partial``
   (some failed, at least one ok) or ``failed`` (none ok / unexpected error); the investigation
   status mirrors it (``completed`` / ``partial`` / ``failed``).

Logs carry ids and error codes only - never document text.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.core.sanitize import public_error_message
from app.core.time import utcnow
from app.engine import ChunkInput, analyze
from app.ingestion import (
    ExtractedDocument,
    ExtractionError,
    FetchError,
    FetchResult,
    IngestionError,
    TextBlock,
    chunk_document,
    content_hash,
    extract_html,
    extract_pdf,
    fetch_url,
    validate_pdf_bytes,
)
from app.models import (
    Investigation,
    InvestigationStatus,
    Job,
    JobStage,
    JobStatus,
    JobType,
    Source,
    SourceChunk,
    SourceStatus,
    SourceType,
)
from app.repositories import claims as claims_repo
from app.repositories import findings as findings_repo
from app.repositories import investigations as inv_repo
from app.repositories import jobs as jobs_repo
from app.repositories import sources as sources_repo
from app.services import storage
from app.services.presenters import source_label

logger = get_logger(__name__)

Fetcher = Callable[[str], FetchResult]

#: Ingestion error codes worth retrying (transient conditions).
RETRYABLE_ERROR_CODES = frozenset({"network_error", "fetch_timeout"})
_MAX_SOURCE_ERROR_MESSAGE = 500
_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})


def default_fetcher(url: str) -> FetchResult:
    return fetch_url(url)


@dataclass
class HandlerDeps:
    """Injectable collaborators (tests pass a fake fetcher / clock)."""

    fetcher: Fetcher = default_fetcher
    clock: Callable[[], datetime] = utcnow
    base_backoff_seconds: float = 30.0
    max_backoff_seconds: float = 600.0

    def backoff_for(self, attempt: int) -> float:
        return min(self.max_backoff_seconds, self.base_backoff_seconds * 2 ** max(0, attempt - 1))


@dataclass
class SourceOutcome:
    source_id: str
    ok: bool
    error_code: str | None = None
    retryable: bool = False


@dataclass
class _Loaded:
    document: ExtractedDocument
    raw: bytes | None
    raw_extension: str | None
    retrieved_at: datetime
    http_status: int | None = None
    final_url: str | None = None
    content_type: str | None = None
    warnings: list[str] = field(default_factory=list)


def is_retryable(exc: IngestionError) -> bool:
    if exc.code in RETRYABLE_ERROR_CODES:
        return True
    if isinstance(exc, FetchError) and exc.code == "http_error" and exc.http_status is not None:
        return exc.http_status >= 500 or exc.http_status == 429
    return False


# ---------------------------------------------------------------- ingestion of one source
def _plain_text_document(body: bytes) -> ExtractedDocument:
    text = body.decode("utf-8", errors="replace")
    paragraphs = [" ".join(p.split()) for p in text.replace("\r\n", "\n").split("\n\n")]
    blocks = [TextBlock(text=p) for p in paragraphs if p]
    if not blocks:
        raise ExtractionError("no_text", "the document is empty")
    return ExtractedDocument(title=None, publisher=None, published_at=None, blocks=blocks)


def _load_url_source(
    session: Session, job: Job, source: Source, deps: HandlerDeps
) -> _Loaded:
    result = deps.fetcher(source.submitted_url or "")
    jobs_repo.update_progress(
        session, job.organization_id, job.id, stage=JobStage.EXTRACTING, progress=job.progress
    )
    session.commit()
    ctype = (result.content_type or "").lower()
    if ctype == "application/pdf":
        validate_pdf_bytes(result.body, max_bytes=settings.max_upload_bytes)
        doc, ext = extract_pdf(result.body), "pdf"
    elif ctype in _HTML_TYPES:
        doc, ext = extract_html(result.body, url=result.final_url), "html"
    elif ctype == "text/plain":
        doc, ext = _plain_text_document(result.body), "txt"
    else:
        raise FetchError("unsupported_content_type", f"content type {ctype or 'missing'!r} is not supported")
    return _Loaded(
        document=doc,
        raw=result.body,
        raw_extension=ext,
        retrieved_at=result.retrieved_at,
        http_status=result.http_status,
        final_url=result.final_url,
        content_type=ctype,
        warnings=list(result.warnings) + list(doc.warnings),
    )


def _load_pdf_source(session: Session, job: Job, source: Source) -> _Loaded:
    jobs_repo.update_progress(
        session, job.organization_id, job.id, stage=JobStage.EXTRACTING, progress=job.progress
    )
    session.commit()
    if not source.storage_key:
        raise ExtractionError("file_unavailable", "uploaded file is missing")
    try:
        data = storage.read_bytes(source.storage_key)
    except (OSError, ValueError) as exc:
        raise ExtractionError("file_unavailable", "uploaded file could not be read") from exc
    validate_pdf_bytes(data, max_bytes=settings.max_upload_bytes)
    doc = extract_pdf(data)
    return _Loaded(
        document=doc,
        raw=None,  # the upload itself is the raw copy (storage_key)
        raw_extension=None,
        retrieved_at=source.created_at,  # time the file was received
        content_type="application/pdf",
        warnings=list(doc.warnings),
    )


def _record_source_failure(
    session: Session, org_id: str, source_id: str, code: str, message: str
) -> None:
    sources_repo.update_source(
        session,
        org_id,
        source_id,
        status=SourceStatus.FAILED,
        error_code=code[:64],
        error_message=public_error_message(code, message)[:_MAX_SOURCE_ERROR_MESSAGE],
    )
    session.commit()


def ingest_source(session: Session, job: Job, source: Source, deps: HandlerDeps) -> SourceOutcome:
    """Fetch/load, extract, snapshot and chunk one source. Never raises for ingestion problems:
    they are recorded on the source and returned as a failed outcome."""
    org_id = job.organization_id
    source_id = source.id
    sources_repo.update_source(
        session, org_id, source_id, status=SourceStatus.FETCHING, error_code=None, error_message=None
    )
    session.commit()
    try:
        if source.source_type == SourceType.URL.value:
            loaded = _load_url_source(session, job, source, deps)
        else:
            loaded = _load_pdf_source(session, job, source)
        chunks = chunk_document(loaded.document)
        if not chunks:
            raise ExtractionError("no_text", "no extractable text found")
        digest = content_hash(loaded.document)

        raw_key = None
        if loaded.raw is not None and loaded.raw_extension is not None:
            raw_key = storage.snapshot_key(org_id, source_id, digest, loaded.raw_extension)
            if sources_repo.get_snapshot_by_hash(session, org_id, source_id, digest) is None:
                storage.write_bytes(raw_key, loaded.raw)
        elif source.storage_key:
            raw_key = source.storage_key
        snapshot, created = sources_repo.get_or_create_snapshot(
            session,
            org_id,
            source_id,
            content_hash=digest,
            retrieved_at=loaded.retrieved_at,
            http_status=loaded.http_status,
            final_url=loaded.final_url,
            content_type=loaded.content_type,
            raw_storage_key=raw_key,
            extraction_status="extracted",
            warnings=loaded.warnings,
        )
        sources_repo.add_chunks(session, org_id, snapshot.id, chunks)
        doc = loaded.document
        updates: dict[str, Any] = {
            "status": SourceStatus.EXTRACTED,
            "title": doc.title,
            "publisher": doc.publisher,
            "published_at": doc.published_at,
            "current_snapshot_id": snapshot.id,
            "retrieved_at": loaded.retrieved_at,
            "error_code": None,
            "error_message": None,
        }
        if loaded.final_url is not None:
            updates["canonical_url"] = loaded.final_url
        sources_repo.update_source(session, org_id, source_id, **updates)
        session.commit()
        logger.info(
            "source_extracted",
            extra={
                "job_id": job.id,
                "source_id": source_id,
                "snapshot_id": snapshot.id,
                "new_snapshot": created,
                "chunks": len(chunks),
            },
        )
        return SourceOutcome(source_id=source_id, ok=True)
    except IngestionError as exc:
        session.rollback()
        logger.warning(
            "source_failed",
            extra={"job_id": job.id, "source_id": source_id, "error_code": exc.code},
        )
        _record_source_failure(session, org_id, source_id, exc.code, exc.message)
        return SourceOutcome(
            source_id=source_id, ok=False, error_code=exc.code, retryable=is_retryable(exc)
        )
    except OperationalError:
        raise  # database trouble: handled (and retried) at job level
    except Exception as exc:
        # Unexpected extractor/storage bug for this one document: logged with traceback and
        # surfaced on the source, other sources still run.
        session.rollback()
        logger.exception(
            "source_failed_unexpectedly",
            extra={"job_id": job.id, "source_id": source_id, "error_type": type(exc).__name__},
        )
        _record_source_failure(
            session, org_id, source_id, "processing_error",
            f"Unexpected {type(exc).__name__} while processing the source",
        )
        return SourceOutcome(source_id=source_id, ok=False, error_code="processing_error")


# ---------------------------------------------------------------- analysis persistence
def _map_temp_ids(value: Any, mapping: dict[str, str]) -> Any:
    """Replace engine ``temp_id`` references inside comparison inputs with DB claim ids."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if key == "temp_id" and isinstance(item, str):
                out["claim_id"] = mapping.get(item)
            else:
                out[key] = _map_temp_ids(item, mapping)
        return out
    if isinstance(value, list):
        return [_map_temp_ids(v, mapping) for v in value]
    return value


def _chunk_inputs(
    session: Session, org_id: str, sources: list[Source]
) -> tuple[list[ChunkInput], dict[str, SourceChunk]]:
    inputs: list[ChunkInput] = []
    rows: dict[str, SourceChunk] = {}
    for src in sources:
        label = source_label(src)
        for chunk in sources_repo.list_chunks(session, org_id, src.current_snapshot_id or ""):
            rows[chunk.id] = chunk
            inputs.append(
                ChunkInput(
                    chunk_id=chunk.id,
                    source_id=src.id,
                    snapshot_id=chunk.snapshot_id,
                    text=chunk.text,
                    page_number=chunk.page_number,
                    section_title=chunk.section_title,
                    source_published_at=src.published_at,
                    source_label=label,
                )
            )
    return inputs, rows


def analyze_and_store(
    session: Session, job: Job, investigation: Investigation, sources: list[Source]
) -> dict[str, int]:
    """Run the engine over the sources' current snapshots and replace stored results."""
    org_id = job.organization_id
    inputs, chunk_rows = _chunk_inputs(session, org_id, sources)
    result = analyze(inputs, topic=investigation.topic)

    jobs_repo.update_progress(session, org_id, job.id, stage=JobStage.COMPARING, progress=75)
    findings_repo.clear_analysis(session, org_id, investigation.id)

    temp_to_db: dict[str, str] = {}
    skipped = 0
    for cand in result.claims:
        chunk = chunk_rows.get(cand.chunk_id)
        start = chunk.text.find(cand.evidence_excerpt) if chunk and cand.evidence_excerpt else -1
        if chunk is None or start < 0:
            # No exact excerpt in the stored chunk -> nothing to show as evidence; never invent one.
            skipped += 1
            continue
        claim = claims_repo.create_claim(
            session,
            org_id,
            investigation_id=investigation.id,
            source_id=cand.source_id,
            snapshot_id=cand.snapshot_id,
            chunk_id=cand.chunk_id,
            subject=cand.subject,
            attribute=cand.attribute,
            value_original=cand.value_original,
            value_normalized=cand.value_normalized,
            unit=cand.unit,
            value_type=cand.value_type,
            valid_from=cand.valid_from,
            valid_to=cand.valid_to,
            published_at=cand.published_at,
            context=dict(cand.context),
            claim_text=cand.claim_text,
            extraction_method=cand.extraction_method,
            extraction_confidence=cand.extraction_confidence,
            extraction_status=cand.extraction_status,
            normalization_status=cand.normalization_status,
        )
        temp_to_db[cand.temp_id] = claim.id
        claims_repo.add_evidence(
            session,
            org_id,
            claim_id=claim.id,
            source_id=cand.source_id,
            snapshot_id=cand.snapshot_id,
            chunk_id=cand.chunk_id,
            excerpt=cand.evidence_excerpt,
            page_number=cand.page_number if cand.page_number is not None else chunk.page_number,
            locator={
                "chunk_index": chunk.chunk_index,
                "section_title": chunk.section_title,
                "char_start": start,
                "char_end": start + len(cand.evidence_excerpt),
                "normalization_details": cand.normalization_details,
            },
        )

    comparisons = 0
    for comp in result.comparisons:
        a, b = temp_to_db.get(comp.claim_a), temp_to_db.get(comp.claim_b)
        if a is None or b is None:
            continue
        findings_repo.create_comparison(
            session,
            org_id,
            investigation_id=investigation.id,
            claim_a_id=a,
            claim_b_id=b,
            match_status=comp.match_status,
            match_reason=comp.match_reason,
            context_check=dict(comp.context_check),
        )
        comparisons += 1

    jobs_repo.update_progress(session, org_id, job.id, stage=JobStage.REPORTING, progress=90)
    claims_by_temp = {c.temp_id: c for c in result.claims}
    n_findings = 0
    for fr in result.findings:
        claim_ids = [temp_to_db[t] for t in fr.claim_ids if t in temp_to_db]
        if fr.claim_ids and not claim_ids:
            continue  # every referenced claim lacked verifiable evidence
        inputs = fr.comparison_inputs or {}
        first = claims_by_temp.get(fr.claim_ids[0]) if fr.claim_ids else None
        findings_repo.create_finding(
            session,
            org_id,
            investigation_id=investigation.id,
            finding_type=fr.finding_type,
            severity=fr.severity,
            summary=fr.summary,
            reason=fr.reason,
            claim_ids=claim_ids,
            comparison_inputs=_map_temp_ids(inputs, temp_to_db),
            limitations=list(fr.limitations),
            context_check=dict(fr.context_check),
            subject=inputs.get("subject") or (first.subject if first else None),
            attribute=inputs.get("attribute") or (first.attribute if first else None),
        )
        n_findings += 1
    return {
        "chunks": len(inputs),
        "claims": len(temp_to_db),
        "claims_without_evidence_skipped": skipped,
        "comparisons": comparisons,
        "findings": n_findings,
    }


# ---------------------------------------------------------------- the job
def _finish_failed(
    session: Session,
    job: Job,
    *,
    error_code: str,
    error_message: str,
    retryable: bool,
    deps: HandlerDeps,
) -> str:
    org_id = job.organization_id
    will_retry = retryable and job.attempts < job.max_attempts
    jobs_repo.mark_failed(
        session,
        org_id,
        job.id,
        error_code=error_code,
        error_message=error_message,
        retryable=will_retry,
        backoff_seconds=deps.backoff_for(job.attempts) if will_retry else 0,
        now=deps.clock(),
    )
    if job.investigation_id is not None:
        inv_repo.update_investigation_status(
            session,
            org_id,
            job.investigation_id,
            InvestigationStatus.QUEUED if will_retry else InvestigationStatus.FAILED,
        )
    session.commit()
    logger.warning(
        "job_retry_scheduled" if will_retry else "job_failed",
        extra={"job_id": job.id, "error_code": error_code, "attempts": job.attempts},
    )
    return JobStatus.QUEUED.value if will_retry else JobStatus.FAILED.value


def run_investigation(session: Session, job: Job, deps: HandlerDeps | None = None) -> str:
    """Execute a claimed ``run_investigation`` job. Returns the resulting job status."""
    deps = deps or HandlerDeps()
    org_id = job.organization_id
    job_id = job.id
    try:
        investigation = (
            inv_repo.get_investigation(session, org_id, job.investigation_id)
            if job.investigation_id
            else None
        )
        if investigation is None:
            return _finish_failed(
                session, job, error_code="investigation_not_found",
                error_message="The investigation no longer exists", retryable=False, deps=deps,
            )
        inv_repo.update_investigation_status(
            session, org_id, investigation.id, InvestigationStatus.PROCESSING
        )
        jobs_repo.update_progress(session, org_id, job_id, stage=JobStage.FETCHING, progress=5)
        session.commit()

        sources = sources_repo.list_sources(session, org_id, investigation.id)
        outcomes: list[SourceOutcome] = []
        for index, source in enumerate(sources):
            jobs_repo.update_progress(
                session, org_id, job_id, stage=JobStage.FETCHING,
                progress=5 + int(50 * index / max(1, len(sources))),
            )
            session.commit()
            outcomes.append(ingest_source(session, job, source, deps))

        ok = [o for o in outcomes if o.ok]
        failed = [o for o in outcomes if not o.ok]
        transient = [o for o in failed if o.retryable]
        if transient and job.attempts < job.max_attempts:
            return _finish_failed(
                session, job,
                error_code=transient[0].error_code or "network_error",
                error_message=f"{len(transient)} source(s) hit a transient error; the run will be retried",
                retryable=True, deps=deps,
            )
        if not ok:
            return _finish_failed(
                session, job, error_code="all_sources_failed",
                error_message=f"None of the {len(outcomes)} sources could be processed",
                retryable=False, deps=deps,
            )

        jobs_repo.update_progress(session, org_id, job_id, stage=JobStage.CLAIMS, progress=60)
        session.commit()
        ok_ids = {o.source_id for o in ok}
        extracted = [
            s for s in sources_repo.list_sources(session, org_id, investigation.id)
            if s.id in ok_ids and s.current_snapshot_id
        ]
        stats = analyze_and_store(session, job, investigation, extracted)

        now = deps.clock()
        if failed:
            jobs_repo.mark_partial(
                session, org_id, job_id,
                error_code="some_sources_failed",
                error_message=f"{len(failed)} of {len(outcomes)} sources could not be processed",
                now=now,
            )
            final_inv, final_job = InvestigationStatus.PARTIAL, JobStatus.PARTIAL
        else:
            jobs_repo.mark_succeeded(session, org_id, job_id, now=now)
            final_inv, final_job = InvestigationStatus.COMPLETED, JobStatus.SUCCEEDED
        inv_repo.update_investigation_status(session, org_id, investigation.id, final_inv)
        session.commit()
        logger.info(
            "job_finished",
            extra={"job_id": job_id, "status": final_job.value, "sources_ok": len(ok),
                   "sources_failed": len(failed), **stats},
        )
        return final_job.value
    except Exception as exc:
        session.rollback()
        logger.exception(
            "job_crashed", extra={"job_id": job_id, "error_type": type(exc).__name__}
        )
        job = jobs_repo.get_job(session, org_id, job_id) or job
        return _finish_failed(
            session, job,
            error_code="database_error" if isinstance(exc, OperationalError) else "internal_error",
            error_message=f"Unexpected {type(exc).__name__} during the run",
            retryable=isinstance(exc, OperationalError), deps=deps,
        )


Handler = Callable[[Session, Job, HandlerDeps | None], str]
HANDLERS: dict[str, Handler] = {JobType.RUN_INVESTIGATION.value: run_investigation}


def execute_job(session: Session, job: Job, deps: HandlerDeps | None = None) -> str:
    """Dispatch a claimed job to its handler."""
    handler = HANDLERS.get(job.job_type)
    if handler is None:
        return _finish_failed(
            session, job, error_code="unknown_job_type",
            error_message=f"No handler for job type {job.job_type!r}", retryable=False,
            deps=deps or HandlerDeps(),
        )
    return handler(session, job, deps)
