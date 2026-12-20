"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { useAuth } from "./auth";

/**
 * Stale-while-revalidate: show the last copy at once (kept in memory per path for this
 * tab), fetch a fresh one in the background, swap it in. On slow 3G the screen never sits
 * blank while revisiting a car.
 */
const cache = new Map<string, unknown>();

export type ApiState<T> = {
  data: T | undefined;
  error: ApiError | null;
  reload: () => Promise<void>;
};

type Poll<T> = number | null | ((data: T | undefined) => number | null);

export function useApi<T>(path: string | null, opts: { pollMs?: Poll<T> } = {}): ApiState<T> {
  const { ready, signedIn } = useAuth();
  const [data, setData] = useState<T | undefined>(() => (path ? (cache.get(path) as T) : undefined));
  // A new path: show its cached copy (if any) right away, during render (no effect needed).
  const [shownPath, setShownPath] = useState(path);
  if (path !== shownPath) {
    setShownPath(path);
    setData(path ? (cache.get(path) as T) : undefined);
  }
  const [error, setError] = useState<ApiError | null>(null);
  const live = useRef(true);

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      cache.set(path, d);
      if (live.current) {
        setData(d);
        setError(null);
      }
    } catch (e) {
      if (live.current) setError(e instanceof ApiError ? e : new ApiError(0, (e as Error).message));
    }
  }, [path]);

  useEffect(() => {
    live.current = true;
    const t = ready && signedIn && path ? setTimeout(() => void reload(), 0) : undefined;
    return () => {
      live.current = false;
      clearTimeout(t);
    };
  }, [ready, signedIn, path, reload]);

  // Poll only while the tab is visible (a hidden tab must not keep the DB awake, ADR-008).
  const pollMs = typeof opts.pollMs === "function" ? opts.pollMs(data) : (opts.pollMs ?? null);
  useEffect(() => {
    if (!pollMs || !ready || !signedIn) return;
    const id = setInterval(() => {
      if (document.visibilityState === "visible") void reload();
    }, pollMs);
    return () => clearInterval(id);
  }, [pollMs, ready, signedIn, reload]);

  return { data, error, reload };
}

/** Forget cached copies after a write, so the next screen shows fresh data. */
export function invalidate(prefix: string) {
  for (const k of cache.keys()) if (k.startsWith(prefix)) cache.delete(k);
}
