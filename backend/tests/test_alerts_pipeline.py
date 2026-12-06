"""Phase 6 step 2 gate: the alerts.evaluate stage, and the Stop-safely fast path.

- the stage opens, escalates and resolves alerts from real Phase 3-5 data, and queues one
  `alert.notify` per change worth telling (Stop safely at priority 0); re-running queues none
- a critical packet makes a Stop safely alert; a retried packet doesn't make a second
- the fast lane runs only priority-0 jobs
- **latency:** with the main worker busy on a slow job, packet -> alert -> notification is
  done in well under 30 s (PRD 9), by the fast lane
"""

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.jobs import wake
from app.jobs.handlers.alerts_evaluate import evaluate_alerts
from app.jobs.queue import enqueue
from app.jobs.registry import job
from app.jobs.worker import Worker
from app.models import Alert, Anomaly, DtcEvent, DtcStatus, Job, Trip, TripStatus
from tests.test_ingest import NOW_MS, at, make_rig, post  # noqa: F401 - fixture
from tests.test_jobs import fast_worker
from tests.test_models import make_user, make_vehicle

NOW = datetime.now(UTC)


async def car(session):
    owner = await make_user(session, f"{uuid.uuid4().hex[:8]}@example.com")
    return await make_vehicle(session, owner)


async def trip(session, v, hours_ago=1.0) -> Trip:
    at_ = NOW - timedelta(hours=hours_ago)
    t = Trip(vehicle_id=v.id, device_boot=0, device_trip=int(at_.timestamp()) % 2**31,
             status=TripStatus.complete, started_at=at_,
             ended_at=at_ + timedelta(minutes=30))  # fmt: skip
    session.add(t)
    await session.flush()
    return t


async def notify_jobs(session):
    rows = (await session.scalars(select(Job).where(Job.name == "alert.notify")
                                  .order_by(Job.id))).all()  # fmt: skip
    return [(r.payload["kind"], r.priority) for r in rows]


# ---------------------------------------------------------------- the stage


async def test_the_stage_opens_alerts_and_queues_notifications(session):
    v = await car(session)
    t = await trip(session, v)
    session.add_all([
        Anomaly(vehicle_id=v.id, indicator="charging_v_idle", kind="level", state="watch",
                peak_level="watch", opened_trip_id=t.id, opened_at=NOW, evidence={}),
        DtcEvent(vehicle_id=v.id, code="P0217", status=DtcStatus.stored, first_seen=NOW,
                 last_seen=NOW),
    ])  # fmt: skip
    await session.commit()
    await evaluate_alerts({"trip_id": str(t.id)}, session)
    await session.commit()
    live = {(a.rule, a.subject): a.severity for a in (await session.scalars(select(Alert))).all()}
    assert live == {("health_anomaly", "charging_v_idle"): "watch",
                    ("fault_code", "P0217"): "stop_safely"}  # fmt: skip
    assert sorted(await notify_jobs(session)) == [("opened", 0), ("opened", 50)]
    # Again, nothing new: no new alert, no new notification.
    await evaluate_alerts({"trip_id": str(t.id)}, session)
    await session.commit()
    assert len(await notify_jobs(session)) == 2


async def test_the_stage_escalates_and_resolves(session):
    v = await car(session)
    t = await trip(session, v)
    a = Anomaly(vehicle_id=v.id, indicator="charging_v_idle", kind="level", state="watch",
                peak_level="watch", opened_trip_id=t.id, opened_at=NOW, evidence={})  # fmt: skip
    session.add(a)
    await session.commit()
    await evaluate_alerts({"trip_id": str(t.id)}, session)
    a.state, a.peak_level = "service_soon", "service_soon"
    await session.commit()
    await evaluate_alerts({"trip_id": str(t.id)}, session)
    await session.commit()
    [al] = (await session.scalars(select(Alert))).all()
    assert al.severity == "service_soon"
    assert ("escalated", 50) in await notify_jobs(session)
    a.state, a.cleared_at = "cleared", NOW
    await session.commit()
    await evaluate_alerts({"trip_id": str(t.id)}, session)
    await session.commit()
    await session.refresh(al)
    assert al.state == "resolved" and al.resolved_by == "source"


