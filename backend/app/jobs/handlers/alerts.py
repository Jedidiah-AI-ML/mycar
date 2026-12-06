"""Critical packets from the device: the Stop-safely fast path (PRD 5 and 9; Phase 6).

The device sends a small critical packet the moment it sees a Stop-safely condition
(coolant too hot, voltage collapsing while driving, severe misfire). The gateway stores it
and queues this job at **priority 0**, which the fast-lane worker runs at once (it never
waits behind a slow job). Deterministic: the packet's kind -> a Stop safely alert, with no
model and no LLM. A repeat of a live alert renews it rather than adding a second one.
Then `alert.notify` is queued at priority 0 too: PRD 9 asks for the push within 30 s.
"""

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.registry import job
from app.services import audit
from app.services.alerts.lifecycle import queue_notifications, raise_critical

log = logging.getLogger("app.jobs.alerts")


@job("alert.critical", max_attempts=10)
async def critical(payload: dict, session: AsyncSession) -> None:
    log.warning("critical condition reported by device", extra=payload)
    await audit.record(
        session, None, "device.critical", "vehicle", payload["vehicle_id"],
        kind=payload["kind"], device_id=payload["device_id"], ts_ms=payload["ts_ms"],
    )  # fmt: skip
    change = await raise_critical(session, uuid.UUID(payload["vehicle_id"]), payload["kind"],
                                  source_ref=f"critical:{payload.get('trip_id')}")  # fmt: skip
    if change is not None:
        await queue_notifications(session, [change])
