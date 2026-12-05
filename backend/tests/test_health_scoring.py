"""Phase 5 step 4 gate: the backend reproduces the notebooks, and the health.score stage.

- **Reproduce:** on the notebook's fixture trips and series (tests/data/health_reproduce.json,
  written by `ml.health.fixtures`), the backend gives the same indicator values (to 1e-6)
  and the same decisions (exactly).
- The config still matches the notebook reports it was generated from.
- Through the database: readings -> trip_indicators (float32 readings: to 1e-4) -> replayed
  scores -> baselines and anomaly episodes; re-runs don't duplicate; late data that removes
  an episode removes it; the stage hands on to dtc.interpret.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import yaml
from sqlalchemy import func, select

from app.gateway.signals import catalogue
from app.jobs.handlers.health_score import score_trip_health
from app.models import (
    Anomaly,
    Baseline,
    Job,
    Mode06Result,
    Trip,
    TripIndicator,
    TripStatus,
    readings,
)
from app.services.health import detect
from app.services.health.indicators import TripInput, compute
from app.services.health.score import rescore
from tests.test_models import make_user, make_vehicle

DATA = json.loads((Path(__file__).parent / "data" / "health_reproduce.json").read_text())
REPO = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)


def trip_input(t: dict) -> TripInput:
    sig = {k: (np.array(v[0]), np.array(v[1])) for k, v in t["signals"].items()}
    return TripInput(sig, displacement_l=t["displacement_l"], parked_before_s=t["parked_before_s"],
                     mode06=[tuple(r) for r in t["mode06"]])  # fmt: skip


# ---------------------------------------------------------------- reproduce the notebook


@pytest.mark.parametrize("k", range(len(DATA["trips"])))
def test_indicators_reproduce_the_notebook(k):
    t = DATA["trips"][k]
    got = compute(trip_input(t))
    assert set(got) == set(t["expected"])
    for ind, (value, n) in t["expected"].items():
        assert got[ind].value == pytest.approx(value, abs=1e-6), ind
        assert got[ind].n == n, ind


def test_the_detector_reproduces_the_notebook_s_decisions():
    s = detect.Settings(**DATA["settings"])
    raised = 0
    for x in DATA["series"]:
        steps = detect.run(x["values"], x["days"], detect.SPECS[x["indicator"]], x["prior"], s)
        assert len(steps) == len(x["expected"])
        for st, (level, z, center, source) in zip(steps, x["expected"], strict=True):
            assert st.level == level and st.source == source, (x["run"], x["indicator"])
            if z is not None:
                assert st.z == pytest.approx(z, abs=1e-9)
                assert st.center == pytest.approx(center, abs=1e-9)
        raised += any(e[0] != "normal" for e in x["expected"])
    assert raised >= 5  # the fixture really exercises raised levels, not just quiet ones


def test_the_config_matches_the_notebook_reports():
    det = REPO / "ml" / "reports" / "phase5_detection.yaml"
    ind = REPO / "ml" / "reports" / "phase5_indicators.yaml"
    if not det.exists():
        pytest.skip("ml/ not present (e.g. inside the API image)")
    step2 = yaml.safe_load(det.read_text("utf-8"))
    step1 = yaml.safe_load(ind.read_text("utf-8"))
    assert detect.SETTINGS == detect.Settings(**step2["settings"])
    assert DATA["settings"] == step2["settings"]
    for fam, inds in detect.PRIORS.items():
        for k, p in inds.items():
            assert p["median"] == step1["priors"][fam][k]["median"], (fam, k)
            assert p["within_car"] >= (step1["priors"][fam][k]["within_car"] or 0), (fam, k)


# ---------------------------------------------------------------- through the database


async def car(session, **kw):
    fields = {"displacement_l": 1.8, "cylinders": 4} | kw
    owner = await make_user(session, f"{uuid.uuid4().hex[:8]}@example.com")
    return await make_vehicle(session, owner, **fields)


async def add_trip(session, vehicle, start: datetime, minutes=30) -> Trip:
    t = Trip(vehicle_id=vehicle.id, device_boot=0, device_trip=int(start.timestamp()) % 2**31,
             status=TripStatus.complete, started_at=start,
             ended_at=start + timedelta(minutes=minutes))  # fmt: skip
    session.add(t)
    await session.flush()
    return t


async def test_a_trip_s_readings_give_the_notebook_s_indicators(session):
    fx = DATA["trips"][0]
    v = await car(session)
    prev = await add_trip(session, v, T0)
    start = prev.ended_at + timedelta(seconds=fx["parked_before_s"])
    trip = await add_trip(session, v, start)
    ids = {s.name: s.id for s in catalogue().signals}
    rows = [{"vehicle_id": v.id, "trip_id": trip.id, "ts": start + timedelta(seconds=t),
             "signal_id": ids[name], "value": val}
            for name, (ts, vals) in fx["signals"].items()
            for t, val in zip(ts, vals, strict=True)]  # fmt: skip
    await session.execute(readings.insert(), rows)
    for mid, tid, uasid, value, lo, hi in fx["mode06"]:
        session.add(Mode06Result(vehicle_id=v.id, trip_id=trip.id, ts=start, mid=mid, tid=tid,
                                 uasid=uasid, value=value, min=lo, max=hi, margin=0.0))  # fmt: skip
    await session.commit()

    await score_trip_health({"trip_id": str(trip.id)}, session)
    got = {r.indicator: r for r in (await session.scalars(
        select(TripIndicator).where(TripIndicator.trip_id == trip.id))).all()}  # fmt: skip
    assert set(got) == set(fx["expected"])
    for ind, (value, _) in fx["expected"].items():
        # readings are stored as 4-byte floats, so allow their rounding
        assert got[ind].value == pytest.approx(value, rel=1e-4, abs=1e-4), ind
    nxt = await session.scalar(select(Job.name).where(Job.dedupe_key == f"dtc.interpret:{trip.id}"))
    assert nxt == "dtc.interpret"


async def history(session, v, values: list[float], indicator="charging_v_idle"):
    trips = []
    for i, x in enumerate(values):
        t = await add_trip(session, v, T0 + timedelta(hours=12 * i))
        session.add(
            TripIndicator(trip_id=t.id, vehicle_id=v.id, indicator=indicator, value=x, n=60)
        )
        trips.append(t)
    await session.flush()
    return trips


async def test_a_failing_alternator_opens_then_clears_an_anomaly(session):
    v = await car(session)
    # Charging collapses (~30x its normal wobble), then is repaired. Clearing takes ~17 trips:
    # the EWMA must decay below Watch (~12), then 5 normal trips in a row (hysteresis).
    vals = [14.09] * 40 + [13.2] * 8 + [14.09] * 25
    trips = await history(session, v, vals)
    levels = await rescore(session, v)
    assert levels["charging_v_idle"] == "normal"  # repaired by the end
    [a] = (await session.scalars(select(Anomaly))).all()
    assert a.indicator == "charging_v_idle" and a.peak_level == "service_soon"
    assert a.opened_trip_id in {t.id for t in trips[40:43]}
    assert a.state == "cleared" and a.cleared_at is not None
    assert a.evidence["center"] == pytest.approx(14.09, abs=0.01)
    b = await session.get(Baseline, (v.id, "charging_v_idle"))
    assert b.source == "own" and b.n_values == 73 and b.level == "normal"


async def test_rescoring_is_idempotent_and_follows_late_data(session):
    v = await car(session)
    trips = await history(session, v, [14.09] * 40 + [13.2] * 8)
    await rescore(session, v)
    await rescore(session, v)
    assert await session.scalar(select(func.count()).select_from(Anomaly)) == 1
    a = (await session.scalars(select(Anomaly))).one()
    assert a.state == "service_soon" and a.cleared_at is None
    # Late data re-assembles those trips: they were fine after all.
    for t in trips[40:]:
        await session.execute(
            TripIndicator.__table__.update()
            .where(TripIndicator.trip_id == t.id)
            .values(value=14.09)
        )
    await rescore(session, v)
    assert await session.scalar(select(func.count()).select_from(Anomaly)) == 0


async def test_burn_in_uses_the_family_prior_and_an_unknown_engine_learns_first(session):
    known = await car(session)
    await history(session, known, [14.1, 14.08, 14.1])
    await rescore(session, known)
    assert (await session.get(Baseline, (known.id, "charging_v_idle"))).source == "blended"
    unknown = await car(session, displacement_l=None, cylinders=None)
    await history(session, unknown, [14.1, 14.08, 14.1])
    await rescore(session, unknown)
    assert (await session.get(Baseline, (unknown.id, "charging_v_idle"))).source == "none"


async def test_shown_but_never_alarmed_indicators_are_not_scored(session):
    v = await car(session)
    await history(session, v, [0.0] * 12 + [0.9] * 6, indicator="high_rpm_share")
    assert await rescore(session, v) == {}
    assert await session.scalar(select(func.count()).select_from(Baseline)) == 0


def test_family_bands():
    assert detect.family(4, 1.8) == "4-cyl 1.7-2.0 L"
    assert detect.family(6, 3.5) == "6-cyl 3.1-3.6 L"
    assert detect.family(None, 1.8) is None and detect.family(4, None) is None


def test_every_scored_indicator_has_a_spec():
    from app.services.health.indicators import INDICATORS

    assert set(INDICATORS) == set(detect.SPECS)


def test_a_trip_with_broken_timestamps_is_skipped_not_fatal():
    t = np.array([0.0, 1.0, 2.0, 1.8e9])  # a device clock that jumped decades mid-trip
    v = compute(TripInput({"rpm": (t, np.full(4, 750.0)), "speed": (t, np.zeros(4))}))
    assert "idle_rpm_std" not in v
