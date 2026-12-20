"use client";

import { useState } from "react";
import { api, ApiError, type Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { useApi } from "@/lib/useApi";
import { ago, date, km, WORD_TONE } from "@/lib/format";
import { Button, Card, ErrorNote } from "@/components/ui";
import { Badge } from "@/components/Badge";

type Scan = Schemas["ScanOut"];
type Weekly = Schemas["WeeklyReportOut"];

type ScanReport = {
  codes: Record<"stored" | "pending" | "permanent", { code: string; meaning: string | null }[]>;
  readiness: { mil: boolean; incomplete: string[] } | null;
  codes_cleared: { km_since_clear: number; recently: boolean } | null;
  battery: { voltage_now: number | null; resting_v: number | null; charging_v_idle: number | null };
  mode06: { tests: number; failing: number } | null;
};

type WeeklyContent = {
  score: number;
  band: string;
  score_change: number | null;
  km: number;
  trips: number;
  open_alerts: { what: string; tier: string }[];
  alerts_resolved: string[];
  services_due: { service: string; status: string; due_date: string | null }[];
  tip: string;
};

const STEP: Record<string, string> = {
  queued: "Waiting for the device. If the car is parked, it runs on the next drive.",
  sent: "The device is reading the car now…",
  done: "Done",
  failed: "The device couldn't finish the scan.",
};

const v = (x: number | null, u: string) => (x == null ? "—" : `${x} ${u}`);

function ScanResult({ r }: { r: ScanReport }) {
  const codes = [...r.codes.stored, ...r.codes.pending, ...r.codes.permanent];
  return (
    <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm" data-testid="scan-report">
      <dt className="text-slate-500">Fault codes</dt>
      <dd>{codes.length ? [...new Set(codes.map((c) => c.code))].join(", ") : "None"}</dd>
      <dt className="text-slate-500">Engine light</dt>
      <dd>{r.readiness ? (r.readiness.mil ? "On" : "Off") : "—"}</dd>
      <dt className="text-slate-500">Self-tests not finished</dt>
      <dd>{r.readiness ? (r.readiness.incomplete.length ? r.readiness.incomplete.join(", ") : "None") : "—"}</dd>
      <dt className="text-slate-500">Codes recently cleared</dt>
      <dd>{r.codes_cleared ? (r.codes_cleared.recently ? `Yes, ${km(r.codes_cleared.km_since_clear)} ago` : "No") : "—"}</dd>
      <dt className="text-slate-500">Battery</dt>
      <dd>
        {v(r.battery.voltage_now, "V")} now · resting {v(r.battery.resting_v, "V")} · charging {v(r.battery.charging_v_idle, "V")}
      </dd>
      {r.mode06 && (
        <>
          <dt className="text-slate-500">Self-test results</dt>
          <dd>
            {r.mode06.tests} tests, {r.mode06.failing} failing
          </dd>
        </>
      )}
    </dl>
  );
}

/** PRD 6.5: a used-car check on demand. The device answers on its next upload. */
function QuickScan({ id, canManage }: { id: string; canManage: boolean }) {
  const list = useApi<Scan[]>(`/vehicles/${id}/health-scans`, {
    pollMs: (d) => (d?.[0] && ["queued", "sent"].includes(d[0].status) ? 5000 : null),
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const last = list.data?.[0];
  const waiting = !!last && ["queued", "sent"].includes(last.status);
  // The list is a summary; the report itself comes with the single scan.
  const detail = useApi<Scan>(last?.status === "done" ? `/vehicles/${id}/health-scans/${last.id}` : null);

  async function start() {
    setBusy(true);
    setError("");
    try {
      await api(`/vehicles/${id}/health-scans`, { method: "POST" });
      await list.reload();
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409 ? err.detail : (err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <h2 className="text-lg font-semibold">Quick Health Scan</h2>
      <p className="text-sm text-slate-600">Codes, self-tests, battery and charging in one go. Handy before buying or selling a car.</p>
      {canManage && (
        <Button onClick={start} disabled={busy || waiting} className="mt-3">
          {waiting ? "Scan in progress…" : "Run a scan"}
        </Button>
      )}
      <ErrorNote>{error}</ErrorNote>
      {last && (
        <div className="mt-3 border-t border-slate-100 pt-3">
          <p className="text-sm" data-testid="scan-status">
            <span className="font-medium">Latest scan</span> · asked {ago(last.requested_at)}: {STEP[last.status] ?? last.status}
          </p>
          {last.status === "done" && detail.data?.report && <ScanResult r={detail.data.report as unknown as ScanReport} />}
        </div>
      )}
    </Card>
  );
}

function WeeklyCard({ w }: { w: Weekly }) {
  const r = w.report as unknown as WeeklyContent;
  return (
    <li className="py-3" data-testid="weekly">
      <div className="flex items-center justify-between">
        <p className="font-medium">Week of {date(w.week_start)}</p>
        <p className="font-semibold">
          {r.score}
          {r.score_change != null && r.score_change !== 0 && (
            <span className={r.score_change > 0 ? "text-green-700" : "text-red-700"}>
              {" "}
              ({r.score_change > 0 ? "+" : ""}
              {r.score_change})
            </span>
          )}
        </p>
      </div>
      <p className="text-sm text-slate-600">
        {km(r.km)} over {r.trips} trips · {r.band}
      </p>
      {r.open_alerts.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1">
          {r.open_alerts.map((a) => (
            <Badge key={a.what} t={WORD_TONE[a.tier] ?? "unknown"}>
              {a.what}
            </Badge>
          ))}
        </div>
      )}
      {r.services_due.length > 0 && (
        <p className="mt-1 text-sm">Services due: {r.services_due.map((s) => s.service).join(", ")}</p>
      )}
      {r.tip && <p className="mt-1 text-sm text-slate-600">Tip: {r.tip}</p>}
    </li>
  );
}

export default function ReportsPage() {
  const { id, canManage } = useCar();
  const weekly = useApi<Weekly[]>(`/vehicles/${id}/reports/weekly?limit=12`);
  return (
    <div className="space-y-4">
      <QuickScan id={id} canManage={canManage} />
      <Card>
        <h2 className="text-lg font-semibold">Weekly reports</h2>
        <ErrorNote>{weekly.error?.detail}</ErrorNote>
        {weekly.data?.length === 0 && <p className="text-sm text-slate-600">The first report arrives on Monday morning.</p>}
        <ul className="divide-y divide-slate-100">{weekly.data?.map((w) => <WeeklyCard key={w.week_start} w={w} />)}</ul>
      </Card>
    </div>
  );
}
