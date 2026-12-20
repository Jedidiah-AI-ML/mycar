"use client";

import { useSyncExternalStore } from "react";

/** Where to go after logging in. Same-site paths only, so a link can't bounce people elsewhere. */
export function safeNext(raw: string | null | undefined): string {
  return raw && raw.startsWith("/") && !raw.startsWith("//") && !raw.includes("\\") ? raw : "/garage";
}

/** Read in effects and event handlers (not during render: the server has no URL query). */
export function nextFromUrl(): string {
  return safeNext(new URLSearchParams(window.location.search).get("next"));
}

/** `?next=…` to carry along between the log-in and sign-up pages ("" on the server). */
export function useNextQuery(): string {
  return useSyncExternalStore(
    () => () => {},
    () => {
      const n = new URLSearchParams(window.location.search).get("next");
      return n && safeNext(n) === n ? `?next=${encodeURIComponent(n)}` : "";
    },
    () => "",
  );
}
