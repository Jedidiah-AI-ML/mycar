"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type { Schemas } from "@/lib/api";
import { useCar } from "@/lib/car";
import { useApi } from "@/lib/useApi";
import { ago, date, km, time, unit, type Tone } from "@/lib/format";
import { missing } from "@/lib/capabilities";
import { Card, ErrorNote } from "@/components/ui";
import { Badge } from "@/components/Badge";

type Live = Schemas["LiveOut"];
type Score = Schemas["ScoreOut"];
type Device = Schemas["DeviceStatus"];

const STATE_TONE: Record<string, Tone> = { ok: "ok", watch: "watch", bad: "bad", unknown: "unknown" };
const LIVE_LABEL: Record<string, string> = { speed: "Speed", rpm: "Engine", coolant: "Coolant", batt_v: "Battery" };
const POLL_FOR_MS = 10 * 60_000; // SEED W2: stop polling after 10 minutes on the page
const IDLE_POLL_MS = 60_000; // while parked: notice a trip starting within a minute

/** Polls fast while driving and the tab is visible; stops after 10 min so the DB can sleep. */
function useLive(id: string) {
  const [openedAt, setOpenedAt] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(t);
  }, []);
  const paused = now - openedAt > POLL_FOR_MS;
  const live = useApi<Live>(`/vehicles/${id}/live`, {
    pollMs: (d) => (paused ? null : d?.driving && d.poll_after_s ? d.poll_after_s * 1000 : IDLE_POLL_MS),
  });
  const resume = () => {
    setOpenedAt(Date.now());
    setNow(Date.now());
    void live.reload();
  };
  return { ...live, paused, resume };
}

function LivePanel({ live, paused, resume }: { live: Live; paused: boolean; resume: () => void }) {
  const values = Object.entries(live.values);
  return (
    <Card className={live.driving ? "border-teal-600" : ""}>
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">{live.driving ? "Driving now" : "Parked"}</h2>
        {live.driving && (
          <span className="flex items-center gap-1.5 text-sm text-teal-800">
            <span className="size-2 animate-pulse rounded-full bg-teal-600" /> Live
          </span>
        )}
      </div>
      {live.driving ? (
        <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4" aria-label="Live values">
          {values.map(([k, v]) => (
            <div key={k} className="rounded-lg bg-slate-50 p-2">
              <dt className="text-xs text-slate-500">{LIVE_LABEL[k] ?? k}</dt>
              <dd className="text-xl font-semibold" data-testid={`live-${k}`}>
                {Math.round(v.value * 10) / 10} <span className="text-sm font-normal text-slate-500">{unit(v.unit)}</span>
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="mt-1 text-sm text-slate-600">
          {live.device ? `Device last seen ${ago(live.device.last_seen_at)}.` : "No device linked yet."}
        </p>
      )}
      {live.as_of && <p className="mt-2 text-xs text-slate-500">As of {time(live.as_of)}</p>}
      {paused && (
        <button onClick={resume} className="mt-2 text-sm font-medium text-teal-800 underline">
          Live updates paused to save data. Refresh
        </button>
      )}
    </Card>
  );
}

export default function Overview() {
  const { id, data: car } = useCar();
  const live = useLive(id);
  const score = useApi<Score>(`/vehicles/${id}/score`);
  const dev = useApi<Device>(`/vehicles/${id}/device`);
  const notes = missing(dev.data?.capabilities as Record<string, unknown> | undefined);
  const trip = live.data?.latest_trip;

  return (
    <div className="space-y-4">
      {live.data && <LivePanel live={live.data} paused={live.paused} resume={live.resume} />}
      <ErrorNote>{live.error?.detail}</ErrorNote>

      {live.data && (
        <section aria-label="Status">
          <div className="grid grid-cols-2 gap-3">
            {live.data.tiles.map((t) => (
              <div key={t.key} className="rounded-xl border border-slate-200 bg-white p-3" data-testid={`tile-${t.key}`}>
                <p className="text-sm text-slate-600">{t.label}</p>
                <p className="mt-1">
                  <Badge t={STATE_TONE[t.state] ?? "unknown"}>{t.word}</Badge>
                </p>
                {t.value != null && (
                  <p className="mt-1 text-sm text-slate-700">
                    {Math.round(t.value * 10) / 10} {unit(t.unit)}
                  </p>
                )}
                {t.detail && <p className="mt-1 text-xs text-slate-500">{t.detail}</p>}
              </div>
            ))}
          </div>
        </section>
      )}

      {score.data && (
        <Card>
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Health score</h2>
            <p className="text-3xl font-bold" data-testid="score">
              {score.data.score}
            </p>
          </div>
          <p className="text-sm text-slate-600">{score.data.band}</p>
          {score.data.deductions.length > 0 ? (
            <ul className="mt-3 space-y-1 text-sm">
              {score.data.deductions.map((d) => (
                <li key={d.alert_id} className="flex justify-between gap-3">
                  <Link href={`/cars/${id}/alerts/${d.alert_id}`} className="underline decoration-slate-300 hover:decoration-slate-700">
                    {d.reason}
                  </Link>
                  <span className="font-medium text-red-700">−{d.points}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-sm text-slate-600">Nothing is taking points off right now.</p>
          )}
        </Card>
      )}

      {trip && (
        <Card>
          <h2 className="text-lg font-semibold">Latest trip</h2>
          <p className="text-sm text-slate-600">
            {date(trip.started_at)} at {time(trip.started_at)} · {km(trip.distance_km)}
            {trip.status === "open" && " · still in progress"}
          </p>
        </Card>
      )}

      {notes.length > 0 && (
        <Card className="border-amber-200 bg-amber-50">
          <h2 className="font-semibold text-amber-900">What this device can&apos;t do</h2>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-amber-900">
            {notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </Card>
      )}

      {car && live.data && !live.data.device && (
        <Link href={`/cars/${id}/device`} className="block rounded-xl border border-dashed border-teal-700 p-4 text-center font-medium text-teal-800">
          Claim the device for this car
        </Link>
      )}
    </div>
  );
}
