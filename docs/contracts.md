# RealityGap AI — Internal module contracts (source of truth for parallel work)

Repo root: `d:\RealityGap`. Backend package: `backend/app`. Venv: `backend/.venv` (Windows: `backend\.venv\Scripts\python`).
Run tests from `backend/`: `.venv/Scripts/python -m pytest`. Python 3.14 installed; code must stay compatible with 3.12+.

Global rules (from blueprint): evidence first; never invent dates/units/excerpts; no truth verdicts; no paid APIs;
no LangChain/Redis/Celery/vector DB; UTC internally; thin routes → services → repositories; typed interfaces;
no swallowed exceptions; no fake success responses. All tests offline (no live network).

## Ownership (each agent edits ONLY its area; do not touch others)
| Area | Paths |
|---|---|
| Foundation | `app/core/*`, `app/models/*`, `app/repositories/*`, `app/main.py`, `alembic/`, `alembic.ini`, `tests/foundation/` |
| Ingestion | `app/ingestion/*`, `tests/ingestion/`, `tests/fixtures/ingestion/` |
| Engine | `app/engine/*`, `tests/engine/`, `tests/fixtures/golden/` |
| Integration (later) | `app/services/*`, `app/api/*`, `app/schemas/*`, `app/workers/*`, `tests/api/` |
| Frontend | `frontend/*` |
`pyproject.toml` is shared: if you need a new dependency, report it in your final message — do not edit it.

## 1. Ingestion (pure, no DB) — `app/ingestion`
```python
# errors.py
class IngestionError(Exception): code: str; message: str   # code e.g. "unsafe_url","fetch_timeout","too_large","bad_pdf","encrypted_pdf","no_text"
class UnsafeURLError(IngestionError): ...
class FetchError(IngestionError): ...
class ExtractionError(IngestionError): ...

# url_validator.py
def validate_url(url: str, *, resolver: Callable[[str], list[str]] | None = None) -> ValidatedURL
#   ValidatedURL(url: str, host: str, port: int, resolved_ips: list[str])  — raises UnsafeURLError

# fetcher.py
def fetch_url(url: str, *, limits: FetchLimits = FetchLimits(), resolver=None, transport=None) -> FetchResult
#   FetchLimits(max_bytes=5_000_000, connect_timeout=5, read_timeout=10, total_timeout=20, max_redirects=5)
#   FetchResult(submitted_url, final_url, http_status, content_type, body: bytes, retrieved_at: datetime(UTC), redirect_chain: list[str])
#   `transport` = optional httpx transport for tests (httpx.MockTransport).

# html_extractor.py / pdf_extractor.py
def extract_html(body: bytes, *, url: str | None = None) -> ExtractedDocument
def validate_pdf_bytes(data: bytes, *, max_bytes: int = 20_000_000) -> None      # %PDF- signature + size
def extract_pdf(data: bytes) -> ExtractedDocument
#   ExtractedDocument(title: str|None, publisher: str|None, published_at: str|None (ISO date, only if present in source),
#                     blocks: list[TextBlock], warnings: list[str])
#   TextBlock(text: str, page_number: int|None, section_title: str|None)

# chunker.py
def chunk_document(doc: ExtractedDocument, *, max_chars: int = 1500) -> list[Chunk]
#   Chunk(chunk_index: int, text: str, page_number: int|None, section_title: str|None)
def content_hash(doc_or_text) -> str   # SHA-256 hex of whitespace-normalized full text
```
All are frozen dataclasses (or Pydantic models) exported from `app/ingestion/__init__.py`.

## 2. Engine (pure, no DB, deterministic) — `app/engine`
```python
# types.py
ChunkInput(chunk_id: str, source_id: str, snapshot_id: str, text: str, page_number: int|None,
           section_title: str|None, source_published_at: str|None, source_label: str)
ClaimCandidate(temp_id: str, subject: str, attribute: str, value_original: str,
               value_normalized: float|str|bool|None, unit: str|None, value_type: "number"|"date"|"boolean"|"text",
               valid_from: str|None, valid_to: str|None, published_at: str|None,
               context: dict[str, str|None]   # keys: geography, version, condition, period, method, measure_basis
               claim_text: str, evidence_excerpt: str, chunk_id: str, source_id: str, snapshot_id: str,
               page_number: int|None, extraction_method: str, extraction_confidence: float,
               extraction_status: "extracted"|"needs_review"|"unsupported", normalization_status: "normalized"|"raw"|"needs_review")
ComparisonResult(claim_a: str, claim_b: str, match_status: "matched"|"not_comparable"|"needs_review", match_reason: str,
                 context_check: dict[str, "same"|"different"|"unknown"])
FindingResult(finding_type: Classification, severity: "info"|"low"|"medium"|"high", summary: str, claim_ids: list[str],
              reason: str, comparison_inputs: dict, limitations: list[str], context_check: dict)
Classification = "conflict"|"consistent"|"outdated_or_temporal_change"|"not_comparable"|"unverified"|"insufficient_evidence"
AnalysisResult(claims: list[ClaimCandidate], comparisons: list[ComparisonResult], findings: list[FindingResult])

# pipeline.py
def analyze(chunks: list[ChunkInput], *, topic: str, config: EngineConfig = EngineConfig()) -> AnalysisResult
# Also: claim_extractor.extract_claims, normalization.normalize_value / normalize_date, matching.match_claims, conflict.classify
# extractor.py defines `class ClaimExtractor(Protocol)` so a future LLM adapter can plug in (do NOT implement one).
```
`claim_ids` / `claim_a` / `claim_b` reference `ClaimCandidate.temp_id`; integration maps them to DB UUIDs.

## 3. Database (Foundation) — tables per blueprint §6
organizations, users, memberships(role: owner|admin|analyst|viewer), investigations, sources, source_snapshots,
source_chunks, claims, evidence, claim_comparisons, findings (+ finding_claims link table), jobs, audit_events, finding_reviews.
UUID string PKs (36-char), UTC tz-aware timestamps, FK indexes, unique (organization_id,user_id) membership,
unique (source_id, content_hash) snapshot. JSON columns via SQLAlchemy `JSON` (portable to PostgreSQL).
Repositories take `org_id` explicitly on every tenant-private query; lookups of another org's id return None.
`app/core/database.py` exposes `engine`, `SessionLocal`, `get_session()` (FastAPI dependency), `Base`.
`app/core/config.py` exposes `settings` (pydantic-settings, env prefix `RG_`: database_url, storage_dir, max_upload_bytes, dev_auth_enabled).
`app/core/bootstrap.py`: `ensure_local_dev_context(session) -> (org, user)` idempotent "Local Organization"/"local@localhost".

## 4. Dev auth
Local mode: request header `X-RG-User: local@localhost` (or default when `RG_DEV_AUTH_ENABLED=true` and header absent).
Org resolved from membership, never from client-supplied organization_id.
