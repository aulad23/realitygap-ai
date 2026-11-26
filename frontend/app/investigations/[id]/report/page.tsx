"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useState } from "react";
import { FindingCard } from "@/components/finding";
import {
  btnPrimary,
  Card,
  ClassificationBadge,
  EmptyState,
  ErrorBanner,
  InvestigationStatusPill,
  linkCls,
  LoadingBlock,
  PageHeader,
  Pill,
  SectionTitle,
  WarningBanner,
} from "@/components/ui";
import { api } from "@/lib/api";
import {
  CLASSIFICATIONS,
  CLASSIFICATION_LABEL,
  countOf,
  formatDate,
  formatDateTime,
  formatValue,
  SOURCE_STATUS_LABEL,
  sourceName,
} from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import type { Report } from "@/types/api";

function downloadJson(report: Report) {
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `realitygap-report-${report.investigation.id}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const th = "px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-700";
const td = "px-3 py-2 align-top text-sm text-slate-900";

export default function ReportPage() {
  const { id } = useParams<{ id: string }>();
  const load = useCallback(() => api.getReport(id), [id]);
  const { data: report, error, loading, reload } = useAsync(load);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  const back = { href: `/investigations/${id}`, label: "Back to investigation" };

  if (error && !report) {
    return (
      <div>
        <PageHeader title="Report" back={back} />
        <ErrorBanner
          error={error}
          title={error.status === 404 ? "Report not found" : "Could not load the report"}
          onRetry={error.status === 404 ? undefined : reload}
        />
      </div>
    );
  }
  if (loading || !report) {
    return (
      <div>
        <PageHeader title="Report" back={back} />
        <LoadingBlock label="Loading report..." />
      </div>
    );
  }

  const inv = report.investigation;
  const byClass = report.summary.by_classification;
  const conflicts = countOf(byClass, "conflict");
  const failedSources = report.sources.filter((s) => s.status === "failed");
  const findings = [...report.findings].sort(
    (a, b) => CLASSIFICATIONS.indexOf(a.finding_type) - CLASSIFICATIONS.indexOf(b.finding_type),
  );
  const evidenceRows = findings.flatMap((f) =>
    f.claims.flatMap((c) => c.evidence.map((ev) => ({ finding: f, claim: c, ev }))),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Report: ${inv.title}`}
        back={back}
        subtitle={<>Generated {formatDateTime(report.generated_at)}</>}
        actions={
          <button
            type="button"
            className={btnPrimary}
            onClick={() => {
              try {
                setDownloadError(null);
                downloadJson(report);
              } catch (e) {
                setDownloadError(e instanceof Error ? e.message : "Download failed");
              }
            }}
          >
            Download JSON
          </button>
        }
      />
      {downloadError && <ErrorBanner error={{ message: downloadError }} title="Could not create the download" />}
      {error && <ErrorBanner error={error} title="Could not refresh the report" onRetry={reload} />}
      {(inv.status === "partial" || failedSources.length > 0) && (
        <WarningBanner>
          This report is based on partial results
          {failedSources.length > 0 && <>: {failedSources.length} source(s) could not be processed</>}. Absence of a
          finding does not mean the sources agree.
        </WarningBanner>
      )}
      {inv.status === "draft" || inv.latest_job === null ? (
        <WarningBanner>This investigation has not been run yet, so the report is empty.</WarningBanner>
      ) : null}

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <SectionTitle>Executive summary</SectionTitle>
          <InvestigationStatusPill status={inv.status} />
        </div>
        <p className="break-words text-sm text-slate-900">
          <span className="font-medium">Topic:</span> {inv.topic}
        </p>
        {inv.description && <p className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-900">{inv.description}</p>}
        <p className="mt-2 text-sm text-slate-900">
          {report.sources.length} sources analyzed, {report.summary.total_claims} claims extracted,{" "}
          {report.findings.length} findings.
          {conflicts > 0 && (
            <>
              {" "}
              <strong>{conflicts}</strong> potential {conflicts === 1 ? "conflict requires" : "conflicts require"} human review.
            </>
          )}
        </p>
        <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {CLASSIFICATIONS.map((c) => (
            <div key={c} className="rounded-md border border-slate-200 p-3">
              <dt>
                <ClassificationBadge type={c} />
              </dt>
              <dd className="mt-2 text-2xl font-bold text-slate-900">{countOf(byClass, c)}</dd>
            </div>
          ))}
        </dl>
      </Card>

      <section aria-labelledby="findings-h">
        <h2 id="findings-h" className="mb-3 text-lg font-semibold text-slate-900">
          Findings
        </h2>
        {findings.length === 0 ? (
          <EmptyState title="No findings">
            No comparable claims were found across these sources, so there is nothing to report yet.
          </EmptyState>
        ) : (
          <ul className="space-y-4">
            {findings.map((f) => (
              <li key={f.id}>
                <FindingCard finding={f} />
                <p className="mt-1 text-right text-xs">
                  <Link href={`/findings/${f.id}`} className={linkCls}>
                    Open finding to review
                  </Link>
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <Card>
        <SectionTitle>Evidence table</SectionTitle>
        {evidenceRows.length === 0 ? (
          <p className="text-sm text-slate-700">No evidence excerpts are attached to the findings in this report.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200">
              <caption className="sr-only">Source excerpts behind each finding</caption>
              <thead>
                <tr>
                  <th scope="col" className={th}>Finding</th>
                  <th scope="col" className={th}>Claim</th>
                  <th scope="col" className={th}>Value</th>
                  <th scope="col" className={th}>Source</th>
                  <th scope="col" className={th}>Excerpt</th>
                  <th scope="col" className={th}>Page</th>
                  <th scope="col" className={th}>Source date</th>
                  <th scope="col" className={th}>Retrieved</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {evidenceRows.map(({ finding, claim, ev }) => (
                  <tr key={`${finding.id}-${claim.id}-${ev.id}`}>
                    <td className={td}>
                      <ClassificationBadge type={finding.finding_type} />
                    </td>
                    <td className={`${td} min-w-48 break-words`}>{claim.claim_text}</td>
                    <td className={`${td} whitespace-nowrap`}>{formatValue(claim.value_normalized, claim.unit)}</td>
                    <td className={`${td} min-w-40 break-words`}>
                      {ev.url ? (
                        <a href={ev.url} target="_blank" rel="noopener noreferrer" className={linkCls}>
                          {ev.source_label}
                        </a>
                      ) : (
                        ev.source_label
                      )}
                    </td>
                    <td className={`${td} min-w-64 break-words`}>{ev.excerpt}</td>
                    <td className={`${td} whitespace-nowrap`}>{ev.page_number ?? "n/a"}</td>
                    <td className={`${td} whitespace-nowrap`}>{claim.published_at ? formatDate(claim.published_at) : "Not stated"}</td>
                    <td className={`${td} whitespace-nowrap`}>{formatDateTime(ev.retrieved_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card>
        <SectionTitle>Sources</SectionTitle>
        {report.sources.length === 0 ? (
          <p className="text-sm text-slate-700">No sources.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200">
              <caption className="sr-only">Sources used in this investigation</caption>
              <thead>
                <tr>
                  <th scope="col" className={th}>Source</th>
                  <th scope="col" className={th}>Type</th>
                  <th scope="col" className={th}>Status</th>
                  <th scope="col" className={th}>Source date</th>
                  <th scope="col" className={th}>Retrieved</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {report.sources.map((s) => (
                  <tr key={s.id}>
                    <td className={`${td} min-w-56 break-words`}>
                      {sourceName(s)}
                      {s.status === "failed" && s.error_message && (
                        <span className="block text-xs text-rose-900">{s.error_message}</span>
                      )}
                    </td>
                    <td className={td}>{s.source_type === "pdf" ? "PDF" : "Web page"}</td>
                    <td className={td}>
                      <Pill tone={s.status === "failed" ? "bad" : s.status === "extracted" ? "done" : "active"}>
                        {SOURCE_STATUS_LABEL[s.status]}
                      </Pill>
                    </td>
                    <td className={`${td} whitespace-nowrap`}>{s.published_at ? formatDate(s.published_at) : "Not stated"}</td>
                    <td className={`${td} whitespace-nowrap`}>{formatDateTime(s.retrieved_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card>
        <SectionTitle>Limitations</SectionTitle>
        {report.limitations.length === 0 ? (
          <p className="text-sm text-slate-700">No report-level limitations were recorded.</p>
        ) : (
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-900">
            {report.limitations.map((l, i) => (
              <li key={i} className="break-words">{l}</li>
            ))}
          </ul>
        )}
      </Card>

      <section aria-labelledby="disclaimer-h" className="rounded-lg border border-slate-300 bg-slate-100 p-4">
        <h2 id="disclaimer-h" className="text-sm font-semibold text-slate-900">
          Disclaimer
        </h2>
        <p className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-900">{report.disclaimer}</p>
        <p className="mt-2 text-xs text-slate-700">
          Classification labels: {CLASSIFICATIONS.map((c) => CLASSIFICATION_LABEL[c]).join(", ")}. These describe how
          sources relate to each other, not whether any statement is true.
        </p>
      </section>
    </div>
  );
}
