// Mirrors docs/api.md (REST API v1). Timestamps are ISO-8601 UTC strings. IDs are UUID strings.

export type Classification =
  | "conflict"
  | "consistent"
  | "outdated_or_temporal_change"
  | "not_comparable"
  | "unverified"
  | "insufficient_evidence";

export type InvestigationStatus =
  | "draft"
  | "queued"
  | "processing"
  | "completed"
  | "partial"
  | "failed";

export type SourceType = "url" | "pdf";
export type SourceStatus = "pending" | "fetching" | "extracted" | "failed";
export type JobStatus = "queued" | "running" | "succeeded" | "partial" | "failed";
export type JobStage =
  | "queued"
  | "fetching"
  | "extracting"
  | "claims"
  | "comparing"
  | "reporting"
  | "done";

export type Severity = "info" | "low" | "medium" | "high";
export type FindingStatus = "open" | "reviewed" | "dismissed";
export type ContextCheckValue = "same" | "different" | "unknown";
export type ReviewAction = "confirm_context" | "false_match" | "note";

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface ApiErrorBody {
  error: { code: string; message: string; request_id: string };
}

export interface Health {
  status: string;
  version: string;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
}

export interface CurrentOrganization {
  organization: Organization;
  role: string;
}

export interface Job {
  id: string;
  investigation_id: string;
  job_type: "run_investigation";
  status: JobStatus;
  stage: JobStage;
  /** 0-100 */
  progress: number;
  attempts: number;
  max_attempts: number;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface Source {
  id: string;
  source_type: SourceType;
  submitted_url: string | null;
  filename: string | null;
  canonical_url: string | null;
  title: string | null;
  publisher: string | null;
  published_at: string | null;
  status: SourceStatus;
  error_code: string | null;
  error_message: string | null;
  retrieved_at: string | null;
  content_hash: string | null;
}

export interface Investigation {
  id: string;
  title: string;
  topic: string;
  description: string | null;
  status: InvestigationStatus;
  created_at: string;
  source_count: number;
  finding_counts: Record<Classification, number>;
}

export interface InvestigationDetail extends Investigation {
  sources: Source[];
  latest_job: Job | null;
}

export interface Evidence {
  id: string;
  source_id: string;
  source_label: string;
  excerpt: string;
  page_number: number | null;
  section_title: string | null;
  url: string | null;
  retrieved_at: string | null;
}

export interface Claim {
  id: string;
  source_id: string;
  subject: string;
  attribute: string;
  value_original: string;
  value_normalized: number | string | boolean | null;
  unit: string | null;
  value_type: string;
  context: Record<string, string | null>;
  published_at: string | null;
  claim_text: string;
  extraction_status: string;
  normalization_status: string;
  extraction_confidence: number;
  evidence: Evidence[];
}

export interface Finding {
  id: string;
  investigation_id: string;
  finding_type: Classification;
  severity: Severity;
  summary: string;
  status: FindingStatus;
  attribute: string | null;
  subject: string | null;
  claim_ids: string[];
  created_at: string;
}

export interface Review {
  id: string;
  finding_id: string;
  action: ReviewAction;
  note: string | null;
  created_at: string;
  actor: string;
}

export interface FindingDetail extends Finding {
  reason: string;
  comparison_inputs: Record<string, unknown>;
  limitations: string[];
  context_check: Record<string, ContextCheckValue>;
  claims: Claim[];
  reviews: Review[];
}

export interface Report {
  investigation: InvestigationDetail;
  generated_at: string;
  summary: {
    total_claims: number;
    by_classification: Record<Classification, number>;
  };
  findings: FindingDetail[];
  sources: Source[];
  limitations: string[];
  disclaimer: string;
}

// Request bodies
export interface CreateInvestigationBody {
  title: string;
  topic: string;
  description?: string;
}

export interface ReviewBody {
  action: ReviewAction;
  note?: string;
}

export interface RunJobResponse {
  job_id: string;
  status: "queued";
}
