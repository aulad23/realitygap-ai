import type {
  Claim,
  Classification,
  CreateInvestigationBody,
  CurrentOrganization,
  Finding,
  FindingDetail,
  Health,
  Investigation,
  InvestigationDetail,
  Job,
  Page,
  Report,
  Review,
  ReviewBody,
  RunJobResponse,
  Source,
} from "@/types/api";

export const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000/api/v1"
).replace(/\/+$/, "");

/** Typed error for every failed API interaction (HTTP error, network failure, bad payload). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;

  constructor(status: number, code: string, message: string, requestId: string | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export function toApiError(e: unknown): ApiError {
  if (e instanceof ApiError) return e;
  const message = e instanceof Error ? e.message : "Unexpected error";
  return new ApiError(0, "client_error", message, null);
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null;
}

async function parseError(res: Response): Promise<ApiError> {
  const headerId = res.headers.get("X-Request-ID");
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (isRecord(body) && isRecord(body.error)) {
    const { code, message, request_id } = body.error;
    return new ApiError(
      res.status,
      typeof code === "string" ? code : `http_${res.status}`,
      typeof message === "string" ? message : res.statusText || "Request failed",
      typeof request_id === "string" ? request_id : headerId,
    );
  }
  return new ApiError(
    res.status,
    `http_${res.status}`,
    res.statusText || `Request failed with status ${res.status}`,
    headerId,
  );
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...(init.headers ?? {}) },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      0,
      "network_error",
      `Cannot reach the RealityGap API at ${API_BASE}. Check that the backend is running.`,
      null,
    );
  }
  if (!res.ok) throw await parseError(res);
  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError(
      res.status,
      "invalid_response",
      "The API returned a response that is not valid JSON.",
      res.headers.get("X-Request-ID"),
    );
  }
}

function jsonBody(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

function query(params: Record<string, string | number | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export const PAGE_SIZE = 50;

const enc = encodeURIComponent;

export const api = {
  health: () => request<Health>("/health"),
  currentOrganization: () => request<CurrentOrganization>("/organizations/current"),

  createInvestigation: (body: CreateInvestigationBody) =>
    request<Investigation>("/investigations", jsonBody(body)),
  listInvestigations: (limit = 20, offset = 0) =>
    request<Page<Investigation>>(`/investigations${query({ limit, offset })}`),
  getInvestigation: (id: string) => request<InvestigationDetail>(`/investigations/${enc(id)}`),

  addSources: (id: string, urls: string[]) =>
    request<{ items: Source[] }>(`/investigations/${enc(id)}/sources`, jsonBody({ urls })),
  uploadFiles: (id: string, files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f);
    // Content-Type is deliberately not set: the browser adds the multipart boundary.
    return request<{ items: Source[] }>(`/investigations/${enc(id)}/files`, {
      method: "POST",
      body: form,
    });
  },
  run: (id: string) =>
    request<RunJobResponse>(`/investigations/${enc(id)}/run`, { method: "POST" }),
  getJob: (jobId: string) => request<Job>(`/jobs/${enc(jobId)}`),

  listClaims: (id: string, limit = PAGE_SIZE, offset = 0) =>
    request<Page<Claim>>(`/investigations/${enc(id)}/claims${query({ limit, offset })}`),
  listFindings: (
    id: string,
    opts: { findingType?: Classification; limit?: number; offset?: number } = {},
  ) =>
    request<Page<Finding>>(
      `/investigations/${enc(id)}/findings${query({
        finding_type: opts.findingType,
        limit: opts.limit ?? PAGE_SIZE,
        offset: opts.offset ?? 0,
      })}`,
    ),
  getFinding: (id: string) => request<FindingDetail>(`/findings/${enc(id)}`),
  reviewFinding: (id: string, body: ReviewBody) =>
    request<Review>(`/findings/${enc(id)}/review`, jsonBody(body)),
  getReport: (id: string) => request<Report>(`/investigations/${enc(id)}/report`),
};

/** Fetch every page of a paginated endpoint. */
export async function fetchAll<T>(
  fetchPage: (limit: number, offset: number) => Promise<Page<T>>,
): Promise<T[]> {
  const items: T[] = [];
  let offset = 0;
  for (;;) {
    const page = await fetchPage(PAGE_SIZE, offset);
    items.push(...page.items);
    offset += page.items.length;
    if (page.items.length === 0 || offset >= page.total) break;
  }
  return items;
}
