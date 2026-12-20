"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { api, type Schemas } from "@/lib/api";
import { invalidate } from "@/lib/useApi";
import { Button, Card, ErrorNote, Field } from "@/components/ui";
import { RequireAuth } from "@/components/RequireAuth";

type Car = Schemas["VehicleWithRole"];
type Maint = Schemas["MaintenanceOut"];

const OIL = [
  ["", "I don't know"],
  ["mineral", "Mineral"],
  ["semi_synthetic", "Semi-synthetic"],
  ["full_synthetic", "Fully synthetic"],
] as const;

const select =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-base focus:border-teal-700 focus:outline-none";

/** PRD 6.2: the car, then (optional) when each item was last serviced, then the device. */
function AddCar() {
  const router = useRouter();
  const [car, setCar] = useState<Car | null>(null);
  const [items, setItems] = useState<Maint["items"]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onCar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const val = (k: string) => String(f.get(k) ?? "").trim();
    setBusy(true);
    setError("");
    try {
      const c = await api<Car>("/vehicles", {
        method: "POST",
        body: {
          make: val("make"),
          model: val("model"),
          year: Number(val("year")),
          displacement_l: val("engine") ? Number(val("engine")) : null,
          nickname: val("nickname") || null,
          vin: val("vin") ? val("vin").toUpperCase() : null,
          odometer_at_install_km: val("odometer") ? Number(val("odometer")) : null,
          installed_at: new Date().toISOString().slice(0, 10),
          oil_type: val("oil") || null,
        },
      });
      invalidate("/fleet");
      const m = await api<Maint>(`/vehicles/${c.id}/maintenance`);
      setCar(c);
      setItems(m.items);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onServices(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!car) return;
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      for (const it of items) {
        const d = String(f.get(`${it.item}.date`) ?? "");
        if (!d) continue;
        const odo = String(f.get(`${it.item}.km`) ?? "");
        await api(`/vehicles/${car.id}/service-records`, {
          method: "POST",
          body: { item_key: it.item, done_on: d, odometer_km: odo ? Number(odo) : null, before_install: true },
        });
      }
      router.push(`/cars/${car.id}/device`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  if (!car)
    return (
      <Card className="mx-auto max-w-lg">
        <p className="text-sm text-slate-500">Step 1 of 3</p>
        <h1 className="mb-4 text-2xl font-semibold">Add a car</h1>
        <form onSubmit={onCar} className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Make" name="make" required list="makes" placeholder="Toyota" />
            <Field label="Model" name="model" required placeholder="Corolla" />
            <Field label="Year" name="year" type="number" required min={1996} max={new Date().getFullYear() + 1} />
            <Field label="Engine size (litres)" name="engine" type="number" step="0.1" min={0.6} max={8} placeholder="1.8" />
          </div>
          <datalist id="makes">
            {["Toyota", "Lexus", "Honda"].map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
          <Field label="Nickname (optional)" name="nickname" maxLength={60} placeholder="Daily Corolla" />
          <Field
            label="Odometer today (km)"
            name="odometer"
            type="number"
            min={0}
            max={2_000_000}
            hint="From the dashboard. It anchors service reminders until the device has driven a while."
          />
          <label className="block">
            <span className="mb-1 block text-sm font-medium">Engine oil type</span>
            <select name="oil" className={select} defaultValue="">
              {OIL.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <Field
            label="VIN (optional)"
            name="vin"
            minLength={17}
            maxLength={17}
            hint="The device reads it from the car later, so you can skip this."
          />
          <ErrorNote>{error}</ErrorNote>
          <Button type="submit" disabled={busy} className="w-full">
            {busy ? "Saving…" : "Continue"}
          </Button>
        </form>
      </Card>
    );

  return (
    <Card className="mx-auto max-w-lg">
      <p className="text-sm text-slate-500">Step 2 of 3</p>
      <h1 className="mb-1 text-2xl font-semibold">When was each item last done?</h1>
      <p className="mb-4 text-slate-600">Fill in what you know; leave the rest blank. You can add these later too.</p>
      {car.warnings?.map((w) => (
        <p key={String(w)} className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
          {String(w)}
        </p>
      ))}
      <form onSubmit={onServices} className="space-y-3">
        {items.map((it) => (
          <fieldset key={it.item} className="rounded-lg border border-slate-200 p-3">
            <legend className="px-1 text-sm font-medium">{it.name}</legend>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Date" name={`${it.item}.date`} type="date" max={new Date().toISOString().slice(0, 10)} />
              <Field label="At km (optional)" name={`${it.item}.km`} type="number" min={0} />
            </div>
          </fieldset>
        ))}
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? "Saving…" : "Continue to the device"}
        </Button>
      </form>
    </Card>
  );
}

export default function NewCarPage() {
  return (
    <RequireAuth>
      <AddCar />
    </RequireAuth>
  );
}
