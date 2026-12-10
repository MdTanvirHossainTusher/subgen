// Small fetch wrapper: same-origin /api calls with the CSRF header and readable errors.

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function detail(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d) && d.length && typeof d[0] === "object" && d[0] && "msg" in d[0]) {
      return String((d[0] as { msg: string }).msg).replace(/^Value error, /, "");
    }
  }
  if (status === 413) return "That file is too large.";
  if (status >= 500) return "The server had a problem. Please try again.";
  return `Request failed (${status}).`;
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Requested-With", "subgen");
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  const res = await fetch(path, { ...init, headers, body, credentials: "same-origin" });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, detail(data, res.status));
  return data as T;
}

/** Upload with progress (fetch has no upload progress). Resolves with the parsed JSON body. */
export function uploadWithProgress<T>(path: string, form: FormData, onProgress: (fraction: number) => void,
                                      signal?: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    xhr.setRequestHeader("X-Requested-With", "subgen");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let data: unknown = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as T);
      else reject(new ApiError(xhr.status, detail(data, xhr.status)));
    };
    xhr.onerror = () => reject(new ApiError(0, "Network error while uploading."));
    xhr.onabort = () => reject(new ApiError(0, "Upload canceled."));
    signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(form);
  });
}

export type User = {
  id: string;
  email: string;
  name: string;
  email_verified: boolean;
  has_password: boolean;
  plan: "free" | "pro";
  subscription_status: string | null;
  current_period_end: string | null;
  minutes_used: number;
  minutes_quota: number;
  max_active_jobs: number;
  is_admin: boolean;
};

export type PublicConfig = {
  version: string;
  oauth_providers: string[];
  require_email_verification: boolean;
  billing_enabled: boolean;
  pro_price_label: string;
  pro_monthly_minutes: number;
  free_max_active_jobs: number;
  pro_max_active_jobs: number;
  max_upload_mb: number;
  donate_url: string;
  author: { name: string; linkedin: string; github: string; website: string };
  company: { name: string; url: string };
};

export type ModelInfo = {
  id: string;
  label: string;
  provider: string;
  engine: string;
  description: string;
  byok: boolean;
  hosted: boolean;
  deprecated: boolean;
  hosted_available: boolean;
  key_help: string;
};

export type Job = {
  id: string;
  filename: string;
  model: string;
  hosted: boolean;
  status: string;
  progress: number;
  duration: number;
  chunks_total: number;
  chunks_done: number;
  srt_ready: boolean;
  error: string | null;
  size_bytes: number;
  can_retry: boolean;
  created_at: string | null;
  finished_at: string | null;
};
