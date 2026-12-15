"""`GET /fleet` (Phase 7, PRD 6.11): every car you can see, most urgent first.

The order (SEED W5): the worst open alert tier (Stop safely first), then the lowest health
score, then the car whose device was seen longest ago. One row per car, small enough for a
phone on a slow network.
"""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.api.live import device_brief, latest_trip
from app.models import Alert, Vehicle, VehicleAccess
from app.models.alerts import TIERS
from app.schemas.web import DeviceBrief, TripBrief
from app.services.alerts.score import compute

router = APIRouter(tags=["web"])


class FleetCar(BaseModel):
    vehicle_id: uuid.UUID
    name: str
    make: str
    model: str
    year: int
    my_role: str
    score: int
    band: str
    worst_tier: str | None  # the most urgent open alert, if any
    open_alerts: int
    device: DeviceBrief | None
    latest_trip: TripBrief | None


def _sort_key(c: FleetCar):
    tier = -TIERS.index(c.worst_tier) if c.worst_tier else 1
    seen = c.device.last_seen_at.timestamp() if c.device and c.device.last_seen_at else 0.0
    return (tier, c.score, seen)


@router.get("/fleet", response_model=list[FleetCar])
async def fleet(user: CurrentUser, session: SessionDep) -> list[FleetCar]:
    rows = (await session.execute(
        select(Vehicle, VehicleAccess.role)
        .join(VehicleAccess, VehicleAccess.vehicle_id == Vehicle.id)
        .where(VehicleAccess.user_id == user.id, VehicleAccess.revoked_at.is_(None),
               Vehicle.deleted_at.is_(None)))).all()  # fmt: skip
    cars = []
    for v, role in rows:
        alerts = (await session.scalars(select(Alert).where(
            Alert.vehicle_id == v.id, Alert.state != "resolved"))).all()  # fmt: skip
        sc = compute(alerts)
        worst = max((a.severity for a in alerts), key=TIERS.index, default=None)
        cars.append(FleetCar(
            vehicle_id=v.id, name=v.nickname or f"{v.make} {v.model}", make=v.make,
            model=v.model, year=v.year, my_role=str(role), score=sc.score, band=sc.band,
            worst_tier=worst, open_alerts=len(alerts),
            device=await device_brief(session, v.id), latest_trip=await latest_trip(session, v.id),
        ))  # fmt: skip
    return sorted(cars, key=_sort_key)
