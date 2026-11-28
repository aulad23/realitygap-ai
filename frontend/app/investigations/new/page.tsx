"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
import { btnPrimary, btnSecondary, Card, ErrorBanner, inputCls, linkCls, PageHeader, Spinner, WarningBanner } from "@/components/ui";
import { api, toApiError, type ApiError } from "@/lib/api";

const MAX_SOURCES = 5;
const MIN_SOURCES = 2;
const MAX_FILE_BYTES = 20 * 1024 * 1024;

function isPdf(f: File): boolean {
  return f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf");
}

function validUrl(raw: string): boolean {
  try {
    const u = new URL(raw);
    return (u.protocol === "http:" || u.protocol === "https:") && u.hostname.length > 0;
  } catch {
    return false;
  }
}

function formatSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export default function NewInvestigationPage() {
  const router = useRouter();
  const fileInput = useRef<HTMLInputElement>(null);

  const [title, setTitle] = useState("");
  const [topic, setTopic] = useState("");
  const [notes, setNotes] = useState("");
  const [urls, setUrls] = useState<string[]>(["", ""]);
  const [files, setFiles] = useState<File[]>([]);
  const [fileErrors, setFileErrors] = useState<string[]>([]);

  const [submitting, setSubmitting] = useState(false);
  const [step, setStep] = useState<string | null>(null);
  const [failure, setFailure] = useState<{ error: ApiError; step: string } | null>(null);
  // Progress of a partially completed submission, so a retry resumes instead of duplicating.
  const [createdId, setCreatedId] = useState<string | null>(null);
  const [urlsAdded, setUrlsAdded] = useState(false);
  const [filesAdded, setFilesAdded] = useState(false);

  const cleanUrls = urls.map((u) => u.trim()).filter(Boolean);
  const total = cleanUrls.length + files.length;
  const badUrls = cleanUrls.filter((u) => !validUrl(u));
  const dupUrls = cleanUrls.length !== new Set(cleanUrls).size;
  // Once the investigation exists its details are fixed; sources stay editable until their step succeeds,
  // so a rejected URL (e.g. unsafe) can be corrected before retrying.
  const detailsLocked = submitting || createdId !== null;
  const urlsLocked = submitting || urlsAdded;
  const filesLocked = submitting || filesAdded;

  const problems: string[] = [];
  if (!title.trim()) problems.push("Enter a title.");
  if (!topic.trim()) problems.push("Enter a topic.");
  if (total < MIN_SOURCES) problems.push(`Add at least ${MIN_SOURCES} sources (URLs or PDFs).`);
  if (total > MAX_SOURCES) problems.push(`Use at most ${MAX_SOURCES} sources in total.`);
  if (badUrls.length > 0) problems.push("Every URL must start with http:// or https://.");
  if (dupUrls) problems.push("Remove duplicate URLs.");

  function setUrl(i: number, v: string) {
    setUrls((prev) => prev.map((u, idx) => (idx === i ? v : u)));
  }

  function onPickFiles(list: FileList | null) {
    if (!list) return;
    const errs: string[] = [];
    const next = [...files];
    for (const f of Array.from(list)) {
      if (!isPdf(f)) {
        errs.push(`${f.name}: only PDF files are supported.`);
      } else if (f.size > MAX_FILE_BYTES) {
        errs.push(`${f.name}: ${formatSize(f.size)} exceeds the 20 MB limit.`);
      } else if (f.size === 0) {
        errs.push(`${f.name}: the file is empty.`);
      } else if (next.some((x) => x.name === f.name && x.size === f.size)) {
        errs.push(`${f.name}: already added.`);
      } else {
        next.push(f);
      }
    }
    setFiles(next);
    setFileErrors(errs);
    if (fileInput.current) fileInput.current.value = "";
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (problems.length > 0 || submitting) return;
    setSubmitting(true);
    setFailure(null);
    let current = "Creating investigation";
    try {
      let id = createdId;
      if (!id) {
        setStep(current);
        const inv = await api.createInvestigation({
          title: title.trim(),
          topic: topic.trim(),
          ...(notes.trim() ? { description: notes.trim() } : {}),
        });
        id = inv.id;
        setCreatedId(id);
      }
      if (cleanUrls.length > 0 && !urlsAdded) {
        current = "Adding source URLs";
        setStep(current);
        await api.addSources(id, cleanUrls);
        setUrlsAdded(true);
      }
      if (files.length > 0 && !filesAdded) {
        current = "Uploading PDF files";
        setStep(current);
        await api.uploadFiles(id, files);
        setFilesAdded(true);
      }
      router.push(`/investigations/${id}`);
    } catch (err) {
      setFailure({ error: toApiError(err), step: current });
      setSubmitting(false);
      setStep(null);
    }
  }

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title="New investigation" back={{ href: "/investigations", label: "All investigations" }} />

      <form onSubmit={onSubmit} noValidate className="space-y-6">
        <Card>
          <h2 className="mb-4 text-lg font-semibold text-slate-900">Details</h2>
          <div className="space-y-4">
            <div>
              <label htmlFor="title" className="mb-1 block text-sm font-medium text-slate-900">
                Title <span aria-hidden="true">*</span>
              </label>
              <input id="title" className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required disabled={detailsLocked} />
            </div>
            <div>
              <label htmlFor="topic" className="mb-1 block text-sm font-medium text-slate-900">
                Topic <span aria-hidden="true">*</span>
              </label>
              <input
                id="topic"
                className={inputCls}
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                maxLength={300}
                required
                aria-describedby="topic-help"
                disabled={detailsLocked}
              />
              <p id="topic-help" className="mt-1 text-xs text-slate-700">
                What the sources are about, for example &ldquo;Battery life of the X200 phone&rdquo;.
              </p>
            </div>
            <div>
              <label htmlFor="notes" className="mb-1 block text-sm font-medium text-slate-900">
                Notes <span className="font-normal text-slate-700">(optional)</span>
              </label>
              <textarea id="notes" className={inputCls} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} disabled={detailsLocked} />
            </div>
          </div>
        </Card>

        <Card>
          <div className="mb-1 flex items-baseline justify-between gap-3">
            <h2 className="text-lg font-semibold text-slate-900">Sources</h2>
            <p className={`text-sm ${total > MAX_SOURCES ? "font-semibold text-rose-800" : "text-slate-700"}`} aria-live="polite">
              {total} of {MAX_SOURCES} used
            </p>
          </div>
          <p className="mb-4 text-sm text-slate-700">
            Add {MIN_SOURCES} to {MAX_SOURCES} sources in total, as web URLs, PDF files, or both.
          </p>

          <fieldset disabled={urlsLocked} className="space-y-2">
            <legend className="mb-1 text-sm font-medium text-slate-900">Web page URLs</legend>
            {urls.map((u, i) => {
              const invalid = u.trim() !== "" && !validUrl(u.trim());
              return (
                <div key={i} className="flex items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <label htmlFor={`url-${i}`} className="sr-only">
                      Source URL {i + 1}
                    </label>
                    <input
                      id={`url-${i}`}
                      type="url"
                      inputMode="url"
                      placeholder="https://example.com/article"
                      className={`${inputCls} ${invalid ? "border-rose-600" : ""}`}
                      value={u}
                      onChange={(e) => setUrl(i, e.target.value)}
                      aria-invalid={invalid}
                      aria-describedby={invalid ? `url-err-${i}` : undefined}
                    />
                    {invalid && (
                      <p id={`url-err-${i}`} className="mt-1 text-xs text-rose-800">
                        Enter a full URL starting with http:// or https://
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    className={btnSecondary}
                    onClick={() => setUrls((prev) => (prev.length > 1 ? prev.filter((_, idx) => idx !== i) : [""]))}
                    aria-label={`Remove URL ${i + 1}`}
                  >
                    Remove
                  </button>
                </div>
              );
            })}
            <button
              type="button"
              className={btnSecondary}
              onClick={() => setUrls((prev) => [...prev, ""])}
              disabled={urls.length + files.length >= MAX_SOURCES}
            >
              Add another URL
            </button>
          </fieldset>

          <fieldset disabled={filesLocked} className="mt-6">
            <legend className="mb-1 text-sm font-medium text-slate-900">PDF files</legend>
            <label htmlFor="pdfs" className="sr-only">
              Choose PDF files
            </label>
            <input
              id="pdfs"
              ref={fileInput}
              type="file"
              accept="application/pdf,.pdf"
              multiple
              onChange={(e) => onPickFiles(e.target.files)}
              aria-describedby="pdf-help"
              className="block w-full text-sm text-slate-800 file:mr-3 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-3 file:py-2 file:text-sm file:font-semibold file:text-slate-800 hover:file:bg-slate-50"
            />
            <p id="pdf-help" className="mt-1 text-xs text-slate-700">
              PDF only, up to 20 MB each. Scanned PDFs without selectable text cannot be analyzed.
            </p>
            {fileErrors.length > 0 && (
              <ul role="alert" className="mt-2 space-y-1 text-sm text-rose-800">
                {fileErrors.map((m) => (
                  <li key={m} className="break-words">{m}</li>
                ))}
              </ul>
            )}
            {files.length > 0 && (
              <ul className="mt-3 divide-y divide-slate-200 rounded-md border border-slate-200">
                {files.map((f, i) => (
                  <li key={`${f.name}-${f.size}`} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                    <span className="min-w-0 break-all">
                      {f.name} <span className="text-slate-700">({formatSize(f.size)})</span>
                    </span>
                    <button
                      type="button"
                      className={btnSecondary}
                      onClick={() => setFiles((prev) => prev.filter((_, idx) => idx !== i))}
                      aria-label={`Remove ${f.name}`}
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
        </Card>

        {failure && (
          <div className="space-y-3">
            <ErrorBanner error={failure.error} title={`${failure.step} failed`} />
            {createdId && (
              <WarningBanner>
                The investigation was created but is incomplete. You can retry the failed step below, or{" "}
                <Link href={`/investigations/${createdId}`} className={linkCls}>
                  open the investigation
                </Link>{" "}
                and continue from there.
              </WarningBanner>
            )}
          </div>
        )}

        {problems.length > 0 && !createdId && (
          <ul className="list-disc space-y-0.5 pl-5 text-sm text-slate-700" aria-live="polite">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" className={btnPrimary} disabled={problems.length > 0 || submitting}>
            {createdId ? "Retry" : "Create investigation"}
          </button>
          {submitting && step && <Spinner label={`${step}...`} />}
        </div>
      </form>
    </div>
  );
}
