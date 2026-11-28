"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useState, type FormEvent } from "react";
import { FindingBody, ReviewList } from "@/components/finding";
import {
  btnPrimary,
  btnSecondary,
  Card,
  EmptyState,
  ErrorBanner,
  inputCls,
  LoadingBlock,
  PageHeader,
  SectionTitle,
  Spinner,
} from "@/components/ui";
import { api, toApiError, type ApiError } from "@/lib/api";
import { CLASSIFICATION_LABEL } from "@/lib/format";
import { useAsync } from "@/lib/useAsync";
import type { ReviewAction } from "@/types/api";

const ACTIONS: { value: ReviewAction; label: string; help: string }[] = [
  {
    value: "confirm_context",
    label: "Confirm context",
    help: "The compared claims really do describe the same measure in the same context.",
  },
  {
    value: "false_match",
    label: "False match",
    help: "These claims should not have been compared (they describe different things).",
  },
  { value: "note", label: "Add note only", help: "Record an observation without changing the assessment." },
];

function ReviewForm({ findingId, onSaved }: { findingId: string; onSaved: () => void }) {
  const [action, setAction] = useState<ReviewAction>("confirm_context");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [saved, setSaved] = useState(false);

  const noteMissing = action === "note" && note.trim() === "";

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (noteMissing || saving) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      await api.reviewFinding(findingId, { action, ...(note.trim() ? { note: note.trim() } : {}) });
      setNote("");
      setSaved(true);
      onSaved();
    } catch (err) {
      setError(toApiError(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <fieldset className="space-y-2" disabled={saving}>
        <legend className="mb-1 text-sm font-medium text-slate-900">Your review</legend>
        {ACTIONS.map((a) => (
          <label key={a.value} className="flex cursor-pointer items-start gap-3 rounded-md border border-slate-300 bg-white p-3 has-[:checked]:border-indigo-700 has-[:checked]:bg-indigo-50">
            <input
              type="radio"
              name="action"
              value={a.value}
              checked={action === a.value}
              onChange={() => setAction(a.value)}
              className="mt-1 h-4 w-4 accent-indigo-700"
            />
            <span>
              <span className="block text-sm font-semibold text-slate-900">{a.label}</span>
              <span className="block text-xs text-slate-700">{a.help}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <div>
        <label htmlFor="review-note" className="mb-1 block text-sm font-medium text-slate-900">
          Note {action === "note" ? <span aria-hidden="true">*</span> : <span className="font-normal text-slate-700">(optional)</span>}
        </label>
        <textarea
          id="review-note"
          rows={3}
          className={inputCls}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          disabled={saving}
          required={action === "note"}
        />
        {noteMissing && <p className="mt-1 text-xs text-slate-700">Enter a note to save this entry.</p>}
      </div>
      {error && <ErrorBanner error={error} title="Review was not saved" />}
      {saved && !error && (
        <p role="status" className="text-sm font-medium text-sky-900">
          Review saved.
        </p>
      )}
      <div className="flex items-center gap-3">
        <button type="submit" className={btnPrimary} disabled={noteMissing || saving}>
          Save review
        </button>
        {saving && <Spinner label="Saving..." />}
      </div>
    </form>
  );
}

export default function FindingPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const load = useCallback(() => api.getFinding(id), [id]);
  const { data: finding, error, loading, reload } = useAsync(load);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className={btnSecondary} onClick={() => router.back()}>
          &larr; Back
        </button>
        {finding && (
          <>
            <Link href={`/investigations/${finding.investigation_id}`} className="text-sm font-medium text-indigo-800 underline underline-offset-2">
              Investigation
            </Link>
            <Link href={`/investigations/${finding.investigation_id}/report`} className="text-sm font-medium text-indigo-800 underline underline-offset-2">
              Report
            </Link>
          </>
        )}
        <Link href="/investigations" className="text-sm font-medium text-indigo-800 underline underline-offset-2">
          All investigations
        </Link>
      </div>

      <PageHeader title={finding ? `Finding: ${CLASSIFICATION_LABEL[finding.finding_type]}` : "Finding"} />

      {error && !finding && (
        <ErrorBanner
          error={error}
          title={error.status === 404 ? "Finding not found" : "Could not load this finding"}
          onRetry={error.status === 404 ? undefined : reload}
        />
      )}
      {loading && !error && <LoadingBlock label="Loading finding..." />}
      {error && finding && <ErrorBanner error={error} title="Could not refresh this finding" onRetry={reload} />}

      {finding && (
        <>
          <Card>
            <FindingBody finding={finding} />
          </Card>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <SectionTitle>Review</SectionTitle>
              <ReviewForm findingId={finding.id} onSaved={reload} />
            </Card>
            <Card>
              <SectionTitle>Review history</SectionTitle>
              <ReviewList reviews={finding.reviews} />
            </Card>
          </div>
        </>
      )}
      {!loading && !error && !finding && <EmptyState title="Nothing to show" />}
    </div>
  );
}
