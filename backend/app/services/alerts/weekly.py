"""The weekly health report (Phase 6, PRD 5 Layer 4).

Every Monday 07:00 Lagos, for each active car, the week just ended (Monday to Monday):
- the health score now, and its change since last week's report (a formula, not the LLM);
- km and trips this week;
- alerts opened or worsened, and alerts resolved, this week; what is open now;
- services due within 30 days (the Phase 3 forecast);
- **one tip**: from the LLM (`weekly_tip.v1`, decision Q4), grounded in the week's facts
  and cached, or else one from the curated list (`config/alerts/tips.yaml`, SEED A8).
Stored as an insight (kind `weekly_report`, one per car and week); emailed to people who
chose the weekly email (off by default, decision Q5).

**Scheduling without a cron (ADR-008):** `ensure_scheduled()` queues the next Monday's
`weekly.reports` job once (a dedupe key), and the `alerts.evaluate` stage calls it after
every trip. When nothing drives, nothing is queued and the database can sleep.
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.llm import client
from app.llm.prompting import load_prompt
from app.models import Alert, AlertEvent, Insight, Trip, Vehicle
from app.services.alerts.score import TIER_WORDS, label, vehicle_score
from app.services.dtc.build import _usage
from app.services.dtc.context import CODE_RE
from app.services.maintenance_vehicle import forecast_vehicle
from app.services.usage import LAGOS

log = logging.getLogger("app.weekly")
KIND = "weekly_report"
JOB = "weekly.reports"
PROMPT_VERSION = "weekly_tip.v1"
TIPS = Path(__file__).resolve().parents[2] / "config" / "alerts" / "tips.yaml"
REPORT_HOUR = time(7, 0)  # SEED - validate (A7): Monday 07:00 Lagos


@lru_cache
def tips() -> tuple[str, ...]:
    return tuple(yaml.safe_load(TIPS.read_text(encoding="utf-8"))["tips"])


def next_run(now: datetime) -> datetime:
    """The next Monday 07:00 Lagos strictly after `now` (UTC)."""
    local = now.astimezone(LAGOS)
    days = (7 - local.weekday()) % 7
    at = datetime.combine(local.date() + timedelta(days=days), REPORT_HOUR, LAGOS)
    if at <= local:
        at += timedelta(days=7)
    return at.astimezone(UTC)


async def ensure_scheduled(session, now: datetime | None = None) -> None:
    from app.jobs.queue import enqueue

    at = next_run(now or datetime.now(UTC))
    await enqueue(session, JOB, {"for": at.isoformat()}, run_at=at,
                  dedupe_key=f"{JOB}:{at.date().isoformat()}")  # fmt: skip


def week_of(run_at: datetime) -> tuple[date, datetime, datetime]:
    """The week a report at `run_at` covers: the Monday-to-Monday (Lagos) just ended."""
    local_day = run_at.astimezone(LAGOS).date()
    monday = local_day - timedelta(days=local_day.weekday())
    start_local = datetime.combine(monday - timedelta(days=7), time(), LAGOS)
    return (
        start_local.date(),
        start_local.astimezone(UTC),
        (start_local + timedelta(days=7)).astimezone(UTC),
    )


class _Tip(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tip: str = Field(min_length=20, max_length=320)


@dataclass
class Report:
    content: dict
    tip_source: str  # personalised / template


async def facts(session, v: Vehicle, start: datetime, end: datetime) -> dict:
    in_week = (Trip.vehicle_id == v.id, Trip.started_at >= start, Trip.started_at < end)
    km, n = (await session.execute(
        select(func.coalesce(func.sum(Trip.distance_km), 0.0), func.count()).where(*in_week)
    )).one()  # fmt: skip
    events = (await session.execute(
        select(AlertEvent.kind, AlertEvent.to_severity, Alert.rule, Alert.subject, Alert.severity)
        .join(Alert, Alert.id == AlertEvent.alert_id)
        .where(Alert.vehicle_id == v.id, AlertEvent.ts >= start, AlertEvent.ts < end)
        .order_by(AlertEvent.ts))).all()  # fmt: skip
    raised = {}
    resolved = {}
    for kind, to, rule, subj, sev in events:
        what = label(rule, subj)
        if kind in ("opened", "reopened", "escalated"):
            raised[what] = TIER_WORDS[to or sev]
        elif kind == "resolved":
            resolved[what] = True
    open_ = (await session.scalars(select(Alert).where(
        Alert.vehicle_id == v.id, Alert.state != "resolved"))).all()  # fmt: skip
    fv = await forecast_vehicle(session, v)
    horizon = fv.today + timedelta(days=30)
    due = [{"service": f.name, "status": f.status,
            "due_date": f.due_date.isoformat() if f.due_date else None}
           for f in fv.forecasts
           if f.status in ("overdue", "due") or (f.status == "soon" and f.due_date
                                                 and f.due_date <= horizon)]  # fmt: skip
    usage = await _usage(session, v.id)
    return {
        "km": round(float(km), 1), "trips": int(n),
        "alerts_raised": [{"what": k, "tier": t} for k, t in raised.items()],
        "alerts_resolved": sorted(resolved),
        "open_alerts": [{"what": label(a.rule, a.subject), "tier": TIER_WORDS[a.severity]}
                        for a in sorted(open_, key=lambda a: (a.severity, a.id))],
        "services_due": due,
        "usage": usage.model_dump() if usage else None,
        "active_codes": sorted({a.subject for a in open_ if a.rule == "fault_code"}),
    }  # fmt: skip


async def tip_for(session, v: Vehicle, week_start: date, f: dict) -> tuple[str, str]:
    """(tip, source). The LLM grounded in the week's facts, else the curated list."""
    ctx = {"car": {"make": v.make, "model": v.model, "year": v.year},
           "open_alerts": f["open_alerts"], "services_due": f["services_due"],
           "usage": f["usage"], "active_codes": f["active_codes"]}  # fmt: skip
    canonical = json.dumps(ctx, sort_keys=True, separators=(",", ":"))
    h = hashlib.sha256(f"{PROMPT_VERSION}\n{canonical}".encode()).hexdigest()
    prompt = load_prompt(PROMPT_VERSION)
    res = await client.complete_json(
        session, purpose="weekly_tip", prompt_version=PROMPT_VERSION, system=prompt.system,
        user=prompt.render_user(context_json=canonical), input_hash=h, vehicle_id=v.id,
    )  # fmt: skip
    if res.ok:
        try:
            t = _Tip.model_validate(res.data).tip
            if not set(CODE_RE.findall(t)) - set(f["active_codes"]):
                return t, "personalised"
        except ValidationError:
            pass
    pick = int(hashlib.sha256(f"{v.id}:{week_start}".encode()).hexdigest(), 16) % len(tips())
    return tips()[pick], "template"


