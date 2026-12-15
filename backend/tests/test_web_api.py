"""Phase 7 step 1: invite links, the fleet view, the admin overview."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.models import Alert, VehicleInvite
from tests.helpers import signup
from tests.test_devices import make_admin
from tests.test_vehicles import add_vehicle, scene  # noqa: F401 - fixture

# ---------------------------------------------------------------- invites


async def test_invite_link_lifecycle(client, scene, session):  # noqa: F811
    url = f"/vehicles/{scene.vid}/invites"
    assert (await client.post(url, json={"role": "viewer"}, headers=scene.manager.headers)
            ).status_code == 403  # fmt: skip
    assert (await client.post(url, json={"role": "owner"}, headers=scene.owner.headers)
            ).status_code == 422  # fmt: skip
    r = await client.post(url, json={"role": "manager"}, headers=scene.owner.headers)
    assert r.status_code == 201 and r.json()["path"] == f"/invite/{r.json()['token']}"
    token = r.json()["token"]
    listed = (await client.get(url, headers=scene.owner.headers)).json()
    assert [i["id"] for i in listed] == [r.json()["id"]] and listed[0]["token"] is None

    # Logged out, the link says what it's for.
    pv = (await client.get(f"/invites/{token}")).json()
    assert pv["car"] == "Toyota Corolla (2010)" and pv["role"] == "manager"
    assert pv["state"] == "valid" and pv["invited_by"] == "owner"

    newbie = await signup(client, "newbie@x.com")
    ok = await client.post(f"/invites/{token}/accept", headers=newbie.headers)
    assert ok.status_code == 200 and ok.json()["role"] == "manager"
    car = await client.get(f"/vehicles/{scene.vid}", headers=newbie.headers)
    assert car.status_code == 200 and car.json()["my_role"] == "manager"
    # Single use.
    late = await signup(client, "late@x.com")
    again = await client.post(f"/invites/{token}/accept", headers=late.headers)
    assert again.status_code == 410 and "used" in again.json()["detail"]
    assert (await client.get(f"/invites/{token}")).json()["state"] == "used"
    assert (await client.get(url, headers=scene.owner.headers)).json() == []


async def test_expired_cancelled_and_already_shared(client, scene, session):  # noqa: F811
    url = f"/vehicles/{scene.vid}/invites"
    t1 = (await client.post(url, json={"role": "viewer"}, headers=scene.owner.headers)).json()
    t2 = (await client.post(url, json={"role": "viewer"}, headers=scene.owner.headers)).json()
    t3 = (await client.post(url, json={"role": "viewer"}, headers=scene.owner.headers)).json()
    await session.execute(update(VehicleInvite).where(VehicleInvite.id == uuid.UUID(t1["id"]))
                          .values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))  # fmt: skip
    await session.commit()
    gone = await client.post(f"/invites/{t1['token']}/accept", headers=scene.stranger.headers)
    assert gone.status_code == 410 and "expired" in gone.json()["detail"]
    assert (
        await client.delete(f"{url}/{t2['id']}", headers=scene.owner.headers)
    ).status_code == 204
    gone = await client.post(f"/invites/{t2['token']}/accept", headers=scene.stranger.headers)
    assert gone.status_code == 410 and "cancelled" in gone.json()["detail"]
    dup = await client.post(f"/invites/{t3['token']}/accept", headers=scene.viewer.headers)
    assert dup.status_code == 409
    assert (await client.get("/invites/not-a-real-token")).status_code == 404
    assert (await client.post(f"/invites/{t3['token']}/accept")).status_code == 401


# ---------------------------------------------------------------- fleet


async def test_fleet_is_sorted_by_urgency(client, session):
    o = await signup(client, "fleet@x.com")
    calm = (await add_vehicle(client, o, nickname="Calm"))["id"]
    hot = (await add_vehicle(client, o, nickname="Hot"))["id"]
    soon = (await add_vehicle(client, o, nickname="Soon"))["id"]
    session.add_all([
        Alert(vehicle_id=uuid.UUID(hot), rule="critical", subject="coolant_high",
              severity="stop_safely", state="open"),
        Alert(vehicle_id=uuid.UUID(soon), rule="health_anomaly", subject="charging_v_idle",
              severity="service_soon", state="open"),
        Alert(vehicle_id=uuid.UUID(calm), rule="health_anomaly", subject="ltft_b1",
              severity="watch", state="resolved", resolved_at=datetime.now(UTC),
              resolved_by="source"),
    ])  # fmt: skip
    await session.commit()
    r = await client.get("/fleet", headers=o.headers)
    assert r.status_code == 200
    rows = r.json()
    assert [c["name"] for c in rows] == ["Hot", "Soon", "Calm"]
    assert rows[0]["worst_tier"] == "stop_safely" and rows[0]["score"] == 60
    assert rows[2]["worst_tier"] is None and rows[2]["open_alerts"] == 0
    assert rows[2]["my_role"] == "owner" and rows[2]["band"] == "Good"
    other = await signup(client, "nobody@x.com")
    assert (await client.get("/fleet", headers=other.headers)).json() == []


# ---------------------------------------------------------------- admin overview


async def test_admin_overview_is_admin_only(client, session):
    user = await signup(client, "plain@x.com")
    assert (await client.get("/admin/overview", headers=user.headers)).status_code == 404
    admin = await make_admin(client, session)
    r = await client.get("/admin/overview", headers=admin.headers)
    assert r.status_code == 200
    b = r.json()
    assert b["llm_budget_usd"] == 2.0 and b["dead_jobs"] == 0 and b["devices"] == []
