"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ClaimCard } from "@/components/finding";
import {
  btnPrimary,
  btnSecondary,
  Card,
  ClassificationBadge,
  EmptyState,
  ErrorBanner,
  FindingCounts,
  InvestigationStatusPill,
  inputCls,
  linkCls,
  LoadingBlock,
  PageHeader,
  Pager,
  Pill,
  ProgressBar,
  SectionTitle,
  Spinner,
  WarningBanner,
} from "@/components/ui";
import { api, PAGE_SIZE, toApiError, type ApiError } from "@/lib/api";
import {
  CLASSIFICATIONS,
  CLASSIFICATION_LABEL,
  formatDate,
  formatDateTime,
  isJobActive,
  JOB_STAGE_LABEL,
  JOB_STATUS_LABEL,
  SEVERITY_LABEL,
  SOURCE_STATUS_LABEL,
  sourceName,
} from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import type { Classification, Job, Source } from "@/types/api";

const POLL_MS = 2000;

function JobPanel({ job, pollError }: { job: Job; pollError: ApiError | null }) {
  const active = isJobActive(job.status);
  const tone = job.status === "failed" ? "bad" : job.status === "partial" ? "warn" : active ? "active" : "done";
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SectionTitle>{active ? "Analysis in progress" : "Latest analysis run"}</SectionTitle>
        <Pill tone={tone}>{JOB_STATUS_LABEL[job.status]}</Pill>
      </div>
      <p className="text-sm text-slate-900" aria-live="polite">
        {active && <Spinner label={`${JOB_STAGE_LABEL[job.stage]} (${Math.round(job.progress)}%)`} />}
        {!active && <>Stage: {JOB_STAGE_LABEL[job.stage]}</>}
      </p>
      <div className="mt-2">
        <ProgressBar value={job.progress} label="Analysis progress" />
      </div>
      <p className="mt-2 text-xs text-slate-700">
        Started {formatDateTime(job.started_at ?? job.created_at)}
        {job.finished_at && <> · Finished {formatDateTime(job.finished_at)}</>}
        {job.max_attempts > 1 && (
          <>
            {" "}
            · Attempt {job.attempts} of {job.max_attempts}
          </>
        )}
      </p>
      {(job.status === "failed" || job.status === "partial") && (
        <div className="mt-3">
          {job.status === "partial" && (
            <WarningBanner>
              The run finished with partial results. Some sources could not be processed, so findings may be
              incomplete. See the source list for details.
            </WarningBanner>
          )}
          {job.error_message && (
            <div className="mt-2">
              <ErrorBanner
                error={{ message: job.error_message, code: job.error_code ?? undefined }}
                title={job.status === "failed" ? "The run failed" : "Details"}
              />
            </div>
          )}
        </div>
      )}
      {pollError && active && (
        <div className="mt-3">
          <WarningBanner>
            Having trouble reaching the API ({pollError.message}). Still retrying every 2 seconds.
          </WarningBanner>
        </div>
      )}
    </Card>
  );
}

function SourceRow({ source }: { source: Source }) {
  const tone = source.status === "failed" ? "bad" : source.status === "extracted" ? "done" : "active";
  const link = source.canonical_url ?? source.submitted_url;
  return (
    <li className="rounded-md border border-slate-200 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="break-words text-sm font-semibold text-slate-900">{sourceName(source)}</p>
          {link && (
            <a href={link} target="_blank" rel="noopener noreferrer" className={`${linkCls} break-all text-xs`}>
              {link}
            </a>
          )}
          {source.source_type === "pdf" && source.filename && source.title && (
            <p className="break-all text-xs text-slate-700">File: {source.filename}</p>
          )}
        </div>
        <div className="flex gap-2">
          <Pill>{source.source_type === "pdf" ? "PDF" : "Web page"}</Pill>
          <Pill tone={tone}>{SOURCE_STATUS_LABEL[source.status]}</Pill>
        </div>
      </div>
      <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 text-xs text-slate-700 sm:grid-cols-3">
        <div>
          <dt className="inline font-medium">Publisher: </dt>
          <dd className="inline">{source.publisher ?? "Not available"}</dd>
        </div>
        <div>
          <dt className="inline font-medium">Source date: </dt>
          <dd className="inline">{source.published_at ? formatDate(source.published_at) : "Not stated"}</dd>
        </div>
        <div>
          <dt className="inline font-medium">Retrieved: </dt>
          <dd className="inline">{source.retrieved_at ? formatDateTime(source.retrieved_at) : "Not yet"}</dd>
        </div>
      </dl>
      {source.status === "failed" && (
        <p role="alert" className="mt-2 break-words rounded bg-rose-50 p-2 text-sm text-rose-950">
          {source.error_message ?? "This source could not be processed."}
          {source.error_code && <span className="ml-1 text-xs">({source.error_code})</span>}
        </p>
      )}
    </li>
  );
}

