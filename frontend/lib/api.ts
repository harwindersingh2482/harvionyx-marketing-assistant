// Thin fetch wrapper around the FastAPI backend. Token lives in localStorage.

const TOKEN_KEY = "hx_token";

// Unset → local dev backend. "/" (desktop EXE build) → "" → same origin as the page.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage blocked: session lasts until reload */
  }
}

/** Shown whenever the page cannot talk to the app at all (closed app, lost network). */
export const CONNECTION_ERROR =
  "Can't reach the Harvionyx app. Check for its icon near the clock (bottom-right of your screen). If it isn't there, start Harvionyx again from the Start menu or desktop, then reload this page.";

/** Plain-English text for an HTTP status that came back without a readable reason. */
export function statusMessage(status: number): string {
  if (status === 401) return "Please sign in again.";
  if (status === 403) return "You don't have permission to do that.";
  if (status === 404) return "That item no longer exists. It may have been removed.";
  if (status === 413) return "That file is too big.";
  if (status === 429) return "Too many tries in a short time. Please wait a few minutes and try again.";
  if (status === 503) return "The app is busy with a background task. Please try again in a moment.";
  if (status >= 500) return `Something went wrong inside the app (error ${status}). Please try again in a minute.`;
  return `That didn't work (error ${status}). Please try again.`;
}

const NETWORK_FAILURE = /failed to fetch|networkerror|network request failed|load failed|fetch failed/i;

/**
 * One plain sentence for any error, safe to show the owner.
 * Connection failures get the "is the app running?" message; raw JSON or HTML never leaks through.
 */
export function friendlyError(error: unknown): string {
  if (!error) return "";
  if (error instanceof ApiError) {
    if (error.status === 0) return CONNECTION_ERROR;
    return looksRaw(error.message) ? statusMessage(error.status) : error.message;
  }
  const msg = error instanceof Error ? error.message : typeof error === "string" ? error : "";
  if (NETWORK_FAILURE.test(msg)) return CONNECTION_ERROR;
  if (!msg.trim() || looksRaw(msg)) return "Something went wrong. Please try again.";
  return msg;
}

function looksRaw(msg: string): boolean {
  const t = msg.trim();
  return /^[[{<]/.test(t) || /Traceback|Exception:|Error:\s*\w+Error/.test(t);
}

/** Turn a FastAPI error body into one readable sentence. */
export function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d) => {
          const loc = Array.isArray(d?.loc) ? d.loc.filter((x: unknown) => x !== "body").join(".") : "";
          const msg = String(d?.msg ?? "invalid").replace(/^Value error, /, "");
          return loc ? `${loc}: ${msg}` : msg;
        })
        .join("; ");
    }
  }
  return fallback;
}

type Options = { method?: string; body?: unknown; form?: FormData; auth?: boolean };

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token && opts.auth !== false) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { method: opts.method ?? (body ? "POST" : "GET"), headers, body });
  } catch {
    throw new ApiError(0, CONNECTION_ERROR);
  }
  if (res.status === 401 && opts.auth !== false) {
    setToken(null);
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.assign("/login/");
    }
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) throw new ApiError(res.status, errorMessage(data, statusMessage(res.status)));
  return data as T;
}
