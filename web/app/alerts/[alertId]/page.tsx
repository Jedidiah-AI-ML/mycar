"use client";

import { Suspense, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api, type Schemas } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { ErrorNote } from "@/components/ui";
import { RequireAuth } from "@/components/RequireAuth";

/** Push notifications link here: they carry no car ID (no personal data), so find the car. */
function FindAlert() {
  const router = useRouter();
  const alertId = String(useParams<{ alertId: string }>().alertId);
  const fleet = useApi<Schemas["FleetCar"][]>("/fleet");
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    if (!fleet.data) return;
    let stop = false;
    (async () => {
      for (const c of fleet.data!) {
        const ok = await api(`/vehicles/${c.vehicle_id}/alerts/${alertId}`).then(() => true, () => false);
        if (stop) return;
        if (ok) return router.replace(`/cars/${c.vehicle_id}/alerts/${alertId}`);
      }
      if (!stop) setMissing(true);
    })();
    return () => {
      stop = true;
    };
  }, [fleet.data, alertId, router]);
  if (missing) return <ErrorNote>This alert isn&apos;t on any car shared with you.</ErrorNote>;
  return <p className="text-slate-500">Opening the alert…</p>;
}

export default function AlertRedirect() {
  return (
    <RequireAuth>
      <Suspense fallback={<p className="text-slate-500">Loading…</p>}>
        <FindAlert />
      </Suspense>
    </RequireAuth>
  );
}
