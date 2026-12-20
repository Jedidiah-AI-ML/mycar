"use client";

import type { ReactNode } from "react";
import { useAuth } from "@/lib/auth";
import { RedirectIf } from "./RedirectIf";

/** App pages: send guests to the login page; render nothing until we know. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { ready, signedIn } = useAuth();
  return (
    <>
      <RedirectIf signedIn={false} to="/login" />
      {ready && signedIn ? children : <p className="text-slate-500">Loading…</p>}
    </>
  );
}
