"""Explain an alert in plain words (Phase 6, PRD 5 Layer 4; the ADR-013 rules apply).

| Alert | Explanation |
|---|---|
| health anomaly, maintenance | the LLM (`alert_explain.v1`), grounded; else a template |
| fault code | the Phase 4 explanation of that code (not made here) |
| critical (Stop safely), codes cleared | a fixed template only: no model, no delay, no drift |

LLM answers are cached in `insights` (kind `alert_explanation`) by the context's hash: the
same facts never cost a second call. Two rejected answers -> the template, cached under the
hash too (not re-bought). Skipped (no key / over budget / provider down) -> the template,
not cached, so it's retried next time. Severity always equals the rule's tier.
"""

from dataclasses import dataclass, field

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.llm import client
from app.llm.prompting import load_prompt
from app.llm.schemas import DtcExplanation
from app.models import Alert, Anomaly, DtcEvent, Insight, Vehicle
from app.services.alerts import templates
from app.services.alerts.context import AlertContext, HealthFacts, MaintenanceFacts
from app.services.dtc import definitions as dd
from app.services.dtc.build import _usage
from app.services.dtc.context import CODE_RE, Note, OtherCode, VehicleFacts
from app.services.dtc.notes import notes as all_notes
from app.services.health.indicators import INDICATORS
from app.services.health.names import name
from app.services.maintenance_vehicle import forecast_vehicle

PROMPT_VERSION = "alert_explain.v1"
PURPOSE = "alert_explain"
KIND = "alert_explanation"
MAX_ATTEMPTS = 2
SKIPPED = ("no_key", "over_budget", "provider_error")
# Health indicator systems -> the curated notes' systems (app/knowledge/).
NOTE_SYSTEMS = {"battery": "charging", "charging": "charging", "cooling": "cooling",
                "fuel_air": "fuel_air", "airflow": "fuel_air", "ignition": "ignition",
                "o2": "emissions", "catalyst": "emissions"}  # fmt: skip
MAINT_STATUS = {"overdue": "overdue", "due": "due now", "soon": "due soon"}


@dataclass
class ExplainResult:
    explanation: DtcExplanation
    source: str  # personalised (LLM) / template
    input_hash: str | None = None
    attempts: int = 0
    problems: list[str] = field(default_factory=list)


def subject(alert: Alert) -> str:
    return f"{alert.rule}:{alert.subject}"


def _notes(system: str | None, k: int = 2) -> tuple[Note, ...]:
    if system is None:
        return ()
    picked = [n for n in all_notes() if system in n.systems][:k]  # notes() is name-sorted
    return tuple(Note(title=n.title, text=n.text) for n in picked)


async def _active_codes(session, vehicle_id) -> tuple[OtherCode, ...]:
    rows = (await session.execute(select(DtcEvent.code, DtcEvent.status).where(
        DtcEvent.vehicle_id == vehicle_id, DtcEvent.cleared_at.is_(None)))).all()  # fmt: skip
    out = []
    for code, st in sorted({(c, s.value) for c, s in rows}):
        d = dd.get(code)
        out.append(OtherCode(code=code, status=st, description=d.desc if d else None))
    return tuple(out)


async def build_context(session, alert: Alert, vehicle: Vehicle) -> AlertContext | None:
    base = {
        "rule": alert.rule, "severity": alert.severity,
        "vehicle": VehicleFacts(make=vehicle.make, model=vehicle.model, year=vehicle.year,
                                engine=vehicle.engine),
        "active_codes": await _active_codes(session, vehicle.id),
        "usage": await _usage(session, vehicle.id),
    }  # fmt: skip
    if alert.rule == "health_anomaly":
        a = None
        if alert.source_ref and alert.source_ref.startswith("anomaly:"):
            a = await session.get(Anomaly, int(alert.source_ref.split(":", 1)[1]))
        ev = (a.evidence if a else {}) or {}
        higher = (ev.get("value") or 0) >= (ev.get("center") or 0)
        system = INDICATORS.get(alert.subject, {}).get("system", "engine")
        health = HealthFacts(
            indicator=name(alert.subject), system=system,
            change="higher than this car's usual" if higher else "lower than this car's usual",
            how="a slow drift" if a is not None and a.kind == "drift" else "a sudden change",
        )  # fmt: skip
        return AlertContext(**base, health=health, notes=_notes(NOTE_SYSTEMS.get(system)))
    if alert.rule == "maintenance":
        fv = await forecast_vehicle(session, vehicle)
        f = next((x for x in fv.forecasts if x.item == alert.subject), None)
        if f is None or f.status not in MAINT_STATUS:
            return None
        parts = [f"{f.interval_km:,} km" if f.interval_km else None,
                 f"{f.interval_months} months" if f.interval_months else None]  # fmt: skip
        interval = "every " + " or ".join(p for p in parts if p) if any(parts) else "on schedule"
        m = MaintenanceFacts(item=f.name, status=MAINT_STATUS[f.status], interval=interval)
        return AlertContext(**base, maintenance=m)
    return None


