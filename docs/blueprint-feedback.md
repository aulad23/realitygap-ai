# Feedback on "RealityGap AI – Codex Implementation Blueprint" (v1.0, 26 Nov 2026)

## What the blueprint gets right
- Evidence-first rule ("a conflict is not a falsehood") and the 6 neutral classifications — implemented as-is; they hold up well in practice.
- Modular monolith + DB-backed job queue (no Redis/Celery) — sufficient for MVP; worker retry/requeue works.
- SSRF section is strong; phase-by-phase sequence with exit conditions made parallel work possible.

## Changes / additions recommended (based on research + building it)
1. **PyMuPDF licence (AGPL-3.0)** — **DONE.** Replaced by **pypdfium2** (Apache-2.0/BSD-3) in `app/ingestion/pdf_extractor.py::_read_pdf`; `pymupdf` is now a dev-only dependency used by tests to generate fixture PDFs and is never imported by app code.
2. **HTML extraction** — consider **trafilatura** (Apache-2.0, extracts main text + date/author/site) over raw BeautifulSoup; keep BS4 as fallback.
3. **Missing from §8 security list**: decompression (gzip) bombs and stacked Content-Encoding — found and fixed in QA. Add to blueprint. Also add an upload request-size cap at the server/proxy level.
4. **Layout preservation is a correctness requirement, not a detail** — collapsing PDF line breaks glued headings onto sentences and turned the blueprint's own battery example into "not comparable". Fixed; the blueprint should require extractors to preserve line/heading structure.
5. **PDF CreationDate ≠ publication date** — **DONE.** It is no longer used as `published_at` (PDFs now yield `published_at=None`); extraction adds a warning "PDF creation date (YYYY-MM-DD) is not treated as a publication date". A dedicated `document_created_at` field remains an optional future addition.
6. **Golden dataset** — 20 cases is a minimum; 32 were built. Add real-world-style messy fixtures (multi-column PDFs, tables, cookie banners) before beta.
7. **Stack versions (Nov 2026)**: FastAPI 0.165, Pydantic 2.14, SQLAlchemy 2.1, Next.js 16 (Turbopack default, `next lint` removed, async params), Tailwind 4 (CSS-first), Python 3.14 OK. Starlette deprecates httpx in TestClient → plan move to `httpx2`.
8. **Future LLM adapter** — keep numeric/date comparison rule-based; use small local models only for claim extraction/matching (e.g. NLI cross-encoders, ~3B extractors via Ollama) behind the existing `ClaimExtractor` protocol, measured against the golden set.
9. **Schedule** — the 4–8 week estimate is realistic for a solo dev; the hardest risk is indeed extraction coverage (known gaps: cross-sentence pronouns, active-voice objects, city/state geography, fiscal years).

## Multi-column / table PDF test (2026-11-28)
- pypdfium2 reads two-column layouts in column order (no line interleaving); table rows arrive as "Key Value" lines and are extracted.
- Fixed: passive date sentences ("The Model Y was released on …") were attributed to the topic entity → false release-date conflicts (also "Model X Pro" → "Model X"). Cause: IGNORECASE let the object group capture "on".
- Fixed: bare "in" now parsed as inches only at end of a value ("Screen size 6.1 in").
- Still untested: real-world scanned/rotated PDFs, tables with merged cells, footnotes, and three+ column layouts.
