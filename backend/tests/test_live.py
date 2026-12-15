"""Live status and the status tiles (Phase 7 step 1, PRD 6.6)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import insert

from app.gateway.signals import catalogue
from app.models import Alert, DtcEvent, DtcStatus, Trip, TripIndicator, TripStatus, readings
from tests.test_vehicles import scene  # noqa: F401 - fixture

NOW = datetime.now(UTC)
SIG = {s.name: s.id for s in catalogue().signals}


async def _reading(session, vid, name, value, ago_s):
    ts = datetime.now(UTC) - timedelta(seconds=ago_s)  # now, not import time: suites run long
    row = {"vehicle_id": vid, "ts": ts, "signal_id": SIG[name], "value": value}
    await session.execute(insert(readings), [row])


async def _trip(session, vid, indicators: dict[str, float]):
    t = Trip(vehicle_id=vid, device_boot=0, device_trip=1, status=TripStatus.complete,
             started_at=NOW - timedelta(hours=3), ended_at=NOW - timedelta(hours=2),
             distance_km=12.5)  # fmt: skip
    session.add(t)
    await session.flush()
    session.add_all([TripIndicator(trip_id=t.id, vehicle_id=vid, indicator=k, value=v, n=30)
                     for k, v in indicators.items()])  # fmt: skip
    return t


def _tiles(body):
    return {t["key"]: t for t in body["tiles"]}


async def test_a_new_car_has_unknown_tiles_and_no_live_data(client, scene):  # noqa: F811
    r = await client.get(f"/vehicles/{scene.vid}/live", headers=scene.viewer.headers)
    assert r.status_code == 200
    b = r.json()
    assert b["driving"] is False and b["poll_after_s"] is None and b["values"] == {}
    assert b["device"] is None and b["latest_trip"] is None
    assert {t["state"] for t in b["tiles"]} == {"unknown"}
    assert [t["key"] for t in b["tiles"]] == ["engine_temp", "battery", "charging", "fault_codes"]


async def test_driving_values_and_polling(client, scene, session):  # noqa: F811
    vid = uuid.UUID(scene.vid)
    await _reading(session, vid, "speed", 62.0, 10)
    await _reading(session, vid, "coolant", 91.0, 20)
    await _reading(session, vid, "rpm", 900.0, 600)  # outside the live window
    await session.commit()
    b = (await client.get(f"/vehicles/{vid}/live", headers=scene.owner.headers)).json()
    assert b["driving"] is True and b["poll_after_s"] == 5
    assert set(b["values"]) == {"speed", "coolant"} and b["values"]["speed"]["unit"] == "km/h"
    assert (
        _tiles(b)["engine_temp"]["state"] == "ok" and _tiles(b)["engine_temp"]["word"] == "Normal"
    )


async def test_thresholds_and_alerts_drive_the_tiles(client, scene, session):  # noqa: F811
    vid = uuid.UUID(scene.vid)
    await _reading(session, vid, "coolant", 108.0, 3600)  # old reading: not live, but latest
    t = await _trip(session, vid, {"batt_rest_v": 12.0, "charging_v_idle": 14.1})
    session.add_all([
        DtcEvent(vehicle_id=vid, code="P0420", status=DtcStatus.pending, first_seen=NOW,
                 last_seen=NOW),
        Alert(vehicle_id=vid, rule="health_anomaly", subject="charging_v_idle",
              severity="service_soon", state="open"),
    ])  # fmt: skip
    await session.commit()
    b = (await client.get(f"/vehicles/{vid}/live", headers=scene.viewer.headers)).json()
    tl = _tiles(b)
    assert b["driving"] is False and b["latest_trip"]["id"] == str(t.id)
    assert (tl["engine_temp"]["state"], tl["engine_temp"]["word"]) == ("bad", "High")
    assert (tl["battery"]["state"], tl["battery"]["word"], tl["battery"]["value"]) == (
        "bad",
        "Low",
        12.0,
    )
    # 14.1 V is fine by threshold, but the open Service-soon alert wins: never "Normal".
    assert tl["charging"]["state"] == "bad" and tl["charging"]["alert_severity"] == "service_soon"
    assert (tl["fault_codes"]["state"], tl["fault_codes"]["word"]) == ("watch", "1 pending")


async def test_no_codes_after_a_trip_says_none(client, scene, session):  # noqa: F811
    await _trip(session, uuid.UUID(scene.vid), {})
    await session.commit()
    b = (await client.get(f"/vehicles/{scene.vid}/live", headers=scene.owner.headers)).json()
    assert (_tiles(b)["fault_codes"]["state"], _tiles(b)["fault_codes"]["word"]) == ("ok", "None")


async def test_strangers_cannot_see_live_status(client, scene):  # noqa: F811
    r = await client.get(f"/vehicles/{scene.vid}/live", headers=scene.stranger.headers)
    assert r.status_code == 404
