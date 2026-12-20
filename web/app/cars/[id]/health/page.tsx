"use client";

import type { Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { useApi } from "@/lib/useApi";
import { unit, type Tone } from "@/lib/format";
import { Card, ErrorNote } from "@/components/ui";
import { Badge } from "@/components/Badge";
import { Sparkline } from "@/components/Sparkline";

type Health = Schemas["HealthOut"];
type Ind = Health["indicators"][number];
type History = Schemas["IndicatorHistoryOut"];

/** One plain label per indicator: is this normal *for this car*? */
function label(i: Ind): { word: string; tone: Tone } {
  if (i.status !== "ok") return { word: "Not enough trips yet", tone: "unknown" };
  if (i.level === "service_soon") return { word: "Needs a service soon", tone: "bad" };
  if (i.level === "watch") return { word: "Drifting", tone: "watch" };
  if (i.confidence === "learning" || i.confidence === "low") return { word: "Still learning this car", tone: "unknown" };
  return { word: "Normal for this car", tone: "ok" };
}

function Row({ id, i }: { id: string; i: Ind }) {
  const hist = useApi<History>(i.status === "ok" ? `/vehicles/${id}/health/${i.indicator}` : null);
  const pts = hist.data?.points ?? [];
  const l = label(i);
  return (
    <li className="flex items-center justify-between gap-3 py-3" data-testid={`indicator-${i.indicator}`}>
      <div className="min-w-0">
        <p className="font-medium">{i.name}</p>
        <p className="text-sm text-slate-600">
          {i.value != null ? `${Math.round(i.value * 100) / 100} ${unit(i.unit)}` : "—"}
          {i.typical != null && <span className="text-slate-400"> · usually {Math.round(i.typical * 100) / 100}</span>}
        </p>
        <Badge t={l.tone}>{l.word}</Badge>
      </div>
      {i.status === "ok" && (
        <Sparkline values={pts.map((p) => p.value)} typical={i.typical} spread={i.spread} label={`${i.name} over recent trips`} />
      )}
    </li>
  );
}

export default function HealthPage() {
  const { id } = useCar();
  const h = useApi<Health>(`/vehicles/${id}/health`);
  if (h.error) return <ErrorNote>{h.error.detail}</ErrorNote>;
  if (!h.data) return <p className="text-slate-500">Loading…</p>;
  const groups = new Map<string, Ind[]>();
  for (const i of h.data.indicators) groups.set(i.system, [...(groups.get(i.system) ?? []), i]);
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">
        Each reading is compared with this car&apos;s own usual range (the green band), learned from its trips.
      </p>
      {[...groups].map(([system, list]) => (
        <Card key={system}>
          <h2 className="text-lg font-semibold capitalize">{system.replace(/_/g, " ")}</h2>
          <ul className="divide-y divide-slate-100">
            {list.map((i) => (
              <Row key={i.indicator} id={id} i={i} />
            ))}
          </ul>
        </Card>
      ))}
    </div>
  );
}
