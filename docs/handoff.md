# Handoff notes from parallel phases (deviations from contracts.md)

## Foundation (Phase 0–1) — 42 tests pass
- Repos only `flush()`; services commit (exception: `jobs.claim_next` commits). Import style: `from app.repositories import jobs as jobs_repo`.
- Every tenant read/update takes `org_id` as 2nd arg; cross-org id → None; child under foreign parent → `NotFoundError`.
- Core: `settings`, `get_session`, `create_db_engine(url)`, `create_session_factory(engine)`, `ensure_local_dev_context(session)->(org,user)`,
  `get_request_context()->RequestContext(user, organization, role)` (`.org_id`), `require_role(*roles)`, `require_min_role(role)`,
  errors `AppError/NotFoundError/ConflictError/ForbiddenError…` (`app/core/errors.py`) → error envelope in main.py.
- Jobs: `enqueue(session, org_id, *, investigation_id, job_type, idempotency_key, max_attempts, payload, now)->(job, created)`, `claim_next(session, now, *, job_types)`,
  `update_progress(session, org_id, job_id, *, stage, progress)`, `mark_succeeded/mark_partial/mark_failed(..., error_code, error_message, retryable, backoff_seconds)`,
  `requeue_stale(session, older_than, *, now)`, `active_job_for_investigation`, `latest_job_for_investigation`. Extra columns: jobs.available_at, jobs.payload.
- Sources: `get_or_create_snapshot(...)->(snap, created)`, `add_chunks(session, org_id, snapshot_id, chunks)`, `latest_snapshots`, `source_counts`.
- Claims/findings: `claims.create_claim`, `claims.add_evidence`, `findings.create_finding(claim_ids=[...])`, `claim_ids_for_findings`, `count_findings_by_type`, `clear_analysis` (re-run), list/review helpers.
- Dev auth: `X-RG-User` honoured only when dev_auth_enabled; otherwise 401; unknown user 401. storage_dir default `<repo>/storage`.
- `app/api/v1/router.py` exists with empty `api_router` + `/health`.

## Ingestion (Phase 2) — 198 tests pass
- Shared dataclasses in `app/ingestion/document.py`. DNS failure → `FetchError("network_error")`.
- `fetch_url(..., respect_robots=True, robots_fetch=None, clock=None)`; `FetchResult.warnings` added; `redirect_chain` = hops that redirected (excludes final).
- `extract_html(body, *, url=None, encoding=None)`; `extract_pdf(data, *, max_pages=500)`.
- Chunker packs adjacent small blocks of same page+section into one chunk.
- DNS pinning: connects to validated IP with original Host + SNI; trust_env=False.

## Frontend (Phase 7) — lint/tsc/build pass
- Uses list limits 20 (investigations) / 50 (claims, findings) → backend should allow limit up to 100.
- Sends no `X-RG-User` / `Idempotency-Key` headers (avoids CORS preflight) → backend dev-auth default user must apply.
- Expects `Finding.investigation_id` (added to api.md).

## Engine (Phases 3–5) — 143 tests, golden 32/32
- Frozen dataclasses with `to_dict()`. `analyze(chunks, *, topic, config=EngineConfig(), extractor=None) -> AnalysisResult`.
- Extra field `ClaimCandidate.normalization_details: dict` (interval bounds, qualifier, date precision, original unit) → store in claims.context/locator JSON or a details JSON.
- insufficient_evidence finding may have EMPTY claim_ids (source produced no claims) → finding_claims link must allow zero claims.
- Known limits: no cross-sentence coreference, fixed geography list, keyword hedging, fiscal years unmapped.

## Round 2 (2026-11-28) — 568 passed, 1 skipped (opt-in Postgres); golden 41/41; Playwright 8/8
- Engine: cross-sentence coreference, active-voice objects, determiner stripping, states/cities geography, fiscal years; new attribute units_sold.
- Ingestion: trafilatura primary HTML extractor (BS4 fallback), column-aware PDF reordering, PDF edge-case tests.
- API: RequestSizeLimitMiddleware (RG_MAX_REQUEST_BYTES), generic unsafe_url messages, Postgres tests via pixeltable-pgserver (RG_TEST_POSTGRES=1).
- Open: httpx2 migration (install was blocked by permission check), antecedent with 2 entities, fiscal-year table headers.