function FindingsPanel({ investigationId, refreshKey }: { investigationId: string; refreshKey: number }) {
  const [type, setType] = useState<Classification | "">("");
  const [offset, setOffset] = useState(0);
  const load = useCallback(
    () =>
      api.listFindings(investigationId, {
        findingType: type === "" ? undefined : type,
        limit: PAGE_SIZE,
        offset,
      }),
    // refreshKey intentionally re-creates the loader after a run finishes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [investigationId, type, offset, refreshKey],
  );
  const { data, error, loading, reload } = useAsync(load);

  return (
    <div className="space-y-4">
      <div className="max-w-xs">
        <label htmlFor="finding-filter" className="mb-1 block text-sm font-medium text-slate-900">
          Filter by finding type
        </label>
        <select
          id="finding-filter"
          className={inputCls}
          value={type}
          onChange={(e) => {
            setType(e.target.value as Classification | "");
            setOffset(0);
          }}
        >
          <option value="">All types</option>
          {CLASSIFICATIONS.map((c) => (
            <option key={c} value={c}>
              {CLASSIFICATION_LABEL[c]}
            </option>
          ))}
        </select>
      </div>

      {error && <ErrorBanner error={error} title="Could not load findings" onRetry={reload} />}
      {loading && !error && <LoadingBlock label="Loading findings..." />}
      {data && data.items.length === 0 && (
        <EmptyState title={type ? "No findings of this type" : "No findings yet"}>
          {type
            ? "Try a different filter."
            : "Findings appear here after an analysis run completes and claims are compared."}
        </EmptyState>
      )}
      {data && data.items.length > 0 && (
        <>
          <ul className="space-y-3">
            {data.items.map((f) => (
              <li key={f.id} className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <ClassificationBadge type={f.finding_type} />
                  <Pill>{SEVERITY_LABEL[f.severity]}</Pill>
                  {f.status !== "open" && <Pill tone="neutral">{f.status === "reviewed" ? "Reviewed" : "Dismissed"}</Pill>}
                  {f.finding_type === "conflict" && <Pill tone="warn">Human review required</Pill>}
                </div>
                <Link href={`/findings/${f.id}`} className={`${linkCls} mt-2 block break-words`}>
                  {f.summary}
                </Link>
                <p className="mt-1 break-words text-xs text-slate-700">
                  {[f.subject, f.attribute].filter(Boolean).join(" · ")}
                  {(f.subject || f.attribute) && " · "}
                  {f.claim_ids.length} claims · {formatDateTime(f.created_at)}
                </p>
              </li>
            ))}
          </ul>
          <Pager offset={data.offset} limit={data.limit} total={data.total} onChange={setOffset} />
        </>
      )}
    </div>
  );
}

function ClaimsPanel({ investigationId, refreshKey }: { investigationId: string; refreshKey: number }) {
  const [offset, setOffset] = useState(0);
  const load = useCallback(
    () => api.listClaims(investigationId, PAGE_SIZE, offset),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [investigationId, offset, refreshKey],
  );
  const { data, error, loading, reload } = useAsync(load);

  return (
    <div className="space-y-4">
      {error && <ErrorBanner error={error} title="Could not load claims" onRetry={reload} />}
      {loading && !error && <LoadingBlock label="Loading claims..." />}
      {data && data.items.length === 0 && (
        <EmptyState title="No claims extracted yet">
          Claims are extracted from your sources during an analysis run.
        </EmptyState>
      )}
      {data && data.items.length > 0 && (
        <>
          <p className="text-sm text-slate-700">{data.total} claims extracted</p>
          <ul className="grid gap-3 lg:grid-cols-2">
            {data.items.map((c) => (
              <li key={c.id} className="min-w-0">
                <ClaimCard claim={c} />
              </li>
            ))}
          </ul>
          <Pager offset={data.offset} limit={data.limit} total={data.total} onChange={setOffset} />
        </>
      )}
    </div>
  );
}

type Tab = "findings" | "claims";

