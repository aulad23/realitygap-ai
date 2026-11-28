# RealityGap AI

Evidence-first comparison of what different sources say about the same topic. You give it 2–5
sources (web pages or PDFs) for a topic such as "Acme Model X". It extracts concrete claims,
for example battery capacity, weight or release date, keeps the exact excerpt each claim came
from, and compares claims across sources. Each comparison is classified as `conflict`,
`consistent`, `outdated_or_temporal_change`, `not_comparable`, `unverified` or
`insufficient_evidence`.

Findings are discrepancies between sources that need human review. They are not truth
verdicts. The tool never labels a claim "true" or "false".

## Project status

**Active development. Working local MVP.** All blueprint phases (0–8) are implemented and running
locally. Validation with real-world sources is in progress.

| Check | Result |
|---|---|
| Backend tests (pytest) | 568 passed (+ opt-in PostgreSQL suite, 14/14 on PostgreSQL 16) |
| Golden dataset (hand-labelled cases) | 41/41 |
| Browser end-to-end (Playwright) | 8/8 |
| Lint / typecheck (ruff, ESLint, tsc) | clean |

Next steps: test with real-world PDFs and URLs, then real authentication with multi-user
organizations, then hosted deployment. Design notes and feedback are in
[docs/blueprint-feedback.md](docs/blueprint-feedback.md).

It is a local-first MVP. It uses no paid APIs or LLMs, and the claim engine is rule-based and
deterministic. There is no Redis, Celery or vector database: SQLite (or PostgreSQL) holds the
data and also acts as the job queue.

## Layout

| Path | What |
|---|---|
| `backend/app/api/v1` | FastAPI routers (thin) |
| `backend/app/services` | Business logic, transactions, presenters |
| `backend/app/repositories` | Tenant-scoped data access |
| `backend/app/ingestion` | SSRF-safe fetching, HTML/PDF extraction, chunking |
| `backend/app/engine` | Deterministic claim extraction, matching, classification |
| `backend/app/workers` | DB-polling job worker |
| `frontend/` | Next.js UI |
| `docs/api.md` | REST contract · `docs/architecture.md` overview |
| `storage/` | Uploaded PDFs and raw snapshots (outside any web root) |

## Prerequisites (Windows)

- Python 3.12+ (the `py` launcher). Tested with 3.14.
- Node.js 20+ and npm.

## Backend setup

```powershell
cd d:\RealityGap\backend
py -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy ..\.env.example .env          # optional; defaults work without it
.venv\Scripts\python -m alembic upgrade head
```

## Run (three terminals)

```powershell
# 1) API on http://localhost:8000 (docs at /docs)
cd d:\RealityGap\backend
.venv\Scripts\python -m uvicorn app.main:app --reload

# 2) Worker: processes queued investigation runs
cd d:\RealityGap\backend
.venv\Scripts\python -m app.workers.runner              # Ctrl+C to stop
#   options: --once (process at most one job, then exit), --interval 2 (idle poll seconds)

# 3) Frontend on http://localhost:3000
cd d:\RealityGap\frontend
npm install
npm run dev
```

If you activate the venv with `.venv\Scripts\activate`, you can type `py -m app.workers.runner`
and `uvicorn app.main:app --reload` directly.

## Worker behaviour

- On start, the worker re-queues jobs that a crashed worker left `running`.
- Each source is fetched or loaded, extracted, hashed and stored as an immutable snapshot. If
  one source fails, the failure is recorded on that source and the other sources continue.
- Transient errors (network errors, timeouts, HTTP 5xx/429) re-queue the job with exponential
  backoff, up to `RG_JOB_MAX_ATTEMPTS` attempts.
- The job ends as `succeeded`, `partial` (some sources failed) or `failed`.
- The first Ctrl+C lets the current job finish. A second Ctrl+C aborts and re-queues the job.

## Environment variables

Settings are read from the environment or from `backend/.env`, with the prefix `RG_`.

