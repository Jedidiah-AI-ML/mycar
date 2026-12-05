"""Phase 6 step 1 gate: alert rules and the lifecycle.

- each source maps to the right tier; pending codes are capped at Watch unless stop-safely
- reconcile is idempotent; one live alert per (car, rule, subject)
- escalation is immediate, de-escalation waits N trips, re-opening waits for the cooldown
  (unless the tier is higher, or Stop safely)
- the owner recording a repair resolves at once; the still-active source doesn't re-open it
- critical alerts: a repeat renews instead of duplicating; auto-resolve after N quiet trips
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import (
    Alert,
    AlertEvent,
    Anomaly,
    DtcEvent,
    DtcStatus,
    ServiceRecord,
    Trip,
    TripIndicator,
    TripStatus,
)
from app.services.alerts import lifecycle as lc
from app.services.alerts import rules
from app.services.alerts.rules import Desired
from app.services.service_rules import sync_to_db
from tests.test_models import make_user, make_vehicle

NOW = datetime.now(UTC)


async def car(session, **kw):
    owner = await make_user(session, f"{uuid.uuid4().hex[:8]}@example.com")
    return await make_vehicle(session, owner, **kw)


async def trip(session, v, at: datetime) -> Trip:
    t = Trip(vehicle_id=v.id, device_boot=0, device_trip=int(at.timestamp()) % 2**31,
             status=TripStatus.complete, started_at=at,
             ended_at=at + timedelta(minutes=30))  # fmt: skip
    session.add(t)
    await session.flush()
    return t


async def alerts(session, v, live_only=True):
    q = select(Alert).where(Alert.vehicle_id == v.id)
    if live_only:
        q = q.where(Alert.state != "resolved")
    return (await session.scalars(q.order_by(Alert.id))).all()


# ---------------------------------------------------------------- rules


@pytest.mark.parametrize(
    ("code", "status", "tier"),
    [
        ("P0171", "stored", "service_soon"),
        ("P0171", "pending", "watch"),  # Q3: pending capped at Watch
        ("P0217", "pending", "stop_safely"),  # ...unless the code means stop safely
        ("P0217", "stored", "stop_safely"),
        ("P0457", "pending", "info"),  # below the cap: unchanged
        ("P1234", "stored", "watch"),  # not in our list
    ],
)
def test_fault_code_tiers(code, status, tier):
    assert rules.fault_code_tier(code, status) == tier


async def test_sources_become_desired_alerts(session):
    await sync_to_db(session)  # the service-item catalogue (service_records reference it)
    v = await car(session, odometer_at_install_km=100_000,
                  installed_at=date.today() - timedelta(days=400))  # fmt: skip
    t = await trip(session, v, NOW - timedelta(days=1))
    session.add_all([
        Anomaly(vehicle_id=v.id, indicator="charging_v_idle", kind="level", state="service_soon",
                peak_level="service_soon", opened_trip_id=t.id, opened_at=NOW, evidence={}),
        Anomaly(vehicle_id=v.id, indicator="warmup_s", kind="drift", state="cleared",
                peak_level="watch", opened_trip_id=t.id, opened_at=NOW, cleared_at=NOW,
                evidence={}),
        DtcEvent(vehicle_id=v.id, code="P0171", status=DtcStatus.pending, first_seen=NOW,
                 last_seen=NOW),
        DtcEvent(vehicle_id=v.id, code="P0171", status=DtcStatus.stored, first_seen=NOW,
                 last_seen=NOW),
        ServiceRecord(vehicle_id=v.id, item_key="engine_oil",
                      done_on=date.today() - timedelta(days=200)),
        TripIndicator(trip_id=t.id, vehicle_id=v.id, indicator="km_since_clear", value=12, n=1),
    ])  # fmt: skip
    await session.flush()
    got = {(d.rule, d.subject): d.severity for d in await rules.desired_alerts(session, v)}
    assert got[("health_anomaly", "charging_v_idle")] == "service_soon"
    assert ("health_anomaly", "warmup_s") not in got  # cleared
    assert got[("fault_code", "P0171")] == "service_soon"  # stored beats pending: one alert
    assert got[("maintenance", "engine_oil")] == "watch"  # overdue
    assert got[("codes_cleared", "codes_cleared")] == "info"


# ---------------------------------------------------------------- reconcile


async def test_reconcile_opens_once_and_is_idempotent(session):
    v = await car(session)
    want = [Desired("fault_code", "P0171", "service_soon")]
    ch = await lc.reconcile(session, v.id, want)
    assert [(c.kind, c.to_severity) for c in ch] == [("opened", "service_soon")]
    assert await lc.reconcile(session, v.id, want) == []
    assert len(await alerts(session, v)) == 1


async def test_one_live_alert_per_subject_is_enforced_by_the_database(session):
    v = await car(session)
    for _ in range(2):
        session.add(Alert(vehicle_id=v.id, rule="fault_code", subject="P0171", severity="watch"))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_escalate_at_once_deescalate_after_trips(session):
    v = await car(session)
    await lc.reconcile(session, v.id, [Desired("health_anomaly", "charging_v_idle", "watch")])
    ch = await lc.reconcile(session, v.id, [Desired("health_anomaly", "charging_v_idle",
                                                    "service_soon")])  # fmt: skip
    assert [c.kind for c in ch] == ["escalated"]
    lower = [Desired("health_anomaly", "charging_v_idle", "watch")]
    for _ in range(4):
        assert await lc.reconcile(session, v.id, lower) == []  # holding, not yet
    ch = await lc.reconcile(session, v.id, lower)
    assert [(c.kind, c.to_severity) for c in ch] == [("deescalated", "watch")]


async def test_a_one_trip_dip_does_not_deescalate(session):
    v = await car(session)
    hi = [Desired("health_anomaly", "x", "service_soon")]
    await lc.reconcile(session, v.id, hi)
    for _ in range(3):
        await lc.reconcile(session, v.id, [Desired("health_anomaly", "x", "watch")])
    await lc.reconcile(session, v.id, hi)  # back up: the count restarts
    for _ in range(4):
        await lc.reconcile(session, v.id, [Desired("health_anomaly", "x", "watch")])
    [a] = await alerts(session, v)
    assert a.severity == "service_soon"


async def test_resolved_when_the_source_is_gone_and_cooldown_before_reopening(session):
    v = await car(session)
    want = [Desired("maintenance", "engine_oil", "watch")]
    await lc.reconcile(session, v.id, want)
    ch = await lc.reconcile(session, v.id, [])
    assert [(c.kind, c.alert.resolved_by) for c in ch] == [("resolved", "source")]
    assert await lc.reconcile(session, v.id, want) == []  # within the 7-day cooldown
    ch = await lc.reconcile(session, v.id, [Desired("maintenance", "engine_oil", "service_soon")])
    assert [c.kind for c in ch] == ["reopened"]  # a higher tier breaks the cooldown


async def test_stop_safely_is_never_muted_by_the_cooldown(session):
    v = await car(session)
    want = [Desired("fault_code", "P0217", "stop_safely")]
    await lc.reconcile(session, v.id, want)
    await lc.reconcile(session, v.id, [])
    ch = await lc.reconcile(session, v.id, want)
    assert [c.kind for c in ch] == ["reopened"]


async def test_after_the_cooldown_it_reopens(session):
    v = await car(session)
    want = [Desired("maintenance", "engine_oil", "watch")]
    await lc.reconcile(session, v.id, want, now=NOW - timedelta(days=10))
    await lc.reconcile(session, v.id, [], now=NOW - timedelta(days=9))
    # The cooldown is over: a fresh alert ("opened"; "reopened" is for breaking a cooldown).
    assert [c.kind for c in await lc.reconcile(session, v.id, want, now=NOW)] == ["opened"]


async def test_owner_repair_resolves_at_once_and_the_lingering_source_stays_quiet(session):
    v = await car(session)
    want = [Desired("health_anomaly", "charging_v_idle", "service_soon")]
    await lc.reconcile(session, v.id, want)
    [a] = await alerts(session, v)
    user = await make_user(session, "mech@example.com")
    c = await lc.resolve_by_owner(session, a, user.id, repaired=True, note="new alternator")
    assert c.kind == "resolved" and a.resolved_by == "owner_repair"
    # The Phase 5 anomaly behind it takes ~17 trips to clear; it must not re-open meanwhile.
    for _ in range(5):
        assert await lc.reconcile(session, v.id, want) == []
    assert await alerts(session, v) == []


async def test_acknowledged_alerts_reopen_on_escalation(session):
    v = await car(session)
    await lc.reconcile(session, v.id, [Desired("fault_code", "P0171", "watch")])
    [a] = await alerts(session, v)
    user = await make_user(session, "u2@example.com")
    assert (await lc.acknowledge(session, a, user.id)).kind == "acknowledged"
    assert a.state == "acknowledged" and await lc.acknowledge(session, a, user.id) is None
    await lc.reconcile(session, v.id, [Desired("fault_code", "P0171", "service_soon")])
    assert a.state == "open" and a.severity == "service_soon"


async def test_every_change_is_an_event(session):
    v = await car(session)
    await lc.reconcile(session, v.id, [Desired("fault_code", "P0171", "watch")])
    await lc.reconcile(session, v.id, [Desired("fault_code", "P0171", "service_soon")])
    await lc.reconcile(session, v.id, [])
    kinds = (await session.scalars(select(AlertEvent.kind).order_by(AlertEvent.id))).all()
    assert kinds == ["opened", "escalated", "resolved"]


# ---------------------------------------------------------------- critical alerts


async def test_critical_renews_instead_of_duplicating_and_auto_resolves(session):
    v = await car(session)
    c = await lc.raise_critical(session, v.id, "coolant_high", now=NOW - timedelta(hours=5))
    assert c.kind == "opened" and c.alert.severity == "stop_safely"
    assert (
        await lc.raise_critical(session, v.id, "coolant_high", now=NOW - timedelta(hours=4)) is None
    )
    assert await session.scalar(select(func.count()).select_from(Alert)) == 1
    [a] = await alerts(session, v)
    user = await make_user(session, "u3@example.com")
    await lc.acknowledge(session, a, user.id)  # must not restart the quiet-trip count
    for h in (3, 2):
        await trip(session, v, NOW - timedelta(hours=h))
        assert await lc.reconcile(session, v.id, []) == []  # reconcile never drops it early
    await trip(session, v, NOW - timedelta(hours=1))
    ch = await lc.reconcile(session, v.id, [])
    assert [(x.kind, x.alert.resolved_by) for x in ch] == [("resolved", "auto")]
