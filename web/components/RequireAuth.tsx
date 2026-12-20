"use client";

import type { ReactNode } from "react";
import { useAuth } from "@/lib/auth";
import { RedirectIf } from "./RedirectIf";

// Come back here after logging in (e.g. a push notification's alert link).
const toLogin = () => `/login?next=${encodeURIComponent(location.pathname + location.search)}`;

/** App pages: send guests to the login page; render nothing until we know. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { ready, signedIn } = useAuth();
  return (
    <>
      <RedirectIf signedIn={false} to={toLogin} />
      {ready && signedIn ? children : <p className="text-slate-500">Loading…</p>}
    </>
  );
}
