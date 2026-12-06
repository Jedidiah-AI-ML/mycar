"""Notifications: who hears about an alert change, and how (Phase 6, ADR-017).

`dispatch()` is called by the `alert.notify` job for an alert that opened, re-opened or
rose. For **each person with access to the car** (decision Q2: owner, managers, viewers):
- **Push** at or above their `min_push_severity` (default Service soon). Not in their quiet
  hours (default 22:00-07:00, their time zone) and at most `push_cap_per_day` non-urgent
  pushes per car per day. **Stop safely ignores both**: safety is never muted.
- **Email** for Service soon and Stop safely (`email_tiers`), if they kept email on.
- A channel with no settings (no VAPID key, no SMTP password) is skipped, not an error.
- A subscription the push service says is gone (404 / 410) is removed.
Every attempt is a `notifications` row (sent / failed / skipped, and why): it feeds the cap
and the admin page.
"""

import logging
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select

from app.models import (
    Alert,
    Notification,
    NotificationPrefs,
    PushSubscription,
    User,
    Vehicle,
    VehicleAccess,
)
from app.services.alerts.rules import config, rank
from app.services.alerts.score import TIER_WORDS, label
from app.services.notify import email, push

log = logging.getLogger("app.notify")
DEFAULT_PREFS = {
    "push": True, "email": True, "min_push_severity": "service_soon",
    "quiet_start": time(22, 0), "quiet_end": time(7, 0), "weekly_email": False,
}  # fmt: skip


def user_tz(name: str | None):
    """The user's time zone (tzdata ships the database, so this works on Windows and in the
    slim image too); unknown names fall back to West Africa Time."""
    try:
        return ZoneInfo(name or "Africa/Lagos")
    except (ZoneInfoNotFoundError, ValueError):
        from app.services.usage import LAGOS

        return LAGOS


def in_quiet_hours(now_local: time, start: time, end: time) -> bool:
    if start == end:
        return False
    if start < end:
        return start <= now_local < end
    return now_local >= start or now_local < end  # e.g. 22:00-07:00 spans midnight


async def recipients(session, vehicle_id) -> list[tuple[User, dict]]:
    rows = (await session.execute(
        select(User, NotificationPrefs)
        .join(VehicleAccess, VehicleAccess.user_id == User.id)
        .outerjoin(NotificationPrefs, NotificationPrefs.user_id == User.id)
        .where(VehicleAccess.vehicle_id == vehicle_id, VehicleAccess.revoked_at.is_(None),
               User.deleted_at.is_(None))
        .order_by(User.created_at))).all()  # fmt: skip
    out = []
    for user, p in rows:
        prefs = dict(DEFAULT_PREFS)
        if p is not None:
            prefs.update(push=p.push, email=p.email, min_push_severity=p.min_push_severity,
                         quiet_start=p.quiet_start, quiet_end=p.quiet_end,
                         weekly_email=p.weekly_email)  # fmt: skip
        out.append((user, prefs))
    return out


async def pushes_today(session, user_id, vehicle_id, tz, now: datetime) -> int:
    """Non-urgent pushes this person got about this car since their local midnight."""
    midnight = datetime.combine(now.astimezone(tz).date(), time(), tz).astimezone(UTC)
    return int(await session.scalar(
        select(func.count()).select_from(Notification)
        .join(Alert, Alert.id == Notification.alert_id)
        .where(Notification.user_id == user_id, Notification.channel == "push",
               Notification.status == "sent", Notification.ts >= midnight,
               Alert.vehicle_id == vehicle_id,
               Alert.severity != config()["notify"]["urgent"])) or 0)  # fmt: skip


def car_name(v: Vehicle) -> str:
    return v.nickname or f"your {v.make} {v.model}"


def push_payload(alert: Alert, kind: str) -> dict:
    """No personal data: no car name, no VIN. The app fetches details after login."""
    tier = TIER_WORDS[alert.severity]
    verb = "is worse" if kind == "escalated" else "needs attention"
    return {"title": f"{tier}: {label(alert.rule, alert.subject)}",
            "body": f"AutoCare: something on your car {verb}. Open the app for details.",
            "alert_id": alert.id, "severity": alert.severity,
            "url": f"/alerts/{alert.id}"}  # fmt: skip


