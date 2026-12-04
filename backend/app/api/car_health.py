"""Layer 3 health API (Phase 5 step 5). Read-only: the `health.score` pipeline stage does the
scoring (ADR-014); these routes read its results.

- `GET /vehicles/{id}/health` (viewer+): every health indicator with its state, value,
  baseline and confidence (`learning` / `low` during burn-in / `normal`), or "not enough
  data"; the driving-stress figures; open anomalies, and those cleared in the last 30 days.
- `GET /vehicles/{id}/health/{indicator}` (viewer+): the indicator's per-trip history. The
  detector is replayed for it, so each point shows the baseline, z-score and level it had
  then (milliseconds: a car has a few hundred values).
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from sqlalchemy import select

from app.api.deps import AsViewer, SessionDep
from app.models import Anomaly, Baseline, Trip, TripIndicator
from app.schemas.car_health import (
    AnomalyOut,
    HealthOut,
    IndicatorHistoryOut,
    IndicatorOut,
    PointOut,
    StressOut,
)
from app.services.health import detect
from app.services.health.indicators import INDICATORS
from app.services.health.names import name
from app.services.health.score import DAY_S

router = APIRouter(prefix="/vehicles/{vehicle_id}", tags=["health"])
CLEARED_WINDOW_DAYS = 30
RANK = {"normal": 0, "watch": 1, "service_soon": 2}
CONFIDENCE = {"none": "learning", "prior": "low", "blended": "low", "own": "normal"}
IndicatorPath = Annotated[str, Path(pattern=r"^[a-z0-9_]{2,32}$", examples=["trim_idle_b1"])]


def _anomaly(a: Anomaly) -> AnomalyOut:
    return AnomalyOut(id=a.id, indicator=a.indicator, name=name(a.indicator), kind=a.kind,
                      state=a.state, peak_level=a.peak_level, opened_at=a.opened_at,
                      cleared_at=a.cleared_at, peak_z=a.peak_z)  # fmt: skip


def _num(v):
    return None if v is None else float(v)


@router.get("/health", response_model=HealthOut)
async def car_health(ctx: AsViewer, session: SessionDep):
    vid = ctx.vehicle.id
    base = {b.indicator: b for b in (await session.scalars(
        select(Baseline).where(Baseline.vehicle_id == vid))).all()}  # fmt: skip
    out = []
    for k, meta in INDICATORS.items():
        spec = detect.SPECS[k]
        if not spec.detect:
            continue
        b = base.get(k)
        row = IndicatorOut(indicator=k, name=name(k), system=meta["system"], unit=meta["unit"],
                           status="not_enough_data")  # fmt: skip
        if b is not None:
            row = row.model_copy(update={
                "status": "ok", "level": b.level, "confidence": CONFIDENCE[b.source],
                "value": _num(b.last_value), "typical": _num(b.center),
                "spread": _num(b.scale), "z": _num(b.z), "n_values": b.n_values,
                "last_trip_id": b.last_trip_id})  # fmt: skip
        out.append(row)
    out.sort(key=lambda r: (r.status != "ok", -RANK.get(r.level or "normal", 0), r.indicator))

    # Driving stress: the latest trip's value, shown but never alarmed on.
    shown = [k for k, s in detect.SPECS.items() if not s.detect]
    driving = []
    for k in shown:
        r = (await session.execute(
            select(TripIndicator.value, TripIndicator.trip_id)
            .join(Trip, Trip.id == TripIndicator.trip_id)
            .where(TripIndicator.vehicle_id == vid, TripIndicator.indicator == k)
            .order_by(Trip.started_at.desc()).limit(1))).first()  # fmt: skip
        if r:
            driving.append(StressOut(indicator=k, name=name(k), unit=INDICATORS[k]["unit"],
                                     value=r.value, trip_id=r.trip_id))  # fmt: skip

    since = datetime.now(UTC) - timedelta(days=CLEARED_WINDOW_DAYS)
    anomalies = (await session.scalars(
        select(Anomaly).where(Anomaly.vehicle_id == vid,
                              (Anomaly.cleared_at.is_(None)) | (Anomaly.cleared_at >= since))
        .order_by(Anomaly.opened_at.desc()))).all()  # fmt: skip
    open_ = [_anomaly(a) for a in anomalies if a.cleared_at is None]
    cleared = [_anomaly(a) for a in anomalies if a.cleared_at is not None]
    levels = [r.level for r in out if r.level]
    overall = max(levels, key=RANK.get) if levels else "normal"
    return HealthOut(overall=overall, indicators=out, driving=driving, anomalies=open_,
                     recently_cleared=cleared)  # fmt: skip


@router.get("/health/{indicator}", response_model=IndicatorHistoryOut)
async def indicator_history(
    indicator: IndicatorPath, ctx: AsViewer, session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
):  # fmt: skip
    if indicator not in INDICATORS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such health indicator")
    v = ctx.vehicle
    rows = (await session.execute(
        select(TripIndicator.value, Trip.id, Trip.started_at)
        .join(Trip, Trip.id == TripIndicator.trip_id)
        .where(TripIndicator.vehicle_id == v.id, TripIndicator.indicator == indicator,
               Trip.started_at.is_not(None))
        .order_by(Trip.started_at, Trip.id))).all()  # fmt: skip
    meta, spec = INDICATORS[indicator], detect.SPECS[indicator]
    points = []
    if rows:
        if spec.detect:
            fam = detect.family(v.cylinders, v.displacement_l)
            prior = detect.PRIORS.get(fam, {}).get(indicator) if fam else None
            days = [r.started_at.timestamp() / DAY_S for r in rows]
            steps = detect.run([r.value for r in rows], days, spec, prior)
        else:
            steps = [None] * len(rows)
        for r, st in zip(rows, steps, strict=True):
            ok = st is not None and st.source != "none"
            points.append(PointOut(
                trip_id=r.id, started_at=r.started_at, value=r.value,
                typical=st.center if ok else None, spread=st.scale if ok else None,
                z=st.z if ok else None, level=st.level if st else "normal",
                confidence=CONFIDENCE[st.source] if st else "normal"))  # fmt: skip
    return IndicatorHistoryOut(indicator=indicator, name=name(indicator), system=meta["system"],
                               unit=meta["unit"], points=points[-limit:])  # fmt: skip
