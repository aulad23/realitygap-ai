import Link from "next/link";
import type { ReactNode } from "react";
import type { ApiError } from "@/lib/api";
import {
  CLASSIFICATIONS,
  CLASSIFICATION_LABEL,
  CLASSIFICATION_STYLE,
  INVESTIGATION_STATUS_LABEL,
  countOf,
} from "@/lib/format";
import type { Classification, InvestigationStatus } from "@/types/api";

const focus =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-700";

export const btnPrimary = `inline-flex items-center justify-center gap-2 rounded-md bg-indigo-700 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-800 disabled:cursor-not-allowed disabled:opacity-50 ${focus}`;
export const btnSecondary = `inline-flex items-center justify-center gap-2 rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-800 shadow-sm hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 ${focus}`;
export const inputCls = `block w-full rounded-md border border-slate-400 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-500 ${focus}`;
export const linkCls = `font-medium text-indigo-800 underline underline-offset-2 hover:text-indigo-950 ${focus}`;

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <span role="status" className="inline-flex items-center gap-2 text-sm text-slate-700">
      <span
        aria-hidden="true"
        className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-indigo-700"
      />
      {label}
    </span>
  );
}

export function LoadingBlock({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-8 text-center">
      <Spinner label={label} />
    </div>
  );
}

export function ErrorBanner({
  error,
  title = "Something went wrong",
  onRetry,
}: {
  error: ApiError | { message: string; code?: string; requestId?: string | null };
  title?: string;
  onRetry?: () => void;
}) {
  const code = "code" in error ? error.code : undefined;
  const requestId = "requestId" in error ? error.requestId : undefined;
  return (
    <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 p-4 text-sm text-rose-950">
      <p className="font-semibold">{title}</p>
      <p className="mt-1 break-words">{error.message}</p>
      {(code || requestId) && (
        <p className="mt-1 break-all text-xs text-rose-900">
          {code && <>Code: {code}</>}
          {code && requestId && " · "}
          {requestId && <>Request ID: {requestId}</>}
        </p>
      )}
      {onRetry && (
        <button type="button" onClick={onRetry} className={`${btnSecondary} mt-3`}>
          Try again
        </button>
      )}
    </div>
  );
}

export function WarningBanner({ children }: { children: ReactNode }) {
  return (
    <div role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
      {children}
    </div>
  );
}

export function EmptyState({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center">
      <p className="font-semibold text-slate-900">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-prose text-sm text-slate-700">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function PageHeader({
  title,
  subtitle,
  actions,
  back,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  back?: { href: string; label: string };
}) {
  return (
    <div className="mb-6">
      {back && (
        <Link href={back.href} className={`${linkCls} text-sm`}>
          &larr; {back.label}
        </Link>
      )}
      <div className="mt-2 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h1 className="break-words text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">{title}</h1>
          {subtitle && <div className="mt-1 break-words text-sm text-slate-700">{subtitle}</div>}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function Card({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return <section className={`rounded-lg border border-slate-200 bg-white p-4 shadow-sm sm:p-5 ${className}`}>{children}</section>;
}

export function SectionTitle({ children, id }: { children: ReactNode; id?: string }) {
  return (
    <h2 id={id} className="mb-3 text-lg font-semibold text-slate-900">
      {children}
    </h2>
  );
}

export function ClassificationBadge({ type }: { type: Classification }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${CLASSIFICATION_STYLE[type]}`}
    >
      {CLASSIFICATION_LABEL[type]}
    </span>
  );
}

const STATUS_STYLE: Record<string, string> = {
  neutral: "bg-slate-100 text-slate-800 ring-slate-300",
  active: "bg-indigo-100 text-indigo-900 ring-indigo-300",
  done: "bg-sky-100 text-sky-900 ring-sky-300",
  warn: "bg-amber-100 text-amber-900 ring-amber-300",
  bad: "bg-rose-100 text-rose-900 ring-rose-300",
};

export function Pill({ tone = "neutral", children }: { tone?: keyof typeof STATUS_STYLE; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${STATUS_STYLE[tone]}`}
    >
      {children}
    </span>
  );
}

const INVESTIGATION_TONE: Record<InvestigationStatus, keyof typeof STATUS_STYLE> = {
  draft: "neutral",
  queued: "active",
  processing: "active",
  completed: "done",
  partial: "warn",
  failed: "bad",
};

export function InvestigationStatusPill({ status }: { status: InvestigationStatus }) {
  return <Pill tone={INVESTIGATION_TONE[status]}>{INVESTIGATION_STATUS_LABEL[status]}</Pill>;
}

export function FindingCounts({
  counts,
  hideZero = true,
}: {
  counts: Partial<Record<Classification, number>> | undefined;
  hideZero?: boolean;
}) {
  const shown = CLASSIFICATIONS.filter((k) => !hideZero || countOf(counts, k) > 0);
  if (shown.length === 0) {
    return <span className="text-sm text-slate-600">No findings yet</span>;
  }
  return (
    <ul className="flex flex-wrap gap-1.5">
      {shown.map((k) => (
        <li key={k} className="flex items-center gap-1">
          <ClassificationBadge type={k} />
          <span className="text-sm font-semibold text-slate-800">{countOf(counts, k)}</span>
        </li>
      ))}
    </ul>
  );
}

export function ProgressBar({ value, label }: { value: number; label: string }) {
  const v = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={v}
      className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200"
    >
      <div className="h-full rounded-full bg-indigo-700 transition-all" style={{ width: `${v}%` }} />
    </div>
  );
}

export function Pager({
  offset,
  limit,
  total,
  onChange,
}: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit) return null;
  const from = offset + 1;
  const to = Math.min(offset + limit, total);
  return (
    <nav aria-label="Pagination" className="mt-4 flex items-center justify-between gap-3">
      <p className="text-sm text-slate-700">
        {from}-{to} of {total}
      </p>
      <div className="flex gap-2">
        <button
          type="button"
          className={btnSecondary}
          disabled={offset === 0}
          onClick={() => onChange(Math.max(0, offset - limit))}
        >
          Previous
        </button>
        <button
          type="button"
          className={btnSecondary}
          disabled={offset + limit >= total}
          onClick={() => onChange(offset + limit)}
        >
          Next
        </button>
      </div>
    </nav>
  );
}
