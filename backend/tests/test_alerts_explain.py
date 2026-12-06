"""Phase 6 step 3 gate: alert explanations (fake LLM: no network, no cost) and the score.

- the context: direction and kind from the anomaly; no personal data; a stable hash
- a valid answer is stored and reused (no second call); a tier-breaking answer twice -> the
  template, cached (not re-bought); no key -> the template, not cached
- Stop safely and "codes cleared" are fixed templates (no LLM); fault codes aren't explained here
- the score's worked examples; the same alerts always give the same score
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select

from app.core.config import get_settings
from app.jobs.handlers.alerts_evaluate import evaluate_alerts
from app.llm import client
from app.models import Alert, Anomaly, Insight, LlmCall, Trip, TripStatus
from app.services.alerts import explain as ex
from app.services.alerts import score
from app.services.alerts.context import AlertContext
from tests.test_models import make_user, make_vehicle

NOW = datetime.now(UTC)
VIN = "JTDBR32E720123456"


class FakeLLM:
    """Answers in the right shape, copying the tier from the context unless told to lie."""

    def __init__(self, severity=None):
        self.severity, self.calls = severity, 0

    async def __call__(self, **kw):
        self.calls += 1
        ctx = json.loads(kw["messages"][1]["content"].split("CONTEXT (JSON):\n", 1)[1]
                         .split("\n\nExplain", 1)[0])  # fmt: skip
        body = {"summary": "AutoCare noticed a change worth knowing about for your car.",
                "severity": self.severity or ctx["severity"],
                "likely_causes": [{"cause": "A worn part", "why": "Common for this system."}],
                "what_to_do_now": "Have it checked at your next service.",
                "questions_for_mechanic": ["What did you check?"],
                "confidence": "medium"}  # fmt: skip
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(body)))],
            usage=SimpleNamespace(prompt_tokens=900, completion_tokens=250),
        )


@pytest.fixture
def llm(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", SecretStr("test-key"))
    monkeypatch.setattr(client, "_cost", lambda _r: 0.0003)

    def install(**kw) -> FakeLLM:
        f = FakeLLM(**kw)
        monkeypatch.setattr(client, "acompletion", f)
        return f

    return install


async def setup_anomaly(session, *, value=13.2, center=14.09, kind="level", level="service_soon"):
    owner = await make_user(session, f"{uuid.uuid4().hex[:8]}@example.com")
    v = await make_vehicle(session, owner, vin=VIN, engine="1ZZ-FE 1.8L I4")
    t = Trip(vehicle_id=v.id, device_boot=0, device_trip=1, status=TripStatus.complete,
             started_at=NOW - timedelta(hours=1), ended_at=NOW)  # fmt: skip
    session.add(t)
    await session.flush()
    a = Anomaly(vehicle_id=v.id, indicator="charging_v_idle", kind=kind, state=level,
                peak_level=level, opened_trip_id=t.id, opened_at=NOW,
                evidence={"value": value, "center": center})  # fmt: skip
    session.add(a)
    await session.flush()
    al = Alert(vehicle_id=v.id, rule="health_anomaly", subject="charging_v_idle",
               severity=level, source_ref=f"anomaly:{a.id}")  # fmt: skip
    session.add(al)
    await session.flush()
    return v, t, a, al


# ---------------------------------------------------------------- the context


async def test_the_context_has_direction_kind_and_no_personal_data(session):
    v, _, _, al = await setup_anomaly(session, kind="drift")
    ctx = await ex.build_context(session, al, v)
    assert ctx.health.indicator == "Charging voltage at idle"
    assert ctx.health.change == "lower than this car's usual" and ctx.health.how == "a slow drift"
    text = ctx.canonical_json()
    assert VIN not in text and str(v.id) not in text and "13.2" not in text  # words, not values
    assert ctx.input_hash("pv") == (await ex.build_context(session, al, v)).input_hash("pv")
    with pytest.raises(ValidationError):
        AlertContext(**ctx.model_dump(), vin=VIN)


# ---------------------------------------------------------------- the LLM path


async def test_a_valid_answer_is_stored_and_reused(session, llm):
    f = llm()
    _, _, _, al = await setup_anomaly(session)
    r = await ex.explain(session, al)
    assert r.source == "personalised" and r.explanation.severity == "service_soon"
    assert f.calls == 1
    r2 = await ex.explain(session, al)
    assert r2.source == "personalised" and f.calls == 1  # cached: no second call
    assert (await ex.latest(session, al)).source == "personalised"


async def test_a_tier_breaking_answer_becomes_the_template_and_is_not_rebought(session, llm):
    f = llm(severity="info")  # the rule says service_soon
    _, _, _, al = await setup_anomaly(session)
    r = await ex.explain(session, al)
    assert r.source == "template" and f.calls == 2 and "severity" in r.problems[0]
    assert r.explanation.severity == "service_soon"
    await ex.explain(session, al)
    assert f.calls == 2  # cached under the hash
    assert await session.scalar(select(func.count()).select_from(LlmCall)) == 2


async def test_without_a_key_it_is_the_template_and_not_cached(session):
    _, _, _, al = await setup_anomaly(session)
    r = await ex.explain(session, al)
    assert r.source == "template" and r.attempts == 0
    assert await session.scalar(select(func.count()).select_from(Insight)) == 0  # retried later


async def test_an_older_tier_s_answer_is_not_shown_for_a_new_tier(session, llm):
    llm()
    _, _, a, al = await setup_anomaly(session, level="watch")
    await ex.explain(session, al)
    al.severity = "service_soon"
    r = await ex.latest(session, al)
    assert r.source == "template" and r.explanation.severity == "service_soon"


# ---------------------------------------------------------------- fixed templates


async def test_stop_safely_and_codes_cleared_are_fixed_templates(session, llm):
    f = llm()
    owner = await make_user(session, "c@example.com")
    v = await make_vehicle(session, owner)
    crit = Alert(vehicle_id=v.id, rule="critical", subject="coolant_high", severity="stop_safely")
    r = await ex.explain(session, crit)
    assert r.source == "template" and r.explanation.severity == "stop_safely"
    text = r.explanation.what_to_do_now.lower()
    assert text.startswith("stop the car") and "radiator cap" in text and "cooled" in text
    cl = Alert(vehicle_id=v.id, rule="codes_cleared", subject="codes_cleared", severity="info")
    assert (await ex.explain(session, cl)).explanation.severity == "info"
    fc = Alert(vehicle_id=v.id, rule="fault_code", subject="P0171", severity="service_soon")
    assert await ex.explain(session, fc) is None  # Phase 4 explains fault codes
    assert f.calls == 0


# ---------------------------------------------------------------- the evaluate stage


async def test_the_stage_explains_a_new_health_alert(session, llm):
    f = llm()
    v, t, _, al = await setup_anomaly(session)
    await session.delete(al)  # let the stage open it from the anomaly itself
    await session.commit()
    await evaluate_alerts({"trip_id": str(t.id)}, session)
    await session.commit()
    row = await session.scalar(select(Insight).where(Insight.kind == "alert_explanation"))
    assert row is not None and row.source == "personalised" and f.calls == 1


# ---------------------------------------------------------------- the score


def a(severity, rule="health_anomaly", subject="charging_v_idle", id=1):
    return SimpleNamespace(id=id, rule=rule, subject=subject, severity=severity)


@pytest.mark.parametrize(
    ("alerts", "expected", "band"),
    [
        ([], 100, "Good"),
        ([a("info")], 100, "Good"),
        ([a("service_soon")], 85, "Good"),  # 85 is still Good
        ([a("service_soon"), a("watch", "maintenance", "engine_oil", 2)], 80, "Fair"),
        ([a("stop_safely", "critical", "coolant_high"), a("service_soon")], 45, "Needs attention"),
        ([a("stop_safely", id=i) for i in range(4)], 0, "Needs attention"),  # floor
    ],
)
def test_score_worked_examples(alerts, expected, band):
    s = score.compute(alerts)
    assert (s.score, s.band) == (expected, band)
    assert sum(d.points for d in s.deductions) == min(100, 100 - expected) or expected == 0


def test_score_deductions_are_explained_and_ordered():
    s = score.compute([a("watch", "maintenance", "engine_oil", 2),
                       a("stop_safely", "critical", "coolant_high", 3)])  # fmt: skip
    assert [d.points for d in s.deductions] == [40, 5]
    assert s.deductions[0].reason == "Stop-safely warning: coolant high: Stop safely"
    assert s.deductions[1].reason == "Service: engine oil: Watch"
    assert score.compute([a("watch")]) == score.compute([a("watch")])  # no randomness, no LLM
