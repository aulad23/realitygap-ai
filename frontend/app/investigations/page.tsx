"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import {
  btnPrimary,
  EmptyState,
  ErrorBanner,
  FindingCounts,
  InvestigationStatusPill,
  linkCls,
  LoadingBlock,
  PageHeader,
  Pager,
} from "@/components/ui";
import { api } from "@/lib/api";
import { formatDateTime, totalFindings } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";

const LIMIT = 20;

export default function InvestigationsPage() {
  const [offset, setOffset] = useState(0);
  const load = useCallback(() => api.listInvestigations(LIMIT, offset), [offset]);
  const { data, error, loading, reload } = useAsync(load);

  return (
    <div>
      <PageHeader
        title="Investigations"
        subtitle="Each investigation compares claims across 2 to 5 sources."
        actions={
          <Link href="/investigations/new" className={btnPrimary}>
            New investigation
          </Link>
        }
      />

      {error && <ErrorBanner error={error} title="Could not load investigations" onRetry={reload} />}
      {loading && !error && <LoadingBlock label="Loading investigations..." />}

      {data && data.items.length === 0 && (
        <EmptyState
          title="No investigations yet"
          action={
            <Link href="/investigations/new" className={btnPrimary}>
              Create your first investigation
            </Link>
          }
        >
          Add a few sources about the same topic and RealityGap will compare what they say.
        </EmptyState>
      )}

      {data && data.items.length > 0 && (
        <>
          <ul className="space-y-3">
            {data.items.map((inv) => (
              <li key={inv.id} className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <Link href={`/investigations/${inv.id}`} className={`${linkCls} break-words text-base`}>
                      {inv.title}
                    </Link>
                    <p className="mt-0.5 line-clamp-2 break-words text-sm text-slate-700">{inv.topic}</p>
                  </div>
                  <InvestigationStatusPill status={inv.status} />
                </div>
                <div className="mt-3 flex flex-col gap-2 text-sm text-slate-700 sm:flex-row sm:items-center sm:justify-between">
                  <FindingCounts counts={inv.finding_counts} />
                  <p className="shrink-0">
                    {inv.source_count} {inv.source_count === 1 ? "source" : "sources"} ·{" "}
                    {totalFindings(inv.finding_counts)} findings · created {formatDateTime(inv.created_at)}
                  </p>
                </div>
              </li>
            ))}
          </ul>
          <Pager offset={data.offset} limit={data.limit} total={data.total} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
