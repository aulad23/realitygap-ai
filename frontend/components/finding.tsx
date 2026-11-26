import type { ReactNode } from "react";
import { Card, ClassificationBadge, linkCls, Pill } from "@/components/ui";
import {
  CLASSIFICATION_HELP,
  formatDate,
  formatDateTime,
  formatValue,
  humanize,
  SEVERITY_LABEL,
} from "@/lib/format";
import type { Claim, ContextCheckValue, Evidence, FindingDetail, Review } from "@/types/api";

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-600">{label}</dt>
      <dd className="mt-0.5 break-words text-sm text-slate-900">{children}</dd>
    </div>
  );
}

export function EvidenceBlock({ evidence }: { evidence: Evidence }) {
  return (
    <figure className="rounded-md border border-slate-200 bg-slate-50 p-3">
      <blockquote className="whitespace-pre-wrap break-words border-l-4 border-indigo-300 pl-3 text-sm text-slate-900">
        {evidence.excerpt}
      </blockquote>
      <figcaption className="mt-2 space-y-0.5 text-xs text-slate-700">
        <p className="break-words font-medium text-slate-900">{evidence.source_label}</p>
        <p>
          {evidence.page_number !== null ? `Page ${evidence.page_number}` : "Page not available"}
          {evidence.section_title && <> · Section: {evidence.section_title}</>}
        </p>
        <p>Retrieved {formatDateTime(evidence.retrieved_at)}</p>
        {evidence.url && (
          <p className="break-all">
            <a href={evidence.url} target="_blank" rel="noopener noreferrer" className={linkCls}>
              {evidence.url}
            </a>
          </p>
        )}
      </figcaption>
    </figure>
  );
}

