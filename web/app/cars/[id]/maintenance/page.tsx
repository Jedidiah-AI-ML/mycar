"use client";

import { useState, type FormEvent } from "react";
import { api, type Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { invalidate, useApi } from "@/lib/useApi";
import { date, km, type Tone } from "@/lib/format";
import { Button, Card, ErrorNote, Field } from "@/components/ui";
import { Badge } from "@/components/Badge";

type Maint = Schemas["MaintenanceOut"];
type Item = Maint["items"][number];
type Record_ = Schemas["ServiceRecordOut"];

const STATUS: Record<string, { word: string; tone: Tone }> = {
  overdue: { word: "Overdue", tone: "bad" },
  due: { word: "Due now", tone: "bad" },
  soon: { word: "Due soon", tone: "watch" },
  ok: { word: "OK", tone: "ok" },
  unknown: { word: "Add last service", tone: "unknown" },
};

const today = () => new Date().toISOString().slice(0, 10);

function due(it: Item): string {
  const parts = [];
  if (it.remaining_km != null) parts.push(it.remaining_km >= 0 ? `in ${km(it.remaining_km)}` : `${km(-it.remaining_km)} over`);
  if (it.due_date) parts.push(it.days_left != null && it.days_left < 0 ? `was due ${date(it.due_date)}` : `by ${date(it.due_date)}`);
  return parts.join(" or ") || "—";
}

function MarkDone({ id, item, odo, onDone }: { id: string; item: Item; odo: number | null; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (!open)
    return (
      <button onClick={() => setOpen(true)} className="text-sm font-medium text-teal-800 underline">
        Mark done
      </button>
    );
  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      const k = String(f.get("km") ?? "");
      await api(`/vehicles/${id}/service-records`, {
        method: "POST",
        body: { item_key: item.item, done_on: String(f.get("done_on")), odometer_km: k ? Number(k) : null, notes: String(f.get("notes") ?? "") || null },
      });
      setOpen(false);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={onSubmit} className="mt-2 space-y-2 rounded-lg bg-slate-50 p-3" aria-label={`Mark ${item.name} done`}>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Done on" name="done_on" type="date" required defaultValue={today()} max={today()} />
        <Field label="At km" name="km" type="number" min={0} defaultValue={odo ?? undefined} />
      </div>
      <Field label="Notes (optional)" name="notes" maxLength={500} />
      <ErrorNote>{error}</ErrorNote>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>
          {busy ? "Saving…" : "Save"}
        </Button>
        <button type="button" onClick={() => setOpen(false)} className="px-3 text-sm underline">
          Cancel
        </button>
      </div>
    </form>
  );
}

function Odometer({ id, m, onDone }: { id: string; m: Maint; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    try {
      await api(`/vehicles/${id}/odometer`, { method: "POST", body: { km: Number(new FormData(e.currentTarget).get("km")) } });
      setOpen(false);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <Card>
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">Odometer (estimated)</p>
          <p className="text-2xl font-semibold" data-testid="odometer">
            {km(m.odometer.estimate_km)}
          </p>
          <p className="text-xs text-slate-500">About {km(m.usage.km_per_day)} a day</p>
        </div>
        {!open && (
          <button onClick={() => setOpen(true)} className="text-sm font-medium text-teal-800 underline">
            Correct it
          </button>
        )}
      </div>
      {m.odometer.last_entry_mismatch && (
        <p className="mt-2 text-sm text-amber-900">Your last entry didn&apos;t match the estimate. Check the dashboard reading.</p>
      )}
      {open && (
        <form onSubmit={onSubmit} className="mt-3 flex items-end gap-2">
          <div className="flex-1">
            <Field label="Dashboard reading (km)" name="km" type="number" required min={0} max={2_000_000} />
          </div>
          <Button type="submit">Save</Button>
        </form>
      )}
      <ErrorNote>{error}</ErrorNote>
    </Card>
  );
}

export default function MaintenancePage() {
  const { id, canManage } = useCar();
  const m = useApi<Maint>(`/vehicles/${id}/maintenance`);
  const hist = useApi<Record_[]>(`/vehicles/${id}/service-records`);
  const refresh = () => {
    invalidate(`/vehicles/${id}`);
    invalidate("/fleet");
    void m.reload();
    void hist.reload();
  };
  if (m.error) return <ErrorNote>{m.error.detail}</ErrorNote>;
  if (!m.data) return <p className="text-slate-500">Loading…</p>;
  const names = Object.fromEntries(m.data.items.map((i) => [i.item, i.name]));
  return (
    <div className="space-y-4">
      {canManage ? <Odometer id={id} m={m.data} onDone={refresh} /> : null}
      <Card>
        <h2 className="mb-2 text-lg font-semibold">Service items</h2>
        <ul className="divide-y divide-slate-100">
          {m.data.items.map((it) => {
            const st = STATUS[it.status] ?? { word: it.status, tone: "unknown" as Tone };
            return (
              <li key={it.item} className="py-3" data-testid={`item-${it.item}`}>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="font-medium">{it.name}</p>
                    <p className="text-sm text-slate-600">{it.status === "unknown" ? "We don't know when this was last done." : `Due ${due(it)}`}</p>
                    {it.last_service && <p className="text-xs text-slate-500">Last done {date(it.last_service)}</p>}
                  </div>
                  <Badge t={st.tone}>{st.word}</Badge>
                </div>
                {canManage && <MarkDone id={id} item={it} odo={m.data!.odometer.estimate_km} onDone={refresh} />}
              </li>
            );
          })}
        </ul>
      </Card>
      <Card>
        <h2 className="mb-2 text-lg font-semibold">Service history</h2>
        {hist.data?.length === 0 && <p className="text-sm text-slate-600">No services recorded yet.</p>}
        <ul className="divide-y divide-slate-100 text-sm" aria-label="Service history">
          {hist.data?.map((r) => (
            <li key={r.id} className="py-2">
              <span className="font-medium">{names[r.item_key] ?? r.item_key}</span> · {date(r.done_on)}
              {r.odometer_km != null && <> · {km(r.odometer_km)}</>}
              {r.notes && <span className="block text-slate-500">{r.notes}</span>}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
