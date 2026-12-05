"""A vehicle's maintenance forecast from the database (Phase 3; shared since Phase 6).

`forecast_vehicle()` is what `GET /vehicles/{id}/maintenance` shows, and what the Phase 6
alert rules read: one computation, so the two can never disagree. Computed on read
(ADR-011).
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select

from app.models import ServiceRecord, Trip
from app.schemas.maintenance import WearSummary
from app.services.maintenance import ItemForecast, LastService, forecast_all
from app.services.service_rules import ResolvedRule, resolve, wear, wear_factors
from app.services.usage import LAGOS, Usage, usage_for


def lagos_today() -> date:
    return datetime.now(LAGOS).date()


def day_start(d: date) -> datetime:
    return datetime.combine(d, time(), LAGOS).astimezone(UTC)


async def _last_services(session, vehicle_id) -> dict[str, ServiceRecord]:
    """The newest record per item (a car has a handful of records: picked in Python)."""
    rows = (
        await session.scalars(
            select(ServiceRecord)
            .where(ServiceRecord.vehicle_id == vehicle_id)
            .order_by(ServiceRecord.done_on.desc(), ServiceRecord.id.desc())
        )
    ).all()
    newest: dict[str, ServiceRecord] = {}
    for r in rows:
        newest.setdefault(r.item_key, r)
    return newest


async def _km_since(session, vehicle_id, since: date) -> float:
    km = await session.scalar(
        select(func.coalesce(func.sum(Trip.distance_km), 0.0)).where(
            Trip.vehicle_id == vehicle_id, Trip.started_at >= day_start(since)
        )
    )
    return float(km)


async def _wear_window(session, vehicle_id, days: int) -> WearSummary:
    since = datetime.now(UTC) - timedelta(days=days)
    km, brakes, accels, idle, driving = (
        await session.execute(
            select(
                func.coalesce(func.sum(Trip.distance_km), 0.0),
                func.coalesce(func.sum(Trip.harsh_brake_n), 0),
                func.coalesce(func.sum(Trip.harsh_accel_n), 0),
                func.coalesce(func.sum(Trip.idle_s), 0),
                func.coalesce(func.sum(Trip.driving_s), 0),
            ).where(
                Trip.vehicle_id == vehicle_id,
                Trip.started_at >= since,
                Trip.summarised_at.is_not(None),
            )
        )
    ).one()
    km = float(km)
    engine_s = float(idle) + float(driving)
    return WearSummary(
        window_days=days,
        km_in_window=round(km, 1),
        harsh_brakes_per_100km=round(brakes / km * 100, 2) if km > 0 else None,
        harsh_accels_per_100km=round(accels / km * 100, 2) if km > 0 else None,
        idle_share=round(float(idle) / engine_s, 3) if engine_s > 0 else None,
    )


@dataclass
class VehicleForecast:
    today: date
    forecasts: list[ItemForecast]
    resolved: dict[str, ResolvedRule]
    usage: Usage
    wear: WearSummary


async def forecast_vehicle(session, v, today: date | None = None) -> VehicleForecast:
    today = today or lagos_today()
    resolved = resolve(v.make, v.model, v.engine, v.oil_type)
    usage = await usage_for(session, v)
    records = await _last_services(session, v.id)
    last = {k: LastService(r.done_on, r.odometer_km, r.before_install) for k, r in records.items()}
    from_trips = {
        k: await _km_since(session, v.id, r.done_on)
        for k, r in records.items()
        if r.odometer_km is None and not r.before_install
    }
    w = await _wear_window(session, v.id, wear().window_days)
    metrics = {
        "harsh_brakes_per_100km": w.harsh_brakes_per_100km,
        "harsh_accels_per_100km": w.harsh_accels_per_100km,
        "idle_share": w.idle_share,
    }
    factors = wear_factors({k: x for k, x in metrics.items() if x is not None}, w.km_in_window)
    forecasts = forecast_all(
        resolved, last, today=today, estimate_km=usage.estimate.km,
        km_per_day=usage.km_per_day.value, km_from_trips_since=from_trips, wear=factors,
    )  # fmt: skip
    return VehicleForecast(today, forecasts, resolved, usage, w)
