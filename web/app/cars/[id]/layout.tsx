import { Suspense, type ReactNode } from "react";
import { CarHeader } from "@/components/CarHeader";
import { RequireAuth } from "@/components/RequireAuth";

// The pages render (and show "Loading…") straight away; their data calls wait for sign-in
// themselves (useApi), so only the header is gated. Gating the page too would hide it from
// Next's instant-navigation check.
export default function CarLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <RequireAuth>
        <Suspense fallback={<p className="mb-5 text-slate-500">Loading…</p>}>
          <CarHeader />
        </Suspense>
      </RequireAuth>
      <Suspense fallback={<p className="text-slate-500">Loading…</p>}>{children}</Suspense>
    </>
  );
}
