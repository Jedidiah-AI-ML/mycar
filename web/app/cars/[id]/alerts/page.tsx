"use client";

import Link from "next/link";
import type { Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { useApi } from "@/lib/useApi";
import { date, TIER } from "@/lib/format";
import { Card, ErrorNote } from "@/components/ui";
import { Badge } from "@/components/Badge";

type Alerts = Schemas["AlertsOut"];
type Alert = Alerts["open"][number];

const ORDER = ["stop_safely", "service_soon", "watch", "info"] as const;

function Row({ id, a }: { id: string; a: Alert }) {
  const t = TIER[a.severity];
  return (
    <li>
      <Link href={`/cars/${id}/alerts/${a.id}`} className="flex items-start justify-between gap-3 py-3 hover:bg-slate-50" data-testid={`alert-${a.rule}-${a.subject}`}>
        <div>
          <p className="font-medium">{a.title}</p>
          <p className="text-xs text-slate-500">
            {a.state === "resolved" ? `Resolved ${date(a.resolved_at)}` : `Since ${date(a.opened_at)}`}
            {a.state === "acknowledged" && " · seen"}
          </p>
        </div>
        <Badge t={a.state === "resolved" ? "unknown" : t.tone}>{a.state === "resolved" ? "Resolved" : t.label}</Badge>
      </Link>
    </li>
  );
}

export default function AlertsPage() {
  const { id } = useCar();
  const al = useApi<Alerts>(`/vehicles/${id}/alerts`);
  if (al.error) return <ErrorNote>{al.error.detail}</ErrorNote>;
  if (!al.data) return <p className="text-slate-500">Loading…</p>;
  const { open, recently_resolved } = al.data;
  return (
    <div className="space-y-4">
      {open.length === 0 && (
        <Card>
          <h2 className="text-lg font-semibold">No open alerts</h2>
          <p className="text-sm text-slate-600">Nothing on this car needs attention right now.</p>
        </Card>
      )}
      {ORDER.map((sev) => {
        const list = open.filter((a) => a.severity === sev);
        return list.length ? (
          <Card key={sev}>
            <h2 className="text-lg font-semibold">{TIER[sev].label}</h2>
            <ul className="divide-y divide-slate-100">{list.map((a) => <Row key={a.id} id={id} a={a} />)}</ul>
          </Card>
        ) : null;
      })}
      {recently_resolved.length > 0 && (
        <Card>
          <h2 className="text-lg font-semibold">Recently resolved</h2>
          <ul className="divide-y divide-slate-100">{recently_resolved.map((a) => <Row key={a.id} id={id} a={a} />)}</ul>
        </Card>
      )}
    </div>
  );
}