# ---------------------------------------------------------------- the fast path


def critical_packet(rig, kind="coolant_high", trip_no=42):
    return {"v": 1, "device_id": rig.device_id, "boot": 17, "trip": trip_no, "t": NOW_MS - 500,
            "sent_at": NOW_MS - 400, "kind": kind,
            "values": {"coolant": 118, "rpm": 820, "speed": 0, "batt_v": 13.9}}  # fmt: skip


async def test_a_critical_packet_makes_one_stop_safely_alert(client, session, at):  # noqa: F811
    rig = await make_rig(client, session)
    for _ in range(2):  # the second is a retry after a lost ack
        assert (await post(client, rig, critical_packet(rig), kind="critical")).status_code == 200
    assert await fast_worker("w").run_until_empty() >= 1
    [a] = (await session.scalars(select(Alert))).all()
    assert (a.rule, a.subject, a.severity) == ("critical", "coolant_high", "stop_safely")
    assert await notify_jobs(session) == [("opened", 0)]
    # The same kind on a later trip renews the live alert rather than adding a second.
    assert (
        await post(client, rig, critical_packet(rig, trip_no=43), kind="critical")
    ).status_code == 200
    await fast_worker("w").run_until_empty()
    assert len((await session.scalars(select(Alert))).all()) == 1


@job("test.slow", max_attempts=1)
async def _slow(payload: dict, session) -> None:
    await asyncio.sleep(payload["seconds"])


async def test_the_fast_lane_only_takes_urgent_jobs(session):
    await enqueue(session, "test.slow", {"seconds": 0}, priority=100)
    await enqueue(session, "test.slow", {"seconds": 0}, priority=0)
    await session.commit()
    assert await Worker(worker_id="fast", max_priority=0).run_until_empty() == 1
    left = (await session.scalars(select(Job.priority).where(Job.status == "queued"))).all()
    assert left == [100]


async def test_stop_safely_is_handled_in_seconds_while_the_main_worker_is_busy(
    client,
    session,
    at,  # noqa: F811
):
    """PRD 9: pushed within 30 s of the critical packet. The main worker is stuck on a slow
    job (an LLM call can take a minute); the fast lane handles the packet regardless."""
    rig = await make_rig(client, session)
    await enqueue(session, "test.slow", {"seconds": 20}, priority=100)
    await session.commit()
    main = Worker(worker_id="main", max_idle_s=60)
    fast = Worker(worker_id="fast", max_priority=0, max_idle_s=60)
    wake.install(main._wake)
    wake.add(fast._wake)
    tasks = [asyncio.create_task(main.run()), asyncio.create_task(fast.run())]
    try:
        await asyncio.sleep(0.5)  # the main worker is now inside the 20 s job
        t0 = time.perf_counter()
        assert (await post(client, rig, critical_packet(rig), kind="critical")).status_code == 200
        done = None
        for _ in range(300):
            await asyncio.sleep(0.1)
            status = await session.scalar(
                select(Job.status)
                .where(Job.name == "alert.notify")
                .execution_options(populate_existing=True)
            )
            await session.rollback()  # see the workers' commits
            if status is not None and status.value == "succeeded":
                done = time.perf_counter() - t0
                break
        slow = await session.scalar(select(Job.status).where(Job.name == "test.slow"))
        assert done is not None and done < 30, done
        assert done < 5, f"took {done:.1f} s"  # in practice: well under the PRD's 30 s
        print(f"Stop safely: packet -> alert -> notification in {done:.2f} s")
        assert slow.value == "running"  # it never waited for the main worker
    finally:
        main.stop()
        fast.stop()
        wake.install(None)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