| Variable | Default | Meaning |
|---|---|---|
| `RG_DATABASE_URL` | `sqlite:///./realitygap.db` | SQLAlchemy URL (relative to `backend/`) |
| `RG_STORAGE_DIR` | `<repo>/storage` | Uploads (`uploads/<org>/<uuid>.pdf`) and raw snapshots |
| `RG_MAX_UPLOAD_BYTES` | `20971520` | Max size per PDF upload |
| `RG_MAX_SOURCES_PER_INVESTIGATION` | `5` | Source limit |
| `RG_UPLOAD_OVERHEAD_BYTES` | `65536` | Multipart overhead allowed on top of `RG_MAX_UPLOAD_BYTES x RG_MAX_SOURCES_PER_INVESTIGATION` for the `POST /investigations/{id}/files` request body |
| `RG_MAX_REQUEST_BYTES` | `1048576` | Body cap for every other route (JSON). Oversized bodies get `413 too_large` from `Content-Length`, or while streaming when there is no `Content-Length` (chunked), before the body is spooled |
| `RG_DEV_AUTH_ENABLED` | `true` | Dev auth: `X-RG-User: <email>` header, default `local@localhost` |
| `RG_DEV_USER_EMAIL` | `local@localhost` | Default dev user |
| `RG_CORS_ORIGINS` | `["http://localhost:3000"]` | Allowed browser origins (JSON list) |
| `RG_JOB_MAX_ATTEMPTS` | `3` | Attempts per job |
| `RG_JOB_STALE_AFTER_SECONDS` | `600` | Heartbeat age after which a `running` job counts as crashed |
| `RG_LOG_LEVEL` | `INFO` | JSON logs, without document contents |
| `NEXT_PUBLIC_API_BASE` | `http://localhost:8000/api/v1` | Frontend → API base URL |

## Tests

```powershell
cd d:\RealityGap\backend
.venv\Scripts\python -m pytest                 # full suite (offline, no network)
.venv\Scripts\python -m pytest tests\api       # API + worker integration only

cd d:\RealityGap\frontend
npm run lint
npx tsc --noEmit
npm run build
```

### PostgreSQL compatibility check (opt-in, dev only)

The default suite runs on SQLite. `tests/foundation/test_postgres.py` runs `alembic upgrade head`
(and downgrade/upgrade), the model/migration drift check and the tenant-isolation tests against
PostgreSQL. It is skipped unless one of these is set:

```powershell
# a) throw-away embedded server (dev extra: psycopg + pixeltable-pgserver on Windows, pgserver elsewhere)
.venv\Scripts\python -m pip install -e ".[dev,pgtest]"
$env:RG_TEST_POSTGRES = "1"
.venv\Scripts\python -m pytest tests\foundation\test_postgres.py

# b) any real PostgreSQL server (its `public` schema is DROPPED before each test; use a scratch database)
.venv\Scripts\python -m pip install "psycopg[binary]"
$env:RG_TEST_POSTGRES_URL = "postgresql+psycopg://user:password@localhost:5432/realitygap_test"
.venv\Scripts\python -m pytest tests\foundation\test_postgres.py
```

Verified with the embedded PostgreSQL 16.15 on Windows (Python 3.14): all 14 tests pass. The
embedded server is a test tool only; do not use it in production.

## Limitations

- **Claim extraction:** claims are extracted by rules. Unusual phrasing, claims that span
  sentences and coreference ("it", "the device") can be missed. Geography is detected from a
  fixed list, hedging from keywords, and fiscal years are not mapped to dates.
- **What is compared:** only explicitly stated values are compared, and a missing claim is not
  evidence against it. Dates are never inferred.
- **Rendering:** JavaScript is not executed, so pages that render content client-side yield
  little text. Scanned PDFs without a text layer have no extractable text (there is no OCR).
  PDF text is extracted with pypdfium2 (Apache-2.0/BSD-3, SaaS-safe; PyMuPDF/AGPL was removed from
  runtime and is test-only). A PDF's creation date is never used as its publication date.
  PDF layout is heuristic: text columns are re-ordered column by column only when clear columns
  are detected, table cells are not reconstructed (rows come out space-joined), tables with long
  sentence cells may be mistaken for columns, rotated pages keep pdfium's order, text clipped
  outside the page box is skipped, and image-only pages in an otherwise textual PDF only produce a
  warning. HTML main content is extracted with trafilatura (Apache-2.0) with a BeautifulSoup
  fallback; unusual page layouts can still lose or keep boilerplate.
- **Source handling:** at most 5 sources per investigation. robots.txt is respected. URLs that
  are unsafe from their syntax alone (non-http(s) scheme, credentials, literal private or
  loopback IPs, blocked host names) are rejected with 422 when submitted. Hostnames are checked
  by DNS when fetched. A name that resolves to a private address becomes a per-source failure
  with `error_code = unsafe_url`.
- **Authentication:** dev auth only, with no passwords or sessions. Do not expose the API
  publicly.
- **Concurrent runs:** two concurrent run requests without an `Idempotency-Key` can, in rare
  races, queue two jobs. One worker process is recommended for SQLite.