def grounding_problems(answer: DtcExplanation, ctx: AlertContext) -> list[str]:
    problems = []
    if answer.severity != ctx.severity:
        problems.append(f"severity {answer.severity!r} differs from the rule's {ctx.severity!r}")
    texts = [answer.summary, answer.what_to_do_now, *answer.questions_for_mechanic]
    texts += [t for c in answer.likely_causes for t in (c.cause, c.why)]
    if invented := sorted({m for t in texts for m in CODE_RE.findall(t)} - ctx.allowed_codes):
        problems.append(f"mentions codes not in its context: {invented}")
    return problems


async def _store(session, alert: Alert, ex: DtcExplanation, source: str, h: str) -> None:
    await session.execute(insert(Insight).values(
        vehicle_id=alert.vehicle_id, kind=KIND, subject=subject(alert),
        content=ex.model_dump(), source=source, prompt_version=PROMPT_VERSION, input_hash=h,
    ).on_conflict_do_nothing(constraint="uq_insights_cache"))  # fmt: skip


async def explain(session, alert: Alert) -> ExplainResult | None:
    """Make (or reuse) this alert's explanation. None for fault codes (Phase 4 explains
    those)."""
    if alert.rule == "critical":
        return ExplainResult(templates.critical(alert.subject), "template")
    if alert.rule == "codes_cleared":
        return ExplainResult(templates.codes_cleared(), "template")
    if alert.rule not in ("health_anomaly", "maintenance"):
        return None
    vehicle = await session.get(Vehicle, alert.vehicle_id)
    ctx = await build_context(session, alert, vehicle)
    if ctx is None:
        return None
    h = ctx.input_hash(PROMPT_VERSION)
    cached = await session.scalar(select(Insight).where(
        Insight.vehicle_id == alert.vehicle_id, Insight.kind == KIND,
        Insight.subject == subject(alert), Insight.input_hash == h))  # fmt: skip
    if cached is not None:
        return ExplainResult(DtcExplanation.model_validate(cached.content), cached.source, h)
    out = ExplainResult(templates.health_or_maintenance(ctx), "template", h)
    prompt = load_prompt(PROMPT_VERSION)
    user = prompt.render_user(context_json=ctx.canonical_json(), rule=alert.rule.replace("_", " "))
    for _ in range(MAX_ATTEMPTS):
        res = await client.complete_json(
            session, purpose=PURPOSE, prompt_version=PROMPT_VERSION, system=prompt.system,
            user=user, input_hash=h, vehicle_id=alert.vehicle_id,
        )  # fmt: skip
        if res.skipped:
            return out  # template, not cached: retried next time
        out.attempts += 1
        if res.fatal:
            out.problems.append(res.error or "provider error")
            return out
        if not res.ok:
            out.problems.append(res.error or "call failed")
            continue
        try:
            answer = DtcExplanation.model_validate(res.data)
        except ValidationError as e:
            out.problems.append(f"schema: {e.errors()[0]['loc']} {e.errors()[0]['msg']}")
            continue
        if problems := grounding_problems(answer, ctx):
            out.problems += problems
            continue
        out.explanation, out.source = answer, "personalised"
        await _store(session, alert, answer, "personalised", h)
        return out
    await _store(session, alert, out.explanation, "template", h)  # two rejected: don't re-buy
    return out


async def latest(session, alert: Alert) -> ExplainResult | None:
    """The stored explanation for this alert, or a template worked out now (no LLM call:
    for the API and notifications)."""
    if alert.rule == "critical":
        return ExplainResult(templates.critical(alert.subject), "template")
    if alert.rule == "codes_cleared":
        return ExplainResult(templates.codes_cleared(), "template")
    row = await session.scalar(
        select(Insight)
        .where(Insight.vehicle_id == alert.vehicle_id, Insight.kind == KIND,
               Insight.subject == subject(alert))
        .order_by(Insight.created_at.desc())
        .limit(1)
    )  # fmt: skip
    if row is not None:
        ex = DtcExplanation.model_validate(row.content)
        if ex.severity == alert.severity:  # an older tier's answer isn't shown for a new tier
            return ExplainResult(ex, row.source, row.input_hash)
    if alert.rule in ("health_anomaly", "maintenance"):
        vehicle = await session.get(Vehicle, alert.vehicle_id)
        ctx = await build_context(session, alert, vehicle)
        if ctx is not None:
            return ExplainResult(templates.health_or_maintenance(ctx), "template")
    return None
