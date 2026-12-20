"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { logout, type Schemas } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { ago, km, TIER } from "@/lib/format";
import { Button, Card, ErrorNote } from "@/components/ui";
import { Badge } from "@/components/Badge";
import { RequireAuth } from "@/components/RequireAuth";

type FleetCar = Schemas["FleetCar"];
type Me = Schemas["UserOut"];

function bandTone(band: string) {
  return band === "Good" ? "ok" : band === "Fair" ? "watch" : "bad";
}

function CarCard({ c }: { c: FleetCar }) {
  const tier = c.worst_tier ? TIER[c.worst_tier] : null;
  return (
    <Link href={`/cars/${c.vehicle_id}`} className="block">
      <Card className="transition hover:border-teal-600">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-lg font-semibold">{c.name}</p>
            <p className="text-sm text-slate-600">
              {c.make} {c.model} {c.year}
              {c.my_role !== "owner" && <> · you&apos;re a {c.my_role}</>}
            </p>
          </div>
          <div className="text-right">
            <p
              className="text-2xl font-bold"
              aria-label={`Health score ${c.score}`}
            >
              {c.score}
            </p>
            <Badge t={bandTone(c.band)}>{c.band}</Badge>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm text-slate-600">
          {tier ? (
            <Badge t={tier.tone}>
              {tier.label}
              {c.open_alerts > 1 && ` +${c.open_alerts - 1}`}
            </Badge>
          ) : (
            <Badge t="ok">No open alerts</Badge>
          )}
          <span>
            {c.device ? (
              <>
                Device {c.device.online ? "online" : "offline"} · seen{" "}
                {ago(c.device.last_seen_at)}
              </>
            ) : (
              "No device yet"
            )}
          </span>
          {c.latest_trip && (
            <span>· last trip {km(c.latest_trip.distance_km)}</span>
          )}
        </div>
      </Card>
    </Link>
  );
}

function Garage() {
  const router = useRouter();
  const me = useApi<Me>("/me");
  const fleet = useApi<FleetCar[]>("/fleet");
  const cars = fleet.data;
  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">
          {me.data ? `${me.data.display_name}'s garage` : "Your garage"}
        </h1>
        <div className="flex items-center gap-4">
          <Link
            href="/settings"
            className="text-sm font-medium text-slate-600 underline hover:text-slate-900"
          >
            Settings
          </Link>
          <button
            onClick={() => logout().finally(() => router.replace("/login"))}
            className="text-sm font-medium text-slate-600 underline hover:text-slate-900"
          >
            Log out
          </button>
        </div>
      </div>
      <ErrorNote>{fleet.error?.detail}</ErrorNote>
      {!cars && !fleet.error && <p className="text-slate-500">Loading…</p>}
      {cars?.length === 0 && (
        <Card className="text-center">
          <h2 className="text-lg font-semibold">No cars yet</h2>
          <p className="mt-1 text-slate-600">
            Add your car, then claim the device plugged into it.
          </p>
          <Link href="/cars/new">
            <Button className="mt-4">Add a car</Button>
          </Link>
        </Card>
      )}
      {cars && cars.length > 0 && (
        <>
          {cars.length > 1 && (
            <p className="text-sm text-slate-600">Most urgent first.</p>
          )}
          <ul className="space-y-3">
            {cars.map((c) => (
              <li key={c.vehicle_id}>
                <CarCard c={c} />
              </li>
            ))}
          </ul>
          <Link
            href="/cars/new"
            className="inline-block text-sm font-medium text-teal-800 underline"
          >
            + Add another car
          </Link>
        </>
      )}
    </div>
  );
}

export default function GaragePage() {
  return (
    <RequireAuth>
      <Garage />
    </RequireAuth>
  );
}