async def email_text(session, alert: Alert, v: Vehicle) -> tuple[str, str]:
    from app.core.config import get_settings
    from app.services.alerts.explain import latest

    tier = TIER_WORDS[alert.severity]
    subject = f"AutoCare {tier}: {label(alert.rule, alert.subject)} on {car_name(v)}"
    ex = await latest(session, alert)
    lines = [f"{tier}: {label(alert.rule, alert.subject)}", ""]
    if ex is not None:
        lines += [ex.explanation.summary, "", f"What to do now: {ex.explanation.what_to_do_now}"]
    lines += ["", f"Details: {get_settings().app_base_url}/vehicles/{v.id}/alerts/{alert.id}",
              "", "You get this because you have access to this car in AutoCare. You can turn "
              "emails off in your notification settings."]  # fmt: skip
    return subject, "\n".join(lines)


def _log(session, alert, user, channel, status, reason=None, *, now: datetime) -> None:
    # Stamped with dispatch's `now`: the same clock the daily cap counts with.
    session.add(Notification(alert_id=alert.id, user_id=user.id, channel=channel, status=status,
                             reason=reason, ts=now))  # fmt: skip


async def _push_to(session, alert, user, payload) -> str:
    subs = (await session.scalars(select(PushSubscription).where(
        PushSubscription.user_id == user.id))).all()  # fmt: skip
    if not subs:
        return "skipped:no push subscription"
    ok = False
    errors = []
    for sub in subs:
        status = await push.send(sub.endpoint, sub.p256dh, sub.auth, payload)
        if 200 <= status < 300:
            ok, sub.last_ok_at = True, datetime.now(UTC)
        elif status in (404, 410):
            await session.delete(sub)  # the browser unsubscribed or the subscription expired
            errors.append(f"{status} (subscription removed)")
        else:
            errors.append(str(status))
    return "sent" if ok else "failed:" + ", ".join(errors)


async def dispatch(session, alert: Alert, kind: str, *, now: datetime | None = None) -> int:
    """Tell the people who should hear about this alert change. Returns messages sent."""
    now = now or datetime.now(UTC)
    n = config()["notify"]
    urgent = alert.severity == n["urgent"]
    v = await session.get(Vehicle, alert.vehicle_id)
    payload = push_payload(alert, kind)
    sent = 0
    for user, prefs in await recipients(session, alert.vehicle_id):
        tz = user_tz(user.timezone)
        # --- push
        if not prefs["push"]:
            _log(session, alert, user, "push", "skipped", "push turned off", now=now)
        elif not urgent and rank(alert.severity) < rank(prefs["min_push_severity"]):
            _log(session, alert, user, "push", "skipped", "below this person's push level", now=now)
        elif not urgent and in_quiet_hours(now.astimezone(tz).time(), prefs["quiet_start"],
                                           prefs["quiet_end"]):  # fmt: skip
            _log(session, alert, user, "push", "skipped", "quiet hours", now=now)
        elif (
            not urgent
            and await pushes_today(session, user.id, v.id, tz, now) >= n["push_cap_per_day"]
        ):
            _log(session, alert, user, "push", "skipped", "daily push cap reached", now=now)
        elif not push.configured():
            _log(session, alert, user, "push", "skipped", "web push not configured", now=now)
        else:
            res = await _push_to(session, alert, user, payload)
            status, _, reason = res.partition(":")
            _log(session, alert, user, "push", status, reason or None, now=now)
            sent += status == "sent"
        # --- email
        if alert.severity not in n["email_tiers"]:
            pass  # in-app (and the weekly report) only: nothing to log
        elif not prefs["email"]:
            _log(session, alert, user, "email", "skipped", "email turned off", now=now)
        elif not email.configured():
            _log(session, alert, user, "email", "skipped", "email not configured", now=now)
        else:
            subject, text = await email_text(session, alert, v)
            try:
                await email.send(user.email, subject, text)
                _log(session, alert, user, "email", "sent", now=now)
                sent += 1
            except Exception as e:  # noqa: BLE001 - recorded; the job doesn't retry a send
                _log(session, alert, user, "email", "failed", f"{type(e).__name__}"[:200], now=now)
    alert.last_notified_at, alert.last_notified_severity = now, alert.severity
    await session.flush()
    log.info("alert notified", extra={"alert_id": alert.id, "kind": kind, "sent": sent})
    return sent