export default function InvestigationPage() {
  const { id } = useParams<{ id: string }>();
  const loadDetail = useCallback(() => api.getInvestigation(id), [id]);
  const { data: inv, error, loading, reload } = useAsync(loadDetail);

  const [tab, setTab] = useState<Tab>("findings");
  const [refreshKey, setRefreshKey] = useState(0);

  // Job tracking
  const [trackedJobId, setTrackedJobId] = useState<string | null>(null);
  const [doneJobId, setDoneJobId] = useState<string | null>(null);
  const [liveJob, setLiveJob] = useState<Job | null>(null);
  const [pollError, setPollError] = useState<ApiError | null>(null);
  const [runError, setRunError] = useState<ApiError | null>(null);
  const [starting, setStarting] = useState(false);

  const latest = inv?.latest_job ?? null;
  const candidateId = trackedJobId ?? (latest && isJobActive(latest.status) ? latest.id : null);
  const pollId = candidateId !== null && candidateId !== doneJobId ? candidateId : null;
  const displayedId = trackedJobId ?? latest?.id ?? null;
  const job = liveJob && liveJob.id === displayedId ? liveJob : latest;

  useEffect(() => {
    if (!pollId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const poll = async () => {
      try {
        const j = await api.getJob(pollId);
        if (cancelled) return;
        setLiveJob(j);
        setPollError(null);
        if (!isJobActive(j.status)) {
          setDoneJobId(j.id);
          reload();
          setRefreshKey((k) => k + 1);
          return;
        }
      } catch (e) {
        if (cancelled) return;
        setPollError(toApiError(e));
      }
      timer = setTimeout(poll, POLL_MS);
    };
    void poll();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [pollId, reload]);

  async function onRun() {
    setStarting(true);
    setRunError(null);
    try {
      const res = await api.run(id);
      setLiveJob(null);
      setPollError(null);
      setTrackedJobId(res.job_id);
      reload();
    } catch (e) {
      setRunError(toApiError(e));
    } finally {
      setStarting(false);
    }
  }

  if (error && !inv) {
    return (
      <div>
        <PageHeader title="Investigation" back={{ href: "/investigations", label: "All investigations" }} />
        <ErrorBanner
          error={error}
          title={error.status === 404 ? "Investigation not found" : "Could not load this investigation"}
          onRetry={error.status === 404 ? undefined : reload}
        />
      </div>
    );
  }
  if (loading || !inv) {
    return (
      <div>
        <PageHeader title="Investigation" back={{ href: "/investigations", label: "All investigations" }} />
        <LoadingBlock label="Loading investigation..." />
      </div>
    );
  }

  const running = pollId !== null || starting || (job ? isJobActive(job.status) : false);
  const enoughSources = inv.sources.length >= 2;
  const failedSources = inv.sources.filter((s) => s.status === "failed");
  const hasRun = job !== null;

  return (
    <div className="space-y-6">
      <PageHeader
        title={inv.title}
        back={{ href: "/investigations", label: "All investigations" }}
        subtitle={
          <>
            <p>{inv.topic}</p>
            <p className="mt-1 text-xs">Created {formatDateTime(inv.created_at)}</p>
          </>
        }
        actions={
          <>
            <Link href={`/investigations/${inv.id}/report`} className={btnSecondary}>
              View report
            </Link>
            <button type="button" className={btnPrimary} onClick={onRun} disabled={running || !enoughSources}>
              {starting ? "Starting..." : hasRun ? "Run again" : "Run investigation"}
            </button>
          </>
        }
      />

      {error && <ErrorBanner error={error} title="Could not refresh this investigation" onRetry={reload} />}
      {runError && <ErrorBanner error={runError} title="Could not start the run" />}
      {!enoughSources && (
        <WarningBanner>This investigation needs at least 2 sources before it can be run.</WarningBanner>
      )}
      {inv.status === "partial" && failedSources.length > 0 && (
        <WarningBanner>
          Partial results: {failedSources.length} of {inv.sources.length} sources could not be processed. Findings
          are based only on the sources that were read successfully.
        </WarningBanner>
      )}

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <SectionTitle>Overview</SectionTitle>
          <InvestigationStatusPill status={inv.status} />
        </div>
        {inv.description && <p className="mb-3 whitespace-pre-wrap break-words text-sm text-slate-900">{inv.description}</p>}
        <p className="mb-2 text-sm text-slate-700">
          {inv.source_count} {inv.source_count === 1 ? "source" : "sources"}
        </p>
        <FindingCounts counts={inv.finding_counts} />
      </Card>

      {job && <JobPanel job={job} pollError={pollError} />}

      <Card>
        <SectionTitle>Sources</SectionTitle>
        {inv.sources.length === 0 ? (
          <EmptyState title="No sources yet">Sources added to this investigation will be listed here.</EmptyState>
        ) : (
          <ul className="space-y-2">
            {inv.sources.map((s) => (
              <SourceRow key={s.id} source={s} />
            ))}
          </ul>
        )}
      </Card>

      <section aria-label="Results">
        <div role="tablist" aria-label="Results" className="mb-4 flex gap-1 border-b border-slate-300">
          {(["findings", "claims"] as const).map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              id={`tab-${t}`}
              aria-selected={tab === t}
              aria-controls={`panel-${t}`}
              onClick={() => setTab(t)}
              className={`-mb-px rounded-t-md border-b-2 px-4 py-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-indigo-700 ${
                tab === t ? "border-indigo-700 text-indigo-900" : "border-transparent text-slate-700 hover:text-slate-900"
              }`}
            >
              {t === "findings" ? "Findings" : "Claims"}
            </button>
          ))}
        </div>
        <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
          {tab === "findings" ? (
            <FindingsPanel investigationId={inv.id} refreshKey={refreshKey} />
          ) : (
            <ClaimsPanel investigationId={inv.id} refreshKey={refreshKey} />
          )}
        </div>
      </section>
    </div>
  );
}
