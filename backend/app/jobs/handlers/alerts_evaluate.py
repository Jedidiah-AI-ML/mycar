"""`alerts.evaluate`: bring the car's alerts in line with its sources after a trip
(Phase 6, ADR-016). The last pipeline stage: it reads what health.score and dtc.interpret
just wrote. A health or maintenance alert that opens or rises is explained here (LLM,
cached; on the main worker, so it never delays a Stop-safely push), then each change worth
telling queues an `alert.notify` job."""

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.pipeline import next_stage
from app.jobs.queue import enqueue
from app.jobs.registry import job
from app.models import Trip, Vehicle
from app.services.alerts.explain import explain
from app.services.alerts.lifecycle import NOTIFY_KINDS, queue_notifications, reconcile
from app.services.alerts.rules import desired_alerts
from app.services.alerts.weekly import ensure_scheduled

log = logging.getLogger("app.jobs.alerts_evaluate")
NAME = "alerts.evaluate"


@job(NAME, max_attempts=5)
async def evaluate_alerts(payload: dict, session: AsyncSession) -> None:
    trip_id = uuid.UUID(payload["trip_id"])
    trip = await session.get(Trip, trip_id)
    if trip is None:
        return
    vehicle = await session.get(Vehicle, trip.vehicle_id)
    if vehicle is not None and vehicle.deleted_at is None:
        changes = await reconcile(session, vehicle.id, await desired_alerts(session, vehicle))
        for c in changes:
            if c.kind in NOTIFY_KINDS and c.alert.rule in ("health_anomaly", "maintenance"):
                await explain(session, c.alert)
        queued = await queue_notifications(session, changes)
        await ensure_scheduled(session)  # next Monday's weekly report, queued once
        log.info("alerts evaluated", extra={
            "trip_id": str(trip_id), "changes": [(c.alert.subject, c.kind) for c in changes],
            "notifications": queued})  # fmt: skip
    if (nxt := next_stage(NAME)) is not None:
        await enqueue(session, nxt, {"trip_id": str(trip_id)}, dedupe_key=f"{nxt}:{trip_id}")


@job("alert.notify", max_attempts=8)
async def notify_alert(payload: dict, session: AsyncSession) -> None:
    from app.models import Alert
    from app.services.notify import dispatch

    alert = await session.get(Alert, int(payload["alert_id"]))
    if alert is not None and alert.state != "resolved":
        await dispatch(session, alert, payload["kind"])
