# RealityGap AI — REST API v1 (contract for backend integration + frontend)

Base: `http://localhost:8000/api/v1`. JSON. Every response has header `X-Request-ID`.
Errors: `{"error": {"code": "not_found", "message": "...", "request_id": "..."}}` with proper HTTP status.
Inaccessible/other-tenant IDs → 404. Lists: `?limit=20&offset=0` → `{"items": [...], "total": n, "limit": 20, "offset": 0}`.
Timestamps: ISO-8601 UTC (`2026-11-26T10:00:00Z`). IDs: UUID strings.
Optional header `Idempotency-Key` on POST sources/files/run.

| Method | Path | Body / Notes | Response |
|---|---|---|---|
| GET | /health | — | `{"status":"ok","version":"0.1.0"}` |
| GET | /organizations/current | — | `{"organization":{"id","name","slug"},"role":"owner"}` |
| POST | /organizations | `{"name"}` | 201 Organization |
| POST | /investigations | `{"title","topic","description?"}` | 201 Investigation |
| GET | /investigations | list | page of Investigation |
| GET | /investigations/{id} | — | InvestigationDetail |
| POST | /investigations/{id}/sources | `{"urls":["https://..."]}` (1–5 total sources per investigation) | 201 `{"items":[Source]}` |
| POST | /investigations/{id}/files | multipart `files` (PDF only) | 201 `{"items":[Source]}` |
| POST | /investigations/{id}/run | — (needs ≥2 sources) | 202 `{"job_id","status":"queued"}` |
| GET | /jobs/{job_id} | — | Job |
| GET | /investigations/{id}/claims | list | page of Claim |
| GET | /investigations/{id}/findings | `?finding_type=` | page of Finding |
| GET | /findings/{id} | — | FindingDetail |
| GET | /investigations/{id}/report | — | Report (also downloadable JSON) |
| POST | /findings/{id}/review | `{"action":"confirm_context"|"false_match"|"note","note?"}` | 201 Review |

## Shapes
```ts
Investigation = { id, title, topic, description: string|null, status: "draft"|"queued"|"processing"|"completed"|"partial"|"failed",
                  created_at, source_count: number, finding_counts: Record<Classification, number> }
InvestigationDetail = Investigation & { sources: Source[], latest_job: Job|null }
Source = { id, source_type: "url"|"pdf", submitted_url: string|null, filename: string|null, canonical_url: string|null,
           title: string|null, publisher: string|null, published_at: string|null, status: "pending"|"fetching"|"extracted"|"failed",
           error_code: string|null, error_message: string|null, retrieved_at: string|null, content_hash: string|null }
Job = { id, investigation_id, job_type: "run_investigation", status: "queued"|"running"|"succeeded"|"partial"|"failed",
        stage: "queued"|"fetching"|"extracting"|"claims"|"comparing"|"reporting"|"done", progress: number /*0-100*/,
        attempts, max_attempts, error_code: string|null, error_message: string|null, created_at, started_at, finished_at }
Evidence = { id, source_id, source_label: string, excerpt: string, page_number: number|null, section_title: string|null,
             url: string|null, retrieved_at: string|null }
Claim = { id, source_id, subject, attribute, value_original, value_normalized: number|string|boolean|null, unit: string|null,
          value_type, context: Record<string,string|null>, published_at: string|null, claim_text, extraction_status,
          normalization_status, extraction_confidence: number, evidence: Evidence[] }
Classification = "conflict"|"consistent"|"outdated_or_temporal_change"|"not_comparable"|"unverified"|"insufficient_evidence"
Finding = { id, investigation_id, finding_type: Classification, severity: "info"|"low"|"medium"|"high", summary, status: "open"|"reviewed"|"dismissed",
            attribute: string|null, subject: string|null, claim_ids: string[], created_at }
FindingDetail = Finding & { reason: string, comparison_inputs: object, limitations: string[],
            context_check: Record<string,"same"|"different"|"unknown">, claims: Claim[], reviews: Review[] }
Review = { id, finding_id, action, note: string|null, created_at, actor: string }
Report = { investigation: InvestigationDetail, generated_at, summary: { total_claims, by_classification: Record<Classification,number> },
           findings: FindingDetail[], sources: Source[], limitations: string[], disclaimer: string }
```
Neutral wording only: UI must never label a claim "FALSE"/"TRUE".
