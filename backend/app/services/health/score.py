"""Score a car's health after a trip (Phase 5 step 4; ADR-014, ADR-015).

1. **The trip's indicators** (`compute_trip`), from its raw readings (ADR-015: raw is kept
   180 days, so a trip is always scored while its raw data exists), the trip's Mode 06
   results (CAN, scaled on write), and the time parked before it. Stored in
   `trip_indicators`, replacing any earlier values for the trip (re-assembly is harmless).
2. **The car's scores** (`rescore`): each indicator's whole series, in trip order, is
   replayed through the detector (ADR-014), with the engine family's prior for burn-in.
   Replaying, rather than keeping a running state, means the answer is always exactly what
   the notebook would compute, even after late data re-assembles an old trip. It costs
   milliseconds: a car has a few hundred values per indicator.
   - `baselines`: the latest centre, spread, z and level per indicator, for the API.
   - `anomalies`: each episode above normal, reconciled with what's stored. Episodes are
     keyed by (indicator, opening trip), so a re-run updates rather than duplicates.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.gateway.signals import catalogue
from app.models import Anomaly, Baseline, Mode06Result, Trip, TripIndicator, Vehicle, readings
from app.services.health import detect
from app.services.health.indicators import TripInput, compute

DAY_S = 86_400.0


async def trip_input(session, trip: Trip, vehicle: Vehicle) -> TripInput:
    names = {s.id: s.name for s in catalogue().signals}
    rows = (
        await session.execute(
            select(readings.c.signal_id, readings.c.ts, readings.c.value)
            .where(readings.c.trip_id == trip.id)
            .order_by(readings.c.signal_id, readings.c.ts)
        )
    ).all()
    signals: dict = {}
    if rows:
        t0 = min(r.ts for r in rows)
        by: dict[int, list] = defaultdict(list)
        for r in rows:
            by[r.signal_id].append(((r.ts - t0).total_seconds(), float(r.value)))
        for sid, pts in by.items():
            if sid in names:
                signals[names[sid]] = (np.array([p[0] for p in pts]), np.array([p[1] for p in pts]))
    # Mode 06: only results scaled on write (CAN, known UASID), as v1 scores CAN only.
    m06 = (
        await session.execute(
            select(Mode06Result.mid, Mode06Result.tid, Mode06Result.uasid, Mode06Result.value,
                   Mode06Result.min, Mode06Result.max)
            .where(Mode06Result.trip_id == trip.id, Mode06Result.margin.is_not(None))
        )
    ).all()  # fmt: skip
    prev_end = await session.scalar(
        select(Trip.ended_at)
        .where(Trip.vehicle_id == trip.vehicle_id, Trip.started_at < trip.started_at,
               Trip.ended_at.is_not(None))
        .order_by(Trip.started_at.desc())
        .limit(1)
    )  # fmt: skip
    parked = (trip.started_at - prev_end).total_seconds() if prev_end and trip.started_at else None
    disp = float(vehicle.displacement_l) if vehicle.displacement_l else None
    return TripInput(signals, displacement_l=disp, parked_before_s=parked,
                     mode06=[tuple(r) for r in m06])  # fmt: skip


async def compute_trip(session, trip: Trip, vehicle: Vehicle) -> dict:
    values = compute(await trip_input(session, trip, vehicle))
    await session.execute(delete(TripIndicator).where(TripIndicator.trip_id == trip.id))
    if values:
        session.add_all(
            TripIndicator(trip_id=trip.id, vehicle_id=vehicle.id, indicator=k, value=v.value,
                          n=v.n)
            for k, v in values.items()
        )  # fmt: skip
    await session.flush()
    return values


@dataclass
class Episode:
    indicator: str
    opened_trip_id: object
    opened_at: object
    kind: str
    peak_level: str
    peak_z: float
    evidence: dict
    cleared_at: object = None
    level: str = "watch"


def episodes(indicator: str, steps, trips) -> list[Episode]:
    """Episodes above normal, from a replayed series. `trips`: (trip_id, started_at) per step."""
    s, out, cur = detect.SETTINGS, [], None
    for st, (trip_id, at) in zip(steps, trips, strict=True):
        if st.level != "normal" and cur is None:
            cur = Episode(indicator, trip_id, at, "level" if st.z >= s.z_watch else "drift",
                          st.level, float(st.z),
                          {"center": st.center, "scale": st.scale, "z": st.z, "ewma": st.ewma,
                           "cusum": st.cusum, "value": st.x})  # fmt: skip
        if cur is not None:
            if st.level == "service_soon":
                cur.peak_level = "service_soon"
            cur.peak_z = max(cur.peak_z, float(st.z))
            cur.level = st.level
            if st.level == "normal":
                cur.cleared_at = at
                out.append(cur)
                cur = None
    if cur is not None:
        out.append(cur)
    return out


async def rescore(session, vehicle: Vehicle) -> dict[str, str]:
    """Replay every indicator for this car; store baselines and anomalies. Returns the
    current level per indicator."""
    rows = (
        await session.execute(
            select(TripIndicator.indicator, TripIndicator.value, Trip.id, Trip.started_at)
            .join(Trip, Trip.id == TripIndicator.trip_id)
            .where(TripIndicator.vehicle_id == vehicle.id, Trip.started_at.is_not(None))
            .order_by(Trip.started_at, Trip.id)
        )
    ).all()
    series: dict[str, list] = defaultdict(list)
    for r in rows:
        series[r.indicator].append(r)
    fam = detect.family(vehicle.cylinders, vehicle.displacement_l)
    priors = detect.PRIORS.get(fam, {}) if fam else {}
    levels, wanted = {}, {}
    for ind, pts in series.items():
        spec = detect.SPECS.get(ind)
        if spec is None or not spec.detect:
            continue
        steps = detect.run([p.value for p in pts], [p.started_at.timestamp() / DAY_S for p in pts],
                           spec, priors.get(ind))  # fmt: skip
        last = steps[-1]
        levels[ind] = last.level
        ok = lambda v: None if v is None or not np.isfinite(v) else float(v)  # noqa: E731
        stmt = insert(Baseline).values(
            vehicle_id=vehicle.id, indicator=ind, n_values=len(steps), last_value=ok(last.x),
            center=ok(last.center), scale=ok(last.scale), source=last.source, z=ok(last.z),
            level=last.level, last_trip_id=pts[-1].id,
        )  # fmt: skip
        cols = ("n_values", "last_value", "center", "scale", "source", "z", "level",
                "last_trip_id")  # fmt: skip
        await session.execute(stmt.on_conflict_do_update(
            index_elements=[Baseline.vehicle_id, Baseline.indicator],
            set_={c: stmt.excluded[c] for c in cols}))  # fmt: skip
        for e in episodes(ind, steps, [(p.id, p.started_at) for p in pts]):
            wanted[(ind, e.opened_trip_id)] = e

    existing = {(a.indicator, a.opened_trip_id): a
                for a in (await session.scalars(
                    select(Anomaly).where(Anomaly.vehicle_id == vehicle.id))).all()}  # fmt: skip
    for key, a in existing.items():
        if key not in wanted:
            await session.delete(a)  # a re-run no longer sees it (e.g. late data re-assembled)
    for key, e in wanted.items():
        a = existing.get(key) or Anomaly(vehicle_id=vehicle.id, indicator=e.indicator,
                                         opened_trip_id=e.opened_trip_id)  # fmt: skip
        a.kind, a.peak_level, a.peak_z = e.kind, e.peak_level, e.peak_z
        a.opened_at, a.cleared_at, a.evidence = e.opened_at, e.cleared_at, e.evidence
        a.state = "cleared" if e.cleared_at is not None else e.level
        if key not in existing:
            session.add(a)
    await session.flush()
    return levels
