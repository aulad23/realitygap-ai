import type {
  Classification,
  InvestigationStatus,
  JobStage,
  JobStatus,
  Severity,
  SourceStatus,
} from "@/types/api";

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

/** Date + time in the viewer's local time zone. Date-only values are shown as dates (no TZ shift). */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "Not available";
  if (DATE_ONLY.test(iso)) return formatDate(iso);
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "Not available";
  if (DATE_ONLY.test(iso)) {
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
    });
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export const CLASSIFICATIONS: Classification[] = [
  "conflict",
  "consistent",
  "outdated_or_temporal_change",
  "not_comparable",
  "unverified",
  "insufficient_evidence",
];

export const CLASSIFICATION_LABEL: Record<Classification, string> = {
  conflict: "Potential conflict",
  consistent: "Consistent",
  outdated_or_temporal_change: "Temporal change",
  not_comparable: "Not comparable",
  unverified: "Unverified",
  insufficient_evidence: "Insufficient evidence",
};

export const CLASSIFICATION_HELP: Record<Classification, string> = {
  conflict:
    "Sources report different values for what appears to be the same measure in the same context. This is not a verdict on which source is right.",
  consistent: "Sources report matching values for the same measure in the same context.",
  outdated_or_temporal_change:
    "Values differ, but the sources describe different points in time, so the difference may reflect a change rather than a disagreement.",
  not_comparable:
    "The claims differ in context (for example geography, version, period or method), so they cannot be compared directly.",
  unverified:
    "A claim was found, but no other source in this investigation addresses it.",
  insufficient_evidence:
    "There is not enough extracted evidence to compare these claims reliably.",
};

/** Tailwind classes for each classification badge. Deliberately avoids red/green truth connotations. */
export const CLASSIFICATION_STYLE: Record<Classification, string> = {
  conflict: "bg-amber-100 text-amber-900 ring-amber-300",
  consistent: "bg-sky-100 text-sky-900 ring-sky-300",
  outdated_or_temporal_change: "bg-violet-100 text-violet-900 ring-violet-300",
  not_comparable: "bg-slate-100 text-slate-800 ring-slate-300",
  unverified: "bg-stone-100 text-stone-800 ring-stone-300",
  insufficient_evidence: "bg-white text-slate-700 ring-slate-500",
};

export const SEVERITY_LABEL: Record<Severity, string> = {
  info: "Info",
  low: "Low priority",
  medium: "Medium priority",
  high: "High priority",
};

export const INVESTIGATION_STATUS_LABEL: Record<InvestigationStatus, string> = {
  draft: "Draft",
  queued: "Queued",
  processing: "Processing",
  completed: "Completed",
  partial: "Partially completed",
  failed: "Failed",
};

export const SOURCE_STATUS_LABEL: Record<SourceStatus, string> = {
  pending: "Pending",
  fetching: "Fetching",
  extracted: "Extracted",
  failed: "Failed",
};

export const JOB_STATUS_LABEL: Record<JobStatus, string> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  partial: "Partially succeeded",
  failed: "Failed",
};

export const JOB_STAGE_LABEL: Record<JobStage, string> = {
  queued: "Waiting in queue",
  fetching: "Fetching sources",
  extracting: "Extracting text",
  claims: "Extracting claims",
  comparing: "Comparing claims",
  reporting: "Building report",
  done: "Done",
};

export const CONTEXT_KEY_LABEL: Record<string, string> = {
  geography: "Geography",
  version: "Version",
  condition: "Condition",
  period: "Period",
  method: "Method",
  measure_basis: "Measure basis",
};

export function humanize(key: string): string {
  const known = CONTEXT_KEY_LABEL[key];
  if (known) return known;
  const s = key.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function isJobActive(status: JobStatus): boolean {
  return status === "queued" || status === "running";
}

export function countOf(counts: Partial<Record<Classification, number>> | undefined, key: Classification): number {
  return counts?.[key] ?? 0;
}

export function totalFindings(counts: Partial<Record<Classification, number>> | undefined): number {
  return CLASSIFICATIONS.reduce((n, k) => n + countOf(counts, k), 0);
}

export function formatValue(value: number | string | boolean | null, unit: string | null): string {
  if (value === null) return "Not normalized";
  return unit ? `${String(value)} ${unit}` : String(value);
}

export function sourceName(s: {
  title: string | null;
  filename: string | null;
  submitted_url: string | null;
  canonical_url: string | null;
}): string {
  return s.title ?? s.filename ?? s.canonical_url ?? s.submitted_url ?? "Untitled source";
}
