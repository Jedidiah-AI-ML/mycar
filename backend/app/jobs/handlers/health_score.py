"""`health.score`: the trip's health indicators, then the car's scores (Phase 5, ADR-014).

Runs after `trip.summarise` and before `dtc.interpret`. Re-running is harmless: the trip's
indicators are replaced and the car's history is replayed (app/services/health/score.py).
"""

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.pipeline import next_stage
from app.jobs.queue import enqueue
from app.jobs.registry import job
from app.models import Trip, Vehicle
from app.services.health.score import compute_trip, rescore

log = logging.getLogger("app.jobs.health_score")
NAME = "health.score"


@job(NAME, max_attempts=5)
async def score_trip_health(payload: dict, session: AsyncSession) -> None:
    trip_id = uuid.UUID(payload["trip_id"])
    trip = await session.get(Trip, trip_id)
    if trip is None:
        return
    vehicle = await session.get(Vehicle, trip.vehicle_id)
    if vehicle is not None and vehicle.deleted_at is None:
        values = await compute_trip(session, trip, vehicle)
        levels = await rescore(session, vehicle)
        log.info(
            "trip health scored",
            extra={"trip_id": str(trip_id), "indicators": len(values),
                   "raised": {k: v for k, v in levels.items() if v != "normal"}},
        )  # fmt: skip
    if (nxt := next_stage(NAME)) is not None:
        await enqueue(session, nxt, {"trip_id": str(trip_id)}, dedupe_key=f"{nxt}:{trip_id}")
