"""The alert lifecycle: reconcile what *should* be open with what *is* (ADR-016).

`reconcile()` runs after every trip (the `alerts.evaluate` stage) with the list from
`rules.desired_alerts()`:
- **Open** an alert that should be open and isn't. A resolved alert for the same subject
  stays quiet for `reopen_cooldown_days`, unless the new tier is higher than the one it was
  resolved at, or it's Stop safely (safety is never muted).
- **Escalate** at once when the source's tier rises.
- **De-escalate** only after the lower tier has held for `deescalate_after_trips` trips, so a
  one-trip dip doesn't flap the alert.
- **Resolve** an alert whose source is gone (`resolved_by = source`). Critical-packet alerts
  have no continuous source: they resolve after `auto_resolve_after_trips` trips without a
  repeat (`auto`).
Owner actions: `acknowledge()` (seen; stays live) and `resolve_by_owner()`. When the owner
says it was repaired (`owner_repair`), the alert closes at once, even though the health
anomaly behind it takes ~17 trips to clear (Phase 5).

Every change is an `alert_events` row, and `reconcile()` returns the changes, so the
notifier (step 4) knows what to tell whom.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.models import Alert, AlertEvent, Trip
from app.services.alerts.rules import Desired, config, rank

CRITICAL = "critical"


@dataclass
class Change:
    alert: Alert
    kind: str  # opened / escalated / deescalated / resolved / reopened
    from_severity: str | None
    to_severity: str | None


def _event(session, a: Alert, kind: str, frm: str | None, to: str | None, *, user=None,
           note: str | None = None) -> Change:  # fmt: skip
    session.add(AlertEvent(alert_id=a.id, kind=kind, from_severity=frm, to_severity=to,
                           actor_user_id=user, note=note))  # fmt: skip
    return Change(a, kind, frm, to)


async def _live(session, vehicle_id) -> dict[tuple[str, str], Alert]:
    rows = (await session.scalars(select(Alert).where(
        Alert.vehicle_id == vehicle_id, Alert.state != "resolved"))).all()  # fmt: skip
    return {(a.rule, a.subject): a for a in rows}


async def _recently_resolved(session, vehicle_id, rule, subject, now) -> Alert | None:
    days = config()["lifecycle"]["reopen_cooldown_days"]
    return await session.scalar(
        select(Alert)
        .where(Alert.vehicle_id == vehicle_id, Alert.rule == rule, Alert.subject == subject,
               Alert.state == "resolved", Alert.resolved_at >= now - timedelta(days=days))
        .order_by(Alert.resolved_at.desc())
        .limit(1)
    )  # fmt: skip


def _resolve(session, a: Alert, by: str, now, *, user=None, note=None) -> Change:
    a.state, a.resolved_at, a.resolved_by = "resolved", now, by
    a.lower_trips, a.lower_severity = 0, None
    return _event(session, a, "resolved", a.severity, None, user=user, note=note)


async def open_alert(session, vehicle_id, d: Desired, now) -> Change | None:
    """Open (or, after the cooldown, re-open) an alert. None if the cooldown holds."""
    prev = await _recently_resolved(session, vehicle_id, d.rule, d.subject, now)
    if prev is not None and d.severity != "stop_safely" and rank(d.severity) <= rank(prev.severity):
        return None
    a = Alert(vehicle_id=vehicle_id, rule=d.rule, subject=d.subject, severity=d.severity,
              state="open", opened_at=now, last_raised_at=now, source_ref=d.source_ref)  # fmt: skip
    session.add(a)
    await session.flush()
    return _event(session, a, "reopened" if prev is not None else "opened", None, d.severity)


async def reconcile(session, vehicle_id, desired: list[Desired], *, now: datetime | None = None,
                    count_trip: bool = True) -> list[Change]:  # fmt: skip
    """Bring the car's alerts in line with `desired`. `count_trip`: this call follows a new
    trip (de-escalation and critical auto-resolve count trips; an API call doesn't)."""
    now = now or datetime.now(UTC)
    lc = config()["lifecycle"]
    live = await _live(session, vehicle_id)
    changes: list[Change] = []
    wanted = {(d.rule, d.subject): d for d in desired}

    for key, d in wanted.items():
        a = live.get(key)
        if a is None:
            if (c := await open_alert(session, vehicle_id, d, now)) is not None:
                changes.append(c)
            continue
        a.source_ref = d.source_ref or a.source_ref
        if rank(d.severity) > rank(a.severity):  # escalate at once
            frm, a.severity = a.severity, d.severity
            a.lower_trips, a.lower_severity = 0, None
            if a.state == "acknowledged":
                a.state = "open"  # a worse tier needs looking at again
            changes.append(_event(session, a, "escalated", frm, d.severity))
        elif rank(d.severity) < rank(a.severity):  # de-escalate only once it has held
            if count_trip:
                a.lower_trips = (a.lower_trips or 0) + 1
                a.lower_severity = d.severity
            if (a.lower_trips or 0) >= lc["deescalate_after_trips"]:
                frm, a.severity = a.severity, d.severity
                a.lower_trips, a.lower_severity = 0, None
                changes.append(_event(session, a, "deescalated", frm, d.severity))
        else:
            a.lower_trips, a.lower_severity = 0, None

    for key, a in live.items():
        if key in wanted:
            continue
        if a.rule == CRITICAL:
            quiet_needed = config()["rules"]["critical"]["auto_resolve_after_trips"]
            if count_trip and await _quiet_trips(session, a) >= quiet_needed:
                changes.append(_resolve(session, a, "auto", now))
            continue
        changes.append(_resolve(session, a, "source", now))
    await session.flush()
    return changes


async def _quiet_trips(session, a: Alert) -> int:
    """Trips the car has made since this critical alert was last raised or renewed."""
    n = await session.scalar(
        select(func.count())
        .select_from(Trip)
        .where(Trip.vehicle_id == a.vehicle_id, Trip.started_at > a.last_raised_at)
    )
    return int(n or 0)


async def raise_critical(session, vehicle_id, kind: str, *, now: datetime | None = None,
                         source_ref: str | None = None) -> Change | None:  # fmt: skip
    """The fast path (step 2): a Stop safely alert for a device critical packet. A repeat of
    a live one renews it (the auto-resolve trip count restarts) without a new alert."""
    now = now or datetime.now(UTC)
    tier = config()["rules"]["critical"]["tier"]
    live = (await _live(session, vehicle_id)).get((CRITICAL, kind))
    if live is not None:
        live.last_raised_at = now
        live.source_ref = source_ref or live.source_ref
        await session.flush()
        return None
    c = await open_alert(session, vehicle_id, Desired(CRITICAL, kind, tier, source_ref), now)
    await session.flush()
    return c


async def acknowledge(session, a: Alert, user_id) -> Change | None:
    if a.state != "open":
        return None
    a.state = "acknowledged"
    c = _event(session, a, "acknowledged", a.severity, a.severity, user=user_id)
    await session.flush()
    return c


async def resolve_by_owner(session, a: Alert, user_id, *, repaired: bool,
                           note: str | None = None) -> Change | None:  # fmt: skip
    if a.state == "resolved":
        return None
    c = _resolve(session, a, "owner_repair" if repaired else "owner", datetime.now(UTC),
                 user=user_id, note=note)  # fmt: skip
    await session.flush()
    return c


NOTIFY_KINDS = ("opened", "reopened", "escalated")


async def queue_notifications(session, changes: list[Change]) -> int:
    """An `alert.notify` job per change worth telling (opened, re-opened, escalated).
    Stop safely goes at priority 0, so the fast lane sends it (PRD 9: within 30 s)."""
    from app.jobs.queue import enqueue

    n = 0
    for c in changes:
        if c.kind not in NOTIFY_KINDS:
            continue
        a = c.alert
        urgent = a.severity == "stop_safely"
        await enqueue(
            session, "alert.notify", {"alert_id": a.id, "kind": c.kind},
            priority=0 if urgent else 50,
            dedupe_key=f"alert.notify:{a.id}:{c.kind}:{a.severity}",
        )  # fmt: skip
        n += 1
    return n
