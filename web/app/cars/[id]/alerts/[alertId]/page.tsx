"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, type Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { invalidate, useApi } from "@/lib/useApi";
import { date, time, TIER } from "@/lib/format";
import { Button, Card, ErrorNote } from "@/components/ui";
import { Badge } from "@/components/Badge";

type Detail = Schemas["AlertDetailOut"];

const EVENT: Record<string, string> = {
  opened: "Opened",
  escalated: "Got worse",
  deescalated: "Eased",
  reopened: "Came back",
  acknowledged: "Marked as seen",
  resolved: "Resolved",
};

/** PRD 5 Layer 5: what was actually done. It teaches the system which alerts were right. */
function Resolve({ id, a, onDone }: { id: string; a: Detail; onDone: () => void }) {
  const choices = useApi<Record<string, string>>("/alert-repair-choices");
  const [repaired, setRepaired] = useState<boolean | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api(`/vehicles/${id}/alerts/${a.id}/resolve`, {
        method: "POST",
        body: {
          repaired: !!repaired,
          went_to_mechanic: repaired ? f.get("mechanic") === "on" : null,
          fixed: repaired ? f.getAll("fixed").map(String) : [],
          notes: String(f.get("notes") ?? "").trim() || null,
        },
      });
      onDone();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Card>
      <h2 className="text-lg font-semibold">Close this alert</h2>
      <form onSubmit={onSubmit} className="mt-2 space-y-3" aria-label="Close this alert">
        <fieldset className="space-y-1">
          <legend className="mb-1 text-sm font-medium">Was something repaired?</legend>
          <label className="flex items-center gap-2">
            <input type="radio" name="repaired" onChange={() => setRepaired(true)} required /> Yes, it was fixed
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" name="repaired" onChange={() => setRepaired(false)} /> No, close it anyway
          </label>
        </fieldset>
        {repaired === false && (
          <p className="text-sm text-slate-600">It will come back if the car still shows the problem.</p>
        )}
        {repaired && (
          <>
            <label className="flex items-center gap-2">
              <input type="checkbox" name="mechanic" /> A mechanic did it
            </label>
            <fieldset>
              <legend className="mb-1 text-sm font-medium">What was done? (tick all that apply)</legend>
              <div className="grid gap-1 sm:grid-cols-2">
                {Object.entries(choices.data ?? {}).map(([k, label]) => (
                  <label key={k} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" name="fixed" value={k} /> {label}
                  </label>
                ))}
              </div>
            </fieldset>
          </>
        )}
        <label className="block">
          <span className="mb-1 block text-sm font-medium">Anything else? (optional)</span>
          <textarea name="notes" maxLength={1000} rows={2} className="w-full rounded-lg border border-slate-300 px-3 py-2" />
        </label>
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" disabled={busy || repaired === null}>
          {busy ? "Saving…" : "Close alert"}
        </Button>
      </form>
    </Card>
  );
}

export default function AlertDetailPage() {
  const { id, canManage } = useCar();
  const alertId = String(useParams<{ alertId: string }>().alertId);
  const d = useApi<Detail>(`/vehicles/${id}/alerts/${alertId}`);
  const [error, setError] = useState("");
  const refresh = () => {
    invalidate(`/vehicles/${id}`);
    invalidate("/fleet");
    void d.reload();
  };
  if (d.error) return <ErrorNote>{d.error.status === 404 ? "This alert doesn't exist." : d.error.detail}</ErrorNote>;
  const a = d.data;
  if (!a) return <p className="text-slate-500">Loading…</p>;
  const t = TIER[a.severity];
  const ex = a.explanation;

  async function acknowledge() {
    setError("");
    try {
      await api(`/vehicles/${id}/alerts/${a!.id}/acknowledge`, { method: "POST" });
      refresh();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <div className="space-y-4">
      <Link href={`/cars/${id}/alerts`} className="text-sm text-slate-600 underline">
        ← All alerts
      </Link>
      <Card>
        <div className="flex items-start justify-between gap-3">
          <h2 className="text-xl font-semibold">{a.title}</h2>
          <Badge t={a.state === "resolved" ? "unknown" : t.tone}>{a.state === "resolved" ? "Resolved" : t.label}</Badge>
        </div>
        <p className="text-xs text-slate-500">Since {date(a.opened_at)}</p>
        {ex ? (
          <div className="mt-3 space-y-2 text-sm text-slate-700">
            <p>{ex.summary}</p>
            {ex.likely_causes.length > 0 && (
              <div>
                <p className="font-medium">Likely causes</p>
                <ul className="list-disc pl-5">
                  {ex.likely_causes.map((c) => (
                    <li key={c.cause}>{c.cause}</li>
                  ))}
                </ul>
              </div>
            )}
            <p>
              <span className="font-medium">What to do now:</span> {ex.what_to_do_now}
            </p>
          </div>
        ) : (
          <p className="mt-3 text-sm text-slate-600">The explanation is being written. Check back in a minute.</p>
        )}
        {a.state === "open" && (
          <button onClick={acknowledge} className="mt-3 text-sm font-medium text-teal-800 underline">
            Mark as seen
          </button>
        )}
        <ErrorNote>{error}</ErrorNote>
      </Card>

      {canManage && a.state !== "resolved" && <Resolve id={id} a={a} onDone={refresh} />}

      {a.repairs.length > 0 && (
        <Card>
          <h2 className="text-lg font-semibold">What was done</h2>
          {a.repairs.map((r) => (
            <p key={r.created_at} className="mt-1 text-sm" data-testid="repair">
              {date(r.created_at)}: {r.fixed_labels.join(", ") || "no repair"}
              {r.went_to_mechanic && " (by a mechanic)"}
              {r.notes && <span className="block text-slate-500">{r.notes}</span>}
            </p>
          ))}
        </Card>
      )}

      <Card>
        <h2 className="text-lg font-semibold">History</h2>
        <ol className="mt-1 space-y-1 text-sm" aria-label="Alert history">
          {a.events.map((e, i) => (
            <li key={i}>
              <span className="text-slate-500">
                {date(e.ts)} {time(e.ts)}
              </span>{" "}
              {EVENT[e.kind] ?? e.kind}
              {e.to_severity && e.from_severity && e.to_severity !== e.from_severity && (
                <> ({TIER[e.from_severity]?.label} → {TIER[e.to_severity]?.label})</>
              )}
              {e.note && <span className="text-slate-500"> · {e.note}</span>}
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}
