"use client";

import type { Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { useApi } from "@/lib/useApi";
import { date, TIER } from "@/lib/format";
import { Card, ErrorNote } from "@/components/ui";
import { Badge } from "@/components/Badge";

type Codes = Schemas["CodesOut"];
type Code = Codes["stored"][number];

const GROUPS: [keyof Codes, string, string][] = [
  ["stored", "Stored codes", "Confirmed by the car; the engine light is usually on."],
  ["pending", "Pending codes", "Seen once. The car confirms or drops them over the next drives."],
  ["permanent", "Permanent codes", "Stay until the car itself sees the fault fixed."],
];

function CodeCard({ c }: { c: Code }) {
  const ex = c.explanation;
  return (
    <li className="py-3" data-testid={`code-${c.code}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="font-medium">
            <span className="font-mono">{c.code}</span> {c.description ?? "Unknown code"}
          </p>
          <p className="text-xs text-slate-500">
            First seen {date(c.first_seen)} · last seen {date(c.last_seen)}
          </p>
        </div>
        <Badge t={c.stop_safely ? "bad" : (TIER[c.severity]?.tone ?? "unknown")}>
          {c.stop_safely ? "Stop safely" : (TIER[c.severity]?.label ?? "Worth knowing")}
        </Badge>
      </div>
      {ex && (
        <div className="mt-2 space-y-1 text-sm text-slate-700">
          <p>{ex.summary}</p>
          {ex.likely_causes.length > 0 && (
            <p>
              <span className="font-medium">Likely causes:</span> {ex.likely_causes.map((x) => x.cause).join("; ")}
            </p>
          )}
          <p>
            <span className="font-medium">What to do now:</span> {ex.what_to_do_now}
          </p>
        </div>
      )}
    </li>
  );
}

export default function CodesPage() {
  const { id } = useCar();
  const codes = useApi<Codes>(`/vehicles/${id}/codes`);
  if (codes.error) return <ErrorNote>{codes.error.detail}</ErrorNote>;
  const d = codes.data;
  if (!d) return <p className="text-slate-500">Loading…</p>;
  const none = !d.stored.length && !d.pending.length && !d.permanent.length;
  return (
    <div className="space-y-4">
      {d.stop_safely && (
        <p role="status" className="rounded-xl border border-red-300 bg-red-50 p-4 font-medium text-red-800">
          A code on this car means: stop safely and don&apos;t keep driving. See below.
        </p>
      )}
      {none && (
        <Card>
          <h2 className="text-lg font-semibold">No fault codes</h2>
          <p className="text-sm text-slate-600">The car isn&apos;t reporting any fault right now.</p>
        </Card>
      )}
      {GROUPS.map(([k, title, hint]) => {
        const list = d[k] as Code[];
        return list.length ? (
          <Card key={k}>
            <h2 className="text-lg font-semibold">{title}</h2>
            <p className="text-sm text-slate-600">{hint}</p>
            <ul className="divide-y divide-slate-100">{list.map((c) => <CodeCard key={`${k}-${c.code}`} c={c} />)}</ul>
          </Card>
        ) : null;
      })}
      {d.recently_cleared.length > 0 && (
        <Card>
          <h2 className="text-lg font-semibold">Recently cleared</h2>
          <ul className="mt-1 text-sm text-slate-600">
            {d.recently_cleared.map((c) => (
              <li key={`c-${c.code}-${c.cleared_at}`}>
                <span className="font-mono">{c.code}</span> {c.description} · cleared {date(c.cleared_at)}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
