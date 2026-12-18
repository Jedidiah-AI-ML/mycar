"use client";

import { useAuth } from "@/lib/auth";

/** Render's free plan sleeps after 15 quiet minutes; waking takes about a minute (ADR-019). */
export function WakingBanner() {
  const { waking } = useAuth();
  if (!waking) return null;
  return (
    <div role="status" className="bg-amber-100 px-4 py-2 text-center text-sm text-amber-900">
      Waking up the server. This can take up to a minute after a quiet spell…
    </div>
  );
}
