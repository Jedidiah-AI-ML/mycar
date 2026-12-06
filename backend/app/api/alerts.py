"""Alerts, the health score and weekly reports (Phase 6 step 5). Alerts are made by the
pipeline (`alerts.evaluate`, `alert.critical`); people read them, acknowledge them and say
what was repaired here.

- `GET  /vehicles/{id}/alerts` (viewer+): the score, open alerts (most urgent first) and
  alerts resolved in the last 30 days, each with its plain explanation.
- `GET  /vehicles/{id}/alerts/{alert_id}` (viewer+): one alert, with its history and any
  repair feedback.
- `POST /vehicles/{id}/alerts/{alert_id}/acknowledge` (viewer+): "seen" (stays live).
- `POST /vehicles/{id}/alerts/{alert_id}/resolve` (manager+): closes it, with what the
  mechanic did (Layer 5 labels, PRD 5). "Repaired" closes it at once, even while the health
  anomaly behind it is still clearing.
- `GET  /vehicles/{id}/score` (viewer+), `GET /vehicles/{id}/reports/weekly` (viewer+).
- `GET  /alert-repair-choices` (any signed-in user): the repair choices.
"""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import yaml
from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import AsManager, AsViewer, CurrentUser, SessionDep
from app.models import Alert, AlertEvent, DtcEvent, Insight, RepairFeedback
from app.schemas.alerts import (
    AlertDetailOut,
    AlertEventOut,
    AlertOut,
    AlertsOut,
    DeductionOut,
    RepairOut,
    ResolveIn,
    ScoreOut,
    WeeklyReportOut,
)
from app.schemas.codes import ExplanationOut
from app.services import audit
from app.services.alerts import explain as alert_explain
from app.services.alerts import lifecycle, score, weekly
from app.services.alerts.rules import rank
from app.services.dtc.build import generic_context
from app.services.dtc.interpret import fallback, latest, subject

router = APIRouter(prefix="/vehicles/{vehicle_id}", tags=["alerts"])
choices_router = APIRouter(tags=["alerts"])
RESOLVED_WINDOW_DAYS = 30
REPAIRS = Path(__file__).resolve().parents[1] / "config" / "alerts" / "repairs.yaml"


@lru_cache
def repair_choices() -> dict[str, str]:
    return yaml.safe_load(REPAIRS.read_text(encoding="utf-8"))["choices"]


async def _explanation(session, a: Alert) -> ExplanationOut | None:
    if a.rule == "fault_code":  # the Phase 4 explanation of the code
        e = None
        if a.source_ref and a.source_ref.startswith("dtc:"):
            e = await session.get(DtcEvent, int(a.source_ref.split(":", 1)[1]))
        status_ = e.status.value if e else "stored"
        stored = (await latest(session, a.vehicle_id, [subject(a.subject, status_)])).get(
            subject(a.subject, status_)
        )
        if stored is not None:
            return ExplanationOut(**stored.content, source=stored.source,
                                  prompt_version=stored.prompt_version,
                                  generated_at=stored.created_at)  # fmt: skip
        answer, source = fallback(generic_context(a.subject, status_))
        return ExplanationOut(**answer.model_dump(), source=source)
    r = await alert_explain.latest(session, a)
    if r is None:
        return None
    src = "personalised" if r.source == "personalised" else "template"
    return ExplanationOut(**r.explanation.model_dump(), source=src)


async def _alert_out(session, a: Alert, *, explain: bool = True) -> AlertOut:
    return AlertOut(
        id=a.id, rule=a.rule, subject=a.subject, title=score.label(a.rule, a.subject),
        severity=a.severity, state=a.state, opened_at=a.opened_at, updated_at=a.updated_at,
        resolved_at=a.resolved_at, resolved_by=a.resolved_by,
        explanation=await _explanation(session, a) if explain else None,
    )  # fmt: skip


def _score_out(s: score.Score) -> ScoreOut:
    return ScoreOut(score=s.score, band=s.band,
                    deductions=[DeductionOut(alert_id=d.alert_id, points=d.points,
                                             reason=d.reason) for d in s.deductions])  # fmt: skip


async def _get_alert(session, vehicle_id, alert_id: int) -> Alert:
    a = await session.get(Alert, alert_id)
    if a is None or a.vehicle_id != vehicle_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert not found")
    return a