export function ClaimCard({ claim, label }: { claim: Claim; label?: string }) {
  const contextEntries = Object.entries(claim.context);
  const needsReview =
    claim.extraction_status === "needs_review" || claim.normalization_status === "needs_review";
  return (
    <article className="flex h-full min-w-0 flex-col gap-3 rounded-lg border border-slate-200 bg-white p-4">
      <header className="flex flex-wrap items-center gap-2">
        {label && <span className="rounded bg-slate-900 px-2 py-0.5 text-xs font-bold text-white">{label}</span>}
        {needsReview && <Pill tone="warn">Extraction needs review</Pill>}
      </header>
      <p className="break-words text-sm font-medium text-slate-900">&ldquo;{claim.claim_text}&rdquo;</p>
      <dl className="grid grid-cols-2 gap-3">
        <Field label="Subject">{claim.subject}</Field>
        <Field label="Attribute">{claim.attribute}</Field>
        <Field label="Value as written">{claim.value_original}</Field>
        <Field label="Normalized value">{formatValue(claim.value_normalized, claim.unit)}</Field>
        <Field label="Source date">
          {claim.published_at ? formatDate(claim.published_at) : "Not stated in source"}
        </Field>
        <Field label="Extraction confidence">{Math.round(claim.extraction_confidence * 100)}%</Field>
      </dl>
      {contextEntries.length > 0 && (
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-600">Context</p>
          <ul className="mt-1 flex flex-wrap gap-1.5">
            {contextEntries.map(([k, v]) => (
              <li key={k} className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-900">
                <span className="font-medium">{humanize(k)}:</span> {v ?? "unspecified"}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="space-y-2">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-600">Source evidence</p>
        {claim.evidence.length === 0 ? (
          <p className="text-sm text-slate-700">No excerpt is attached to this claim.</p>
        ) : (
          claim.evidence.map((ev) => <EvidenceBlock key={ev.id} evidence={ev} />)
        )}
      </div>
    </article>
  );
}

const CONTEXT_TONE: Record<ContextCheckValue, { text: string; label: string }> = {
  same: { text: "bg-sky-100 text-sky-900 ring-sky-300", label: "Same" },
  different: { text: "bg-amber-100 text-amber-900 ring-amber-300", label: "Different" },
  unknown: { text: "bg-slate-100 text-slate-800 ring-slate-300", label: "Unknown" },
};

export function ContextCheckTable({ check }: { check: Record<string, ContextCheckValue> }) {
  const entries = Object.entries(check);
  if (entries.length === 0) {
    return <p className="text-sm text-slate-700">No context check was recorded for this finding.</p>;
  }
  return (
    <table className="w-full max-w-md text-left text-sm">
      <caption className="sr-only">Context check between the compared claims</caption>
      <thead>
        <tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-600">
          <th scope="col" className="py-1 pr-4 font-medium">Context</th>
          <th scope="col" className="py-1 font-medium">Comparison</th>
        </tr>
      </thead>
      <tbody>
        {entries.map(([k, v]) => (
          <tr key={k} className="border-b border-slate-100">
            <th scope="row" className="py-1.5 pr-4 font-medium text-slate-900">{humanize(k)}</th>
            <td className="py-1.5">
              <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${CONTEXT_TONE[v].text}`}>
                {CONTEXT_TONE[v].label}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export const REVIEW_ACTION_LABEL: Record<Review["action"], string> = {
  confirm_context: "Confirmed context match",
  false_match: "Marked as false match",
  note: "Note",
};

export function ReviewList({ reviews }: { reviews: Review[] }) {
  if (reviews.length === 0) {
    return <p className="text-sm text-slate-700">No reviews yet.</p>;
  }
  return (
    <ul className="space-y-2">
      {reviews.map((r) => (
        <li key={r.id} className="rounded-md border border-slate-200 bg-slate-50 p-3 text-sm">
          <p className="font-medium text-slate-900">{REVIEW_ACTION_LABEL[r.action]}</p>
          {r.note && <p className="mt-1 whitespace-pre-wrap break-words text-slate-900">{r.note}</p>}
          <p className="mt-1 text-xs text-slate-700">
            {r.actor} · {formatDateTime(r.created_at)}
          </p>
        </li>
      ))}
    </ul>
  );
}

export function HumanReviewNotice() {
  return (
    <div className="rounded-md border border-amber-400 bg-amber-50 p-3 text-sm text-amber-950">
      <p className="font-semibold">Human review required</p>
      <p className="mt-0.5">
        This is a potential conflict, not a verdict. Check the excerpts and context below before
        drawing any conclusion about which source is correct.
      </p>
    </div>
  );
}

export function FindingBody({ finding, headingTag = "h2" }: { finding: FindingDetail; headingTag?: "h2" | "h3" }) {
  const H = headingTag;
  const sub = headingTag === "h2" ? "h3" : "h4";
  const Sub = sub;
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <ClassificationBadge type={finding.finding_type} />
          <Pill>{SEVERITY_LABEL[finding.severity]}</Pill>
          <Pill tone={finding.status === "open" ? "active" : "neutral"}>
            {finding.status === "open" ? "Open" : finding.status === "reviewed" ? "Reviewed" : "Dismissed"}
          </Pill>
        </div>
        <H className="break-words text-lg font-semibold text-slate-900">{finding.summary}</H>
        {(finding.subject || finding.attribute) && (
          <p className="break-words text-sm text-slate-700">
            {[finding.subject, finding.attribute].filter(Boolean).join(" · ")}
          </p>
        )}
        <p className="text-sm text-slate-700">{CLASSIFICATION_HELP[finding.finding_type]}</p>
        {finding.finding_type === "conflict" && <HumanReviewNotice />}
      </div>

      <div>
        <Sub className="mb-1 text-sm font-semibold text-slate-900">Why this classification</Sub>
        <p className="whitespace-pre-wrap break-words text-sm text-slate-900">{finding.reason}</p>
      </div>

      <div>
        <Sub className="mb-2 text-sm font-semibold text-slate-900">
          {finding.claims.length === 2 ? "Claim A vs Claim B" : "Compared claims"}
        </Sub>
        {finding.claims.length === 0 ? (
          <p className="text-sm text-slate-700">No claims are attached to this finding.</p>
        ) : (
          <div className={`grid gap-3 ${finding.claims.length > 1 ? "lg:grid-cols-2" : ""}`}>
            {finding.claims.map((c, i) => (
              <ClaimCard key={c.id} claim={c} label={`Claim ${String.fromCharCode(65 + (i % 26))}`} />
            ))}
          </div>
        )}
      </div>

      <div>
        <Sub className="mb-2 text-sm font-semibold text-slate-900">Context check</Sub>
        <ContextCheckTable check={finding.context_check} />
      </div>

      {finding.limitations.length > 0 && (
        <div>
          <Sub className="mb-1 text-sm font-semibold text-slate-900">Limitations</Sub>
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-900">
            {finding.limitations.map((l, i) => (
              <li key={i} className="break-words">{l}</li>
            ))}
          </ul>
        </div>
      )}

      {Object.keys(finding.comparison_inputs).length > 0 && (
        <details className="rounded-md border border-slate-200 p-3 text-sm">
          <summary className="cursor-pointer font-medium text-slate-900">Comparison inputs (technical detail)</summary>
          <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-2 text-xs text-slate-900">
            {JSON.stringify(finding.comparison_inputs, null, 2)}
          </pre>
        </details>
      )}
    </div>
  );
}

export function FindingCard({ finding }: { finding: FindingDetail }) {
  return (
    <Card>
      <FindingBody finding={finding} headingTag="h3" />
    </Card>
  );
}
