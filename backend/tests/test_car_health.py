"""Phase 5 step 5 gate: the health API, and health states in the DTC context.

- role matrix (viewer+; strangers 404; login required)
- a new car: every indicator "not enough data", overall normal
- burn-in shown as low confidence; the car's own baseline as normal
- a raised indicator shows its level, the open anomaly, and a history with per-trip z
- the DTC context gets banded states only, and its hash is stable across similar trips
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.models import DtcEvent, DtcStatus, Trip, TripIndicator, TripStatus
from app.services.dtc.build import build_context
from app.services.health.score import rescore
from tests.test_vehicles import add_vehicle, scene  # noqa: F401 - fixture

T0 = datetime.now(UTC) - timedelta(days=40)


async def seed(session, vid, values, indicator="charging_v_idle", start=T0):
    """Trips with one indicator value each, every 12 h, then a rescore."""
    from app.models import Vehicle

    v = await session.get(Vehicle, uuid.UUID(str(vid)))
    v.cylinders, v.displacement_l = 4, 1.8
    for i, x in enumerate(values):
        at = start + timedelta(hours=12 * i)
        t = Trip(vehicle_id=v.id, device_boot=0, device_trip=int(at.timestamp()) % 2**31,
                 status=TripStatus.complete, started_at=at,
                 ended_at=at + timedelta(minutes=30))  # fmt: skip
        session.add(t)
        await session.flush()
        session.add(
            TripIndicator(trip_id=t.id, vehicle_id=v.id, indicator=indicator, value=x, n=60)
        )
    await session.flush()
    await rescore(session, v)
    await session.commit()
    return v


async def health(client, sc, who="viewer"):
    r = await client.get(f"/vehicles/{sc.vid}/health", headers=getattr(sc, who).headers)
    assert r.status_code == 200, r.text
    return r.json()


def ind(body, k):
    return next(i for i in body["indicators"] if i["indicator"] == k)


# ---------------------------------------------------------------- roles


EXPECTED = {
    #           owner manager viewer stranger
    "health":   (200, 200, 200, 404),
    "history":  (200, 200, 200, 404),
}  # fmt: skip


@pytest.mark.parametrize("action", list(EXPECTED))
@pytest.mark.parametrize(
    "role_idx,role", list(enumerate(["owner", "manager", "viewer", "stranger"]))
)
async def test_health_role_matrix(client, scene, action, role_idx, role):  # noqa: F811
    path = {"health": "health", "history": "health/charging_v_idle"}[action]
    r = await client.get(f"/vehicles/{scene.vid}/{path}", headers=getattr(scene, role).headers)
    assert r.status_code == EXPECTED[action][role_idx], f"{role} {action}: {r.text}"


async def test_needs_a_login(client, scene):  # noqa: F811
    assert (await client.get(f"/vehicles/{scene.vid}/health")).status_code == 401


# ---------------------------------------------------------------- states


async def test_a_new_car_has_not_enough_data(client, scene):  # noqa: F811
    b = await health(client, scene)
    assert b["overall"] == "normal" and b["anomalies"] == [] and b["driving"] == []
    assert b["indicators"] and {i["status"] for i in b["indicators"]} == {"not_enough_data"}
    assert ind(b, "charging_v_idle")["name"] == "Charging voltage at idle"


async def test_burn_in_is_low_confidence_then_normal(client, session, scene):  # noqa: F811
    await seed(session, scene.vid, [14.09, 14.1, 14.08])
    c = ind(await health(client, scene), "charging_v_idle")
    assert c["status"] == "ok" and c["confidence"] == "low" and c["level"] == "normal"
    assert c["n_values"] == 3


async def test_a_raised_indicator_shows_level_anomaly_and_history(client, session, scene):  # noqa: F811
    await seed(session, scene.vid, [14.09] * 40 + [13.2] * 6)
    b = await health(client, scene)
    c = ind(b, "charging_v_idle")
    assert c["level"] == "service_soon" and c["confidence"] == "normal"
    assert b["overall"] == "service_soon"
    assert b["indicators"][0]["indicator"] == "charging_v_idle"  # worst first
    [a] = b["anomalies"]
    assert a["indicator"] == "charging_v_idle" and a["state"] == "service_soon"
    h = (await client.get(f"/vehicles/{scene.vid}/health/charging_v_idle",
                          headers=scene.viewer.headers)).json()  # fmt: skip
    assert len(h["points"]) == 46 and h["unit"] == "V"
    assert h["points"][0]["confidence"] == "low"  # burn-in at the start
    assert h["points"][-1]["level"] == "service_soon" and h["points"][-1]["z"] > 9
    assert h["points"][20]["level"] == "normal"


async def test_history_limit_and_unknown_indicator(client, session, scene):  # noqa: F811
    await seed(session, scene.vid, [14.09] * 30)
    h = scene.viewer.headers
    r = await client.get(f"/vehicles/{scene.vid}/health/charging_v_idle?limit=5", headers=h)
    assert len(r.json()["points"]) == 5
    assert (await client.get(f"/vehicles/{scene.vid}/health/flux", headers=h)).status_code == 404
    assert (await client.get(f"/vehicles/{scene.vid}/health/BAD!", headers=h)).status_code == 422


async def test_driving_stress_is_shown_not_scored(client, session, scene):  # noqa: F811
    await seed(session, scene.vid, [0.0, 0.02, 0.4], indicator="high_rpm_share")
    b = await health(client, scene)
    assert [d["indicator"] for d in b["driving"]] == ["high_rpm_share"]
    assert b["driving"][0]["value"] == pytest.approx(0.4)
    assert "high_rpm_share" not in {i["indicator"] for i in b["indicators"]}


# ---------------------------------------------------------------- the DTC context


async def dtc_ctx(session, v):
    from sqlalchemy import select

    e = await session.scalar(select(DtcEvent).where(DtcEvent.vehicle_id == v.id))
    if e is None:
        e = DtcEvent(vehicle_id=v.id, code="P0562", status=DtcStatus.stored, first_seen=T0,
                     last_seen=T0)  # fmt: skip
        session.add(e)
        await session.flush()
    return await build_context(session, v, e)


async def test_the_dtc_context_gets_banded_states_only(session, scene):  # noqa: F811
    v = await seed(session, scene.vid, [14.09] * 40 + [13.2] * 6)
    ctx = await dtc_ctx(session, v)
    assert ctx.indicators == (
        {"indicator": "Charging voltage at idle", "system": "charging", "state": "Service soon"},
    )
    assert "13.2" not in ctx.canonical_json()  # no values


async def test_a_healthy_car_s_context_has_no_indicators_and_a_stable_hash(session, scene):  # noqa: F811
    v = await seed(session, scene.vid, [14.09, 14.1] * 15)
    a = (await dtc_ctx(session, v)).input_hash("pv")
    await seed(
        session, scene.vid, [14.1, 14.09], start=T0 + timedelta(days=20)
    )  # more healthy trips
    ctx = await dtc_ctx(session, v)
    assert ctx.indicators == () and ctx.input_hash("pv") == a
