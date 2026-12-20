"use client";

import Link from "next/link";
import type { Schemas } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { ago, bytes } from "@/lib/format";
import { Card, ErrorNote } from "@/components/ui";
import { RequireAuth } from "@/components/RequireAuth";

type Overview = Schemas["AdminOverview"];

/** Q6: one read-only screen for the operator. The API answers non-admins 404 (admin routes stay unadvertised). */
function Admin() {
  const o = useApi<Overview>("/admin/overview");
  if (o.error) return <ErrorNote>{[403, 404].includes(o.error.status) ? "This page is for AutoCare admins." : o.error.detail}</ErrorNote>;
  const d = o.data;
  if (!d) return <p className="text-slate-500">Loading…</p>;
  const pct = d.llm_budget_usd ? Math.round((d.llm_month_usd / d.llm_budget_usd) * 100) : 0;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-3">
        <Card>
          <p className="text-sm text-slate-500">LLM spend this month</p>
          <p className="text-2xl font-semibold" data-testid="llm-spend">
            ${d.llm_month_usd.toFixed(2)} <span className="text-base font-normal text-slate-500">of ${d.llm_budget_usd.toFixed(2)}</span>
          </p>
          <p className="text-sm text-slate-600">
            {pct}% · {d.llm_calls_month} calls
          </p>
        </Card>
        <Card>
          <p className="text-sm text-slate-500">Failed jobs</p>
          <p className={`text-2xl font-semibold ${d.dead_jobs ? "text-red-700" : ""}`}>{d.dead_jobs}</p>
          <p className="text-sm text-slate-600">Dead after all retries</p>
        </Card>
        <Card>
          <p className="text-sm text-slate-500">Notifications this month</p>
          <ul className="mt-1 text-sm">
            {Object.entries(d.notifications_month).map(([ch, st]) => (
              <li key={ch}>
                <span className="font-medium">{ch}</span>:{" "}
                {Object.entries(st)
                  .map(([k, n]) => `${n} ${k}`)
                  .join(", ")}
              </li>
            ))}
            {!Object.keys(d.notifications_month).length && <li className="text-slate-600">None yet</li>}
          </ul>
        </Card>
      </div>
      <Card>
        <h2 className="text-lg font-semibold">Devices</h2>
        <div className="overflow-x-auto">
          <table className="mt-2 w-full text-left text-sm">
            <thead className="text-slate-500">
              <tr>
                <th className="py-1 pr-3 font-normal">Device</th>
                <th className="py-1 pr-3 font-normal">Car</th>
                <th className="py-1 pr-3 font-normal">Last seen</th>
                <th className="py-1 pr-3 font-normal">Batches 24 h</th>
                <th className="py-1 pr-3 font-normal">Data this month</th>
                <th className="py-1 font-normal">Failed commands 30 d</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {d.devices.map((r) => (
                <tr key={r.device_id}>
                  <td className="py-1.5 pr-3 font-mono">{r.device_id}</td>
                  <td className="py-1.5 pr-3">{r.vehicle_id ? "assigned" : "unclaimed"}</td>
                  <td className="py-1.5 pr-3">{ago(r.last_seen_at)}</td>
                  <td className="py-1.5 pr-3">{r.batches_24h}</td>
                  <td className="py-1.5 pr-3">{bytes(r.data_used_this_month_bytes)}</td>
                  <td className={`py-1.5 ${r.commands_failed_30d ? "text-red-700" : ""}`}>{r.commands_failed_30d}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

export default function AdminPage() {
  return (
    <RequireAuth>
      <Link href="/garage" className="text-sm text-slate-600 underline">
        ← Garage
      </Link>
      <h1 className="mb-4 mt-1 text-2xl font-semibold">Admin</h1>
      <Admin />
    </RequireAuth>
  );
}
