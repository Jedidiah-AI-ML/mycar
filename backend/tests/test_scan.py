"""Quick Health Scan (PRD 6.5, Phase 7 step 1).

The device side (commands handed out in the upload ack, `cmd_result` events) is tested in
Phase 2; here the device's answer is written directly, as the gateway would leave it.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.models import (
    Device,
    DeviceAssignment,
    DeviceCommand,
    DeviceCommandStatus,
    DtcEvent,
    DtcStatus,
    Mode06Result,
    Trip,
    TripIndicator,
    TripStatus,
)
from tests.test_vehicles import scene  # noqa: F401 - fixture

NOW = datetime.now(UTC)


async def _device(session, vid, caps=None) -> Device:
    dev_id = f"FM1-{uuid.uuid4().hex[:4].upper()}"
    d = Device(id=dev_id, type="freematics_one_plus", token_hash="a" * 64, capabilities=caps or {})
    session.add(d)
    await session.flush()
    session.add(DeviceAssignment(device_id=d.id, vehicle_id=vid))
    await session.commit()
    return d


async def _device_answers(session, vid, scan_id, status="done"):
    """What the gateway stores when the device runs the scan and replies."""
    t = Trip(vehicle_id=vid, device_boot=0, device_trip=7, status=TripStatus.complete,
             started_at=NOW - timedelta(minutes=10), ended_at=NOW,
             events=[{"type": "readiness", "mil": True, "dtc_count": 1,
                      "ts": int(NOW.timestamp() * 1000),
                      "monitors": {"catalyst": "incomplete", "misfire": "complete",
                                   "egr": "na"}}])  # fmt: skip
    session.add(t)
    await session.flush()
    session.add_all([
        DtcEvent(vehicle_id=vid, code="P0420", status=DtcStatus.stored, first_seen=NOW,
                 last_seen=NOW),
        DtcEvent(vehicle_id=vid, code="P0171", status=DtcStatus.pending, first_seen=NOW,
                 last_seen=NOW),
        TripIndicator(trip_id=t.id, vehicle_id=vid, indicator="km_since_clear", value=12, n=1),
        TripIndicator(trip_id=t.id, vehicle_id=vid, indicator="batt_rest_v", value=12.45, n=1),
        Mode06Result(vehicle_id=vid, ts=NOW, mid=0x21, tid=0x80, uasid=0x01, value=10, min=0,
                     max=100, margin=0.4),
        Mode06Result(vehicle_id=vid, ts=NOW, mid=0x01, tid=0x81, uasid=0x01, value=99, min=0,
                     max=90, margin=-0.1),
    ])  # fmt: skip
    st = DeviceCommandStatus.done if status == "done" else DeviceCommandStatus.failed
    await session.execute(update(DeviceCommand).where(DeviceCommand.id == scan_id).values(
        status=st, done_at=NOW, result={"status": status, "detail": None}))  # fmt: skip
    await session.commit()


async def test_scan_roles_and_one_at_a_time(client, scene, session):  # noqa: F811
    vid = uuid.UUID(scene.vid)
    url = f"/vehicles/{vid}/health-scans"
    assert (await client.post(url, headers=scene.owner.headers)).status_code == 409  # no device
    await _device(session, vid)
    assert (await client.post(url, headers=scene.viewer.headers)).status_code == 403
    assert (await client.post(url, headers=scene.stranger.headers)).status_code == 404
    r = await client.post(url, headers=scene.manager.headers)
    assert r.status_code == 202 and r.json()["status"] == "queued" and r.json()["report"] is None
    again = await client.post(url, headers=scene.owner.headers)
    assert again.status_code == 409 and str(r.json()["id"]) in again.json()["detail"]
    listed = (await client.get(url, headers=scene.viewer.headers)).json()
    assert [s["id"] for s in listed] == [r.json()["id"]]


async def test_a_finished_scan_carries_the_report(client, scene, session):  # noqa: F811
    vid = uuid.UUID(scene.vid)
    await _device(session, vid)
    scan_id = (await client.post(f"/vehicles/{vid}/health-scans",
                                 headers=scene.owner.headers)).json()["id"]  # fmt: skip
    await _device_answers(session, vid, scan_id)
    r = await client.get(f"/vehicles/{vid}/health-scans/{scan_id}", headers=scene.viewer.headers)
    assert r.status_code == 200 and r.json()["status"] == "done"
    rep = r.json()["report"]
    assert [c["code"] for c in rep["codes"]["stored"]] == ["P0420"]
    assert [c["code"] for c in rep["codes"]["pending"]] == ["P0171"]
    assert rep["codes"]["stored"][0]["meaning"]  # explained from dtc_definitions
    assert rep["readiness"]["mil"] is True and rep["readiness"]["incomplete"] == ["catalyst"]
    assert rep["codes_cleared"] == {"km_since_clear": 12.0, "recently": True,
                                    "as_of": rep["codes_cleared"]["as_of"]}  # fmt: skip
    assert rep["battery"]["resting_v"] == 12.45
    assert (rep["mode06"]["tests"], rep["mode06"]["failing"]) == (2, 1)
    assert rep["mode06"]["closest_margin"] == -0.1


async def test_unsupported_and_incapable_devices(client, scene, session):  # noqa: F811
    vid = uuid.UUID(scene.vid)
    d = await _device(session, vid)
    scan_id = (await client.post(f"/vehicles/{vid}/health-scans",
                                 headers=scene.owner.headers)).json()["id"]  # fmt: skip
    await _device_answers(session, vid, scan_id, status="unsupported")
    r = await client.get(f"/vehicles/{vid}/health-scans/{scan_id}", headers=scene.owner.headers)
    assert r.json()["status"] == "unsupported" and r.json()["report"] is None
    # A device that reported it can't take remote commands is refused up front.
    await session.execute(update(Device).where(Device.id == d.id).values(
        capabilities={"remote_commands": False}))  # fmt: skip
    await session.commit()
    r = await client.post(f"/vehicles/{vid}/health-scans", headers=scene.owner.headers)
    assert r.status_code == 409 and "remote commands" in r.json()["detail"]
    other = await client.get(f"/vehicles/{vid}/health-scans/999999", headers=scene.owner.headers)
    assert other.status_code == 404