async def build_report(session, v: Vehicle, run_at: datetime) -> Report:
    week_start, start, end = week_of(run_at)
    f = await facts(session, v, start, end)
    s = await vehicle_score(session, v.id)
    prev = await session.scalar(
        select(Insight.content)
        .where(Insight.vehicle_id == v.id, Insight.kind == KIND,
               Insight.subject < f"week:{week_start.isoformat()}")
        .order_by(Insight.subject.desc()).limit(1)
    )  # fmt: skip
    tip, tip_source = await tip_for(session, v, week_start, f)
    content = {
        "week_start": week_start.isoformat(),
        "score": s.score, "band": s.band,
        "score_change": s.score - prev["score"] if prev else None,
        "deductions": [{"points": d.points, "reason": d.reason} for d in s.deductions],
        **{k: f[k] for k in ("km", "trips", "alerts_raised", "alerts_resolved", "open_alerts",
                              "services_due")},
        "tip": tip, "tip_source": tip_source,
    }  # fmt: skip
    return Report(content, tip_source)


async def store(session, v: Vehicle, report: Report) -> int:
    stmt = insert(Insight).values(
        vehicle_id=v.id, kind=KIND, subject=f"week:{report.content['week_start']}",
        content=report.content, source=report.tip_source, prompt_version=PROMPT_VERSION,
        input_hash=None,
    )  # fmt: skip
    stmt = stmt.on_conflict_do_update(
        constraint="uq_insights_cache",
        set_={"content": stmt.excluded.content, "source": stmt.excluded.source,
              "created_at": func.now()},
    ).returning(Insight.id)  # fmt: skip
    return int(await session.scalar(stmt))


def email_text(v: Vehicle, c: dict) -> tuple[str, str]:
    from app.services.notify import car_name

    name = car_name(v)
    change = "" if c["score_change"] is None else f" ({c['score_change']:+d} since last week)"
    lines = [f"Weekly health report for {name}, week of {c['week_start']}", "",
             f"Health score: {c['score']}/100, {c['band']}{change}",
             f"This week: {c['km']:,.0f} km over {c['trips']} trips", ""]  # fmt: skip
    if c["open_alerts"]:
        lines += ["Open alerts:"] + [f"- {a['what']}: {a['tier']}" for a in c["open_alerts"]] + [""]
    if c["services_due"]:
        lines += ["Services due soon:"] + [f"- {s['service']}: {s['status']}"
                                           for s in c["services_due"]] + [""]  # fmt: skip
    lines += [f"Tip: {c['tip']}", "",
              "You get this because you turned on the weekly email in AutoCare."]  # fmt: skip
    return f"AutoCare weekly report: {name}, score {c['score']}", "\n".join(lines)


async def run(session, run_at: datetime | None = None) -> int:
    """The `weekly.reports` job: a report for every active car. Returns how many."""
    from app.models import Notification, VehicleAccess
    from app.services.notify import email, recipients

    run_at = run_at or datetime.now(UTC)
    cars = (await session.scalars(
        select(Vehicle).where(Vehicle.deleted_at.is_(None))
        .where(select(VehicleAccess.id).where(VehicleAccess.vehicle_id == Vehicle.id,
                                              VehicleAccess.revoked_at.is_(None)).exists())
        .order_by(Vehicle.created_at))).all()  # fmt: skip
    for v in cars:
        report = await build_report(session, v, run_at)
        insight_id = await store(session, v, report)
        for user, prefs in await recipients(session, v.id):
            if not prefs["weekly_email"]:
                continue
            status, reason = "skipped", "email not configured"
            if email.configured():
                subject, text = email_text(v, report.content)
                try:
                    await email.send(user.email, subject, text)
                    status, reason = "sent", None
                except Exception as e:  # noqa: BLE001 - recorded, not retried
                    status, reason = "failed", type(e).__name__
            session.add(Notification(insight_id=insight_id, user_id=user.id, channel="email",
                                     status=status, reason=reason, ts=run_at))  # fmt: skip
        await session.flush()
    log.info("weekly reports", extra={"cars": len(cars), "for": run_at.isoformat()})
    return len(cars)
