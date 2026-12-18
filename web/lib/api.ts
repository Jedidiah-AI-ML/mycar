/**
 * The browser's only way to the API. Everything goes to `/api/*` on our own origin, which
 * Next.js proxies to FastAPI (ADR-018).
 *
 * - The access token lives in memory only; the refresh token is an httpOnly cookie the
 *   page can't read. A 401 triggers one silent refresh (shared by concurrent calls).
 * - Reads (GET) retry with backoff on network errors and 502/503/504: Render's free plan
 *   sleeps, and a cold start takes about a minute (ADR-019).
 * - Writes are never retried blindly (a lost response could mean it already happened).
 *   Instead, after a quiet spell we first wake the server with `GET /health` (no DB, safe
 *   to repeat), so the write itself lands on a warm server. This matters most for
 *   `/auth/refresh`: replaying a rotated refresh token ends every session by design.
 */
import type { components } from "./api-types";

export type Schemas = components["schemas"];

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
    public body?: unknown,
  ) {
    super(detail);
  }
}

type Method = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
type Options = { method?: Method; body?: unknown; auth?: boolean; signal?: AbortSignal };

const BASE = "/api";
const WEB_HEADER = { "X-AutoCare-Client": "web" };
const RETRY_STATUS = new Set([502, 503, 504]);

/** Tunables, exported for tests. SEED - validate (W2-ish): cover a ~60 s cold start. */
export const config = {
  retryDelaysMs: [1000, 2000, 4000, 8000, 15000, 30000],
  warmForMs: 10 * 60_000, // after a successful contact, assume the server is awake this long
  sleep: (ms: number) => new Promise<void>((r) => setTimeout(r, ms)),
  now: () => Date.now(),
};

let accessToken: string | null = null;
let lastContact = 0;
let refreshing: Promise<boolean> | null = null;
let waking: Promise<void> | null = null;

type Listener = (s: { signedIn: boolean; waking: boolean }) => void;
const listeners = new Set<Listener>();
let wakingNow = false;

function emit() {
  for (const l of listeners) l({ signedIn: accessToken !== null, waking: wakingNow });
}

/** Subscribe to sign-in and "server waking up" changes. Returns the unsubscribe. */
export function subscribe(l: Listener): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function isSignedIn() {
  return accessToken !== null;
}

function setToken(t: string | null) {
  const changed = (t === null) !== (accessToken === null);
  accessToken = t;
  if (changed) emit();
}

function setWaking(w: boolean) {
  if (w !== wakingNow) {
    wakingNow = w;
    emit();
  }
}

async function detailOf(res: Response): Promise<{ detail: string; body: unknown }> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* not JSON */
  }
  const d = (body as { detail?: unknown } | null)?.detail;
  const detail =
    typeof d === "string"
      ? d
      : Array.isArray(d) && d[0]?.msg
        ? String(d[0].msg)
        : res.statusText || `HTTP ${res.status}`;
  return { detail, body };
}

/** One fetch to our proxy. Network errors become status 0. */
async function send(path: string, method: Method, body: unknown, auth: boolean, signal?: AbortSignal) {
  const headers: Record<string, string> = { ...WEB_HEADER };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (auth && accessToken) headers.Authorization = `Bearer ${accessToken}`;
  try {
    const res = await fetch(BASE + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      signal,
    });
    if (res.status < 500) lastContact = config.now();
    return res;
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    return null;
  }
}

/** GET with backoff while the server is unreachable or starting. */
async function sendWithRetry(path: string, auth: boolean, signal?: AbortSignal) {
  let res = await send(path, "GET", undefined, auth, signal);
  for (const delay of config.retryDelaysMs) {
    if (res && !RETRY_STATUS.has(res.status)) break;
    setWaking(true);
    await config.sleep(delay);
    res = await send(path, "GET", undefined, auth, signal);
  }
  setWaking(false);
  return res;
}

/** Make sure the server is up before a write, if we haven't heard from it lately. */
export async function ensureAwake(): Promise<void> {
  if (config.now() - lastContact < config.warmForMs) return;
  waking ??= (async () => {
    const res = await sendWithRetry("/health", false);
    if (!res || !res.ok) throw new ApiError(res?.status ?? 0, "The server isn't answering. Try again in a minute.");
  })().finally(() => {
    waking = null;
  });
  return waking;
}

/** Trade the refresh cookie for a new access token. One at a time; true if signed in. */
export function refresh(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      await ensureAwake();
      const res = await send("/auth/refresh", "POST", {}, false);
      if (res?.ok) {
        const t = (await res.json()) as Schemas["TokenPair"];
        setToken(t.access_token);
        return true;
      }
      if (res && (res.status === 401 || res.status === 403)) setToken(null);
      return false;
    } catch {
      return false;
    }
  })().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

/** Call the API. Throws ApiError for any non-2xx answer; returns undefined for 204. */
export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const method = opts.method ?? "GET";
  const auth = opts.auth ?? true;
  const go = async () => {
    if (method === "GET") return sendWithRetry(path, auth, opts.signal);
    await ensureAwake();
    return send(path, method, opts.body, auth, opts.signal);
  };
  let res = await go();
  if (res?.status === 401 && auth && (await refresh())) res = await go();
  if (!res) throw new ApiError(0, "No connection. Check your network and try again.");
  if (res.status === 401 && auth) setToken(null);
  if (!res.ok) {
    const { detail, body } = await detailOf(res);
    throw new ApiError(res.status, detail, body);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Log in; the API puts the refresh token in the cookie, we keep the access token. */
export async function login(email: string, password: string): Promise<void> {
  const t = await api<Schemas["TokenPair"]>("/auth/login", {
    method: "POST",
    body: { email, password },
    auth: false,
  });
  setToken(t.access_token);
}

/** Log out: revoke the refresh token server-side and clear the cookie. */
export async function logout(): Promise<void> {
  try {
    await api<void>("/auth/logout", { method: "POST", body: {}, auth: false });
  } finally {
    setToken(null);
  }
}

/** For tests only. */
export function _reset() {
  accessToken = null;
  lastContact = 0;
  refreshing = null;
  waking = null;
  wakingNow = false;
  listeners.clear();
}