@router.get("/alerts", response_model=AlertsOut)
async def list_alerts(ctx: AsViewer, session: SessionDep):
    vid = ctx.vehicle.id
    since = datetime.now(UTC) - timedelta(days=RESOLVED_WINDOW_DAYS)
    rows = (await session.scalars(
        select(Alert).where(Alert.vehicle_id == vid,
                            (Alert.state != "resolved") | (Alert.resolved_at >= since))
    )).all()  # fmt: skip
    live = sorted((a for a in rows if a.state != "resolved"),
                  key=lambda a: (-rank(a.severity), a.opened_at))  # fmt: skip
    done = sorted((a for a in rows if a.state == "resolved"), key=lambda a: a.resolved_at,
                  reverse=True)  # fmt: skip
    return AlertsOut(
        score=_score_out(score.compute(live)),
        open=[await _alert_out(session, a) for a in live],
        recently_resolved=[await _alert_out(session, a, explain=False) for a in done],
    )


@router.get("/alerts/{alert_id}", response_model=AlertDetailOut)
async def get_alert(alert_id: int, ctx: AsViewer, session: SessionDep):
    a = await _get_alert(session, ctx.vehicle.id, alert_id)
    events = (await session.scalars(select(AlertEvent).where(AlertEvent.alert_id == a.id)
                                    .order_by(AlertEvent.ts, AlertEvent.id))).all()  # fmt: skip
    repairs = (await session.scalars(select(RepairFeedback).where(
        RepairFeedback.alert_id == a.id).order_by(RepairFeedback.created_at))).all()  # fmt: skip
    base = await _alert_out(session, a)
    ch = repair_choices()
    return AlertDetailOut(
        **base.model_dump(),
        events=[AlertEventOut(ts=e.ts, kind=e.kind, from_severity=e.from_severity,
                              to_severity=e.to_severity, note=e.note) for e in events],
        repairs=[RepairOut(went_to_mechanic=r.went_to_mechanic, fixed=list(r.fixed),
                           fixed_labels=[ch.get(k, k) for k in r.fixed], notes=r.notes,
                           created_at=r.created_at) for r in repairs],
    )  # fmt: skip


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertOut)
async def acknowledge(alert_id: int, ctx: AsViewer, session: SessionDep):
    a = await _get_alert(session, ctx.vehicle.id, alert_id)
    if a.state == "resolved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This alert is already resolved")
    await lifecycle.acknowledge(session, a, ctx.user.id)
    await session.commit()
    await session.refresh(a)  # updated_at is set by the database on commit
    return await _alert_out(session, a)


@router.post("/alerts/{alert_id}/resolve", response_model=AlertOut)
async def resolve(alert_id: int, body: ResolveIn, ctx: AsManager, session: SessionDep):
    a = await _get_alert(session, ctx.vehicle.id, alert_id)
    if a.state == "resolved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This alert is already resolved")
    unknown = sorted(set(body.fixed) - set(repair_choices()))
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"Unknown repair choices: {unknown}")  # fmt: skip
    session.add(RepairFeedback(alert_id=a.id, vehicle_id=a.vehicle_id, user_id=ctx.user.id,
                               went_to_mechanic=body.went_to_mechanic, fixed=body.fixed,
                               notes=body.notes))  # fmt: skip
    await lifecycle.resolve_by_owner(session, a, ctx.user.id, repaired=body.repaired,
                                     note=(body.notes or "")[:300] or None)  # fmt: skip
    await audit.record(session, ctx.user.id, "alert.resolve", "vehicle", ctx.vehicle.id,
                       alert_id=a.id, repaired=body.repaired, fixed=body.fixed)  # fmt: skip
    await session.commit()
    await session.refresh(a)  # updated_at is set by the database on commit
    return await _alert_out(session, a, explain=False)


@router.get("/score", response_model=ScoreOut)
async def car_score(ctx: AsViewer, session: SessionDep):
    return _score_out(await score.vehicle_score(session, ctx.vehicle.id))


@router.get("/reports/weekly", response_model=list[WeeklyReportOut])
async def weekly_reports(ctx: AsViewer, session: SessionDep,
                         limit: Annotated[int, Query(ge=1, le=52)] = 8):  # fmt: skip
    rows = (await session.scalars(
        select(Insight).where(Insight.vehicle_id == ctx.vehicle.id, Insight.kind == weekly.KIND)
        .order_by(Insight.subject.desc()).limit(limit))).all()  # fmt: skip
    return [WeeklyReportOut(week_start=r.content["week_start"], created_at=r.created_at,
                            report=r.content) for r in rows]  # fmt: skip


@choices_router.get("/alert-repair-choices", response_model=dict[str, str])
async def get_repair_choices(user: CurrentUser):
    return repair_choices()
