"""Phase 6 step 5 gate: the alerts API, the weekly report, and notification settings.

- role matrix: viewer+ reads and acknowledges; manager+ resolves; strangers 404
- alerts carry their explanation (fault codes: Phase 4's); the score and its deductions
- resolving with repair feedback: choices validated, stored, shown; closes at once; 409 twice
- the weekly report: scheduled once per Monday; complete for a quiet car and a busy one;
  emailed only to people who chose it
- /me: the VAPID key, push subscriptions (upsert, unsubscribe), preferences
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import (
    Alert,
    Anomaly,
    DtcEvent,
    DtcStatus,
    Insight,
    Job,
    Notification,
    NotificationPrefs,
    PushSubscription,
    RepairFeedback,
    Trip,
    TripStatus,
)
from app.services.alerts import lifecycle, weekly
from app.services.alerts.rules import Desired
from app.services.notify import email
from app.services.usage import LAGOS
from tests.test_vehicles import add_vehicle, scene  # noqa: F401 - fixture

NOW = datetime.now(UTC)


async def seed_alerts(session, vid):
    """A stored stop-safely code and a health anomaly, as the pipeline would leave them."""
    v_id = uuid.UUID(str(vid))
    t = Trip(vehicle_id=v_id, device_boot=0, device_trip=1, status=TripStatus.complete,
             started_at=NOW - timedelta(hours=2), ended_at=NOW - timedelta(hours=1),
             distance_km=25.0)  # fmt: skip
    session.add(t)
    await session.flush()
    e = DtcEvent(vehicle_id=v_id, code="P0217", status=DtcStatus.stored, first_seen=NOW,
                 last_seen=NOW)  # fmt: skip
    an = Anomaly(vehicle_id=v_id, indicator="charging_v_idle", kind="drift", state="watch",
                 peak_level="watch", opened_trip_id=t.id, opened_at=NOW,
                 evidence={"value": 13.6, "center": 14.09})  # fmt: skip
    session.add_all([e, an])
    await session.flush()
    await lifecycle.reconcile(session, v_id, [
        Desired("fault_code", "P0217", "stop_safely", f"dtc:{e.id}"),
        Desired("health_anomaly", "charging_v_idle", "watch", f"anomaly:{an.id}"),
    ])  # fmt: skip
    await session.commit()
    rows = (await session.scalars(select(Alert).order_by(Alert.id))).all()
    return {a.subject: a.id for a in rows}


# ---------------------------------------------------------------- roles


EXPECTED = {
    #             owner manager viewer stranger
    "list":       (200, 200, 200, 404),
    "detail":     (200, 200, 200, 404),
    "score":      (200, 200, 200, 404),
    "reports":    (200, 200, 200, 404),
    "acknowledge": (200, 200, 200, 404),
    "resolve":    (200, 200, 403, 404),
}  # fmt: skip


@pytest.mark.parametrize("action", list(EXPECTED))
@pytest.mark.parametrize(
    "role_idx,role", list(enumerate(["owner", "manager", "viewer", "stranger"]))
)
async def test_alerts_role_matrix(client, session, scene, action, role_idx, role):  # noqa: F811
    ids = await seed_alerts(session, scene.vid)
    a = ids["charging_v_idle"]
    base, h = f"/vehicles/{scene.vid}", getattr(scene, role).headers
    match action:
        case "list":
            r = await client.get(f"{base}/alerts", headers=h)
        case "detail":
            r = await client.get(f"{base}/alerts/{a}", headers=h)
        case "score":
            r = await client.get(f"{base}/score", headers=h)
        case "reports":
            r = await client.get(f"{base}/reports/weekly", headers=h)
        case "acknowledge":
            r = await client.post(f"{base}/alerts/{a}/acknowledge", headers=h)
        case "resolve":
            r = await client.post(f"{base}/alerts/{a}/resolve", headers=h,
                                  json={"repaired": True})  # fmt: skip
    assert r.status_code == EXPECTED[action][role_idx], f"{role} {action}: {r.text}"


# ---------------------------------------------------------------- reading


async def test_alerts_carry_explanations_and_the_score(client, session, scene):  # noqa: F811
    await seed_alerts(session, scene.vid)
    b = (await client.get(f"/vehicles/{scene.vid}/alerts", headers=scene.viewer.headers)).json()
    assert [a["subject"] for a in b["open"]] == ["P0217", "charging_v_idle"]  # urgent first
    p0217 = b["open"][0]
    assert p0217["severity"] == "stop_safely" and p0217["explanation"]["severity"] == "stop_safely"
    assert p0217["explanation"]["source"] in ("generic", "template")  # Phase 4's explanation
    ch = b["open"][1]
    assert ch["title"] == "Charging voltage at idle"
    assert "lower than this car's usual" in ch["explanation"]["summary"]
    assert b["score"] == {"score": 55, "band": "Needs attention", "deductions": [
        {"alert_id": p0217["id"], "points": 40, "reason": p0217["title"] + ": Stop safely"},
        {"alert_id": ch["id"], "points": 5, "reason": "Charging voltage at idle: Watch"},
    ]}  # fmt: skip
    s = (await client.get(f"/vehicles/{scene.vid}/score", headers=scene.viewer.headers)).json()
    assert s["score"] == 55


async def test_another_car_s_alert_is_404(client, session, scene):  # noqa: F811
    ids = await seed_alerts(session, scene.vid)
    other = await add_vehicle(client, scene.owner)
    r = await client.get(f"/vehicles/{other['id']}/alerts/{ids['P0217']}",
                         headers=scene.owner.headers)  # fmt: skip
    assert r.status_code == 404


# ---------------------------------------------------------------- resolving


async def test_resolve_with_repair_feedback(client, session, scene):  # noqa: F811
    ids = await seed_alerts(session, scene.vid)
    a, base = ids["charging_v_idle"], f"/vehicles/{scene.vid}/alerts"
    h = scene.manager.headers
    r = await client.post(f"{base}/{a}/resolve", headers=h,
                          json={"repaired": True, "fixed": ["flux_capacitor"]})  # fmt: skip
    assert r.status_code == 422
    r = await client.post(f"{base}/{a}/resolve", headers=h, json={
        "repaired": True, "went_to_mechanic": True, "fixed": ["alternator", "drive_belt"],
        "notes": "New alternator fitted"})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "resolved" and r.json()["resolved_by"] == "owner_repair"
    d = (await client.get(f"{base}/{a}", headers=scene.viewer.headers)).json()
    assert [e["kind"] for e in d["events"]] == ["opened", "resolved"]
    [rep] = d["repairs"]
    assert rep["fixed_labels"] == ["Alternator repaired or replaced", "Drive belt replaced"]
    assert (await client.post(f"{base}/{a}/resolve", headers=h,
                              json={"repaired": True})).status_code == 409  # fmt: skip
    assert (await client.post(f"{base}/{a}/acknowledge",
                              headers=h)).status_code == 409  # fmt: skip
    assert await session.scalar(select(func.count()).select_from(RepairFeedback)) == 1
    choices = (await client.get("/alert-repair-choices", headers=h)).json()
    assert choices["alternator"] == "Alternator repaired or replaced"


# ---------------------------------------------------------------- the weekly report


def test_next_run_is_monday_07_00_lagos():
    wed = datetime(2026, 12, 9, 12, 0, tzinfo=LAGOS)
    assert weekly.next_run(wed).astimezone(LAGOS) == datetime(2026, 12, 14, 7, 0, tzinfo=LAGOS)
    mon_early = datetime(2026, 12, 14, 6, 0, tzinfo=LAGOS)
    assert weekly.next_run(mon_early).astimezone(LAGOS).date() == date(2026, 12, 14)
    mon_late = datetime(2026, 12, 14, 7, 0, tzinfo=LAGOS)
    assert weekly.next_run(mon_late).astimezone(LAGOS).date() == date(2026, 12, 21)
    start, _, _ = weekly.week_of(datetime(2026, 12, 14, 7, 0, tzinfo=LAGOS))
    assert start == date(2026, 12, 7)  # the Monday-to-Monday just ended


async def test_the_report_is_scheduled_once(session):
    for _ in range(3):
        await weekly.ensure_scheduled(session)
    assert await session.scalar(select(func.count()).select_from(Job).where(
        Job.name == weekly.JOB)) == 1  # fmt: skip


async def test_weekly_report_for_a_quiet_car_and_a_busy_one(client, session, scene, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(get_settings(), "smtp_password", SecretStr("x"))
    monkeypatch.setattr(get_settings(), "smtp_user", "a@example.com")
    monkeypatch.setattr(get_settings(), "email_from", "a@example.com")
    monkeypatch.setattr(email, "send_raw", lambda to, s, t: sent.append((to, s, t)))
    quiet = await add_vehicle(client, scene.owner)
    await seed_alerts(session, scene.vid)
    viewer_id = (await client.get("/me", headers=scene.viewer.headers)).json()["id"]
    session.add(NotificationPrefs(user_id=uuid.UUID(viewer_id), weekly_email=True))
    await session.commit()
    run_at = weekly.next_run(NOW)  # the coming Monday covers the week this trip is in
    n = await weekly.run(session, run_at)
    await session.commit()
    assert n >= 2
    r = await client.get(f"/vehicles/{quiet['id']}/reports/weekly", headers=scene.owner.headers)
    [q] = r.json()
    assert q["report"]["score"] == 100 and q["report"]["open_alerts"] == []
    assert q["report"]["tip"] in weekly.tips() and q["report"]["tip_source"] == "template"
    r = await client.get(f"/vehicles/{scene.vid}/reports/weekly", headers=scene.viewer.headers)
    [b] = r.json()
    rep = b["report"]
    assert rep["score"] == 55 and {a["tier"] for a in rep["open_alerts"]} == {
        "Stop safely",
        "Watch",
    }
    assert rep["km"] == 25.0 and rep["trips"] == 1
    assert {a["what"] for a in rep["alerts_raised"]} >= {"Charging voltage at idle"}
    # Only the viewer chose the weekly email, and only for the car they can see.
    assert [to for to, _, _ in sent] == ["viewer@x.com"]
    assert "score 55" in sent[0][1] and "JTD" not in sent[0][2]
    assert await session.scalar(select(func.count()).select_from(Notification).where(
        Notification.insight_id.is_not(None))) == 1  # fmt: skip
    # The next week compares with this one.
    await weekly.run(session, run_at + timedelta(days=7))
    await session.commit()
    latest = (await client.get(f"/vehicles/{scene.vid}/reports/weekly",
                               headers=scene.viewer.headers)).json()[0]  # fmt: skip
    assert latest["report"]["score_change"] == 0
    assert await session.scalar(select(func.count()).select_from(Insight).where(
        Insight.kind == "weekly_report")) == 4  # fmt: skip


# ---------------------------------------------------------------- /me notification settings


async def test_vapid_key_push_subscriptions_and_prefs(client, scene):  # noqa: F811
    h = scene.owner.headers
    assert (await client.get("/me/vapid-public-key", headers=h)).json() == {
        "enabled": False,
        "public_key": None,
    }  # tests force push off
    sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "k" * 20, "auth": "a" * 10}}
    assert (await client.post("/me/push-subscriptions", json=sub, headers=h)).status_code == 201
    assert (await client.post("/me/push-subscriptions", json=sub, headers=h)).status_code == 201
    r = await client.post("/me/push-subscriptions", json=sub, headers=scene.viewer.headers)
    assert r.status_code == 201  # the same browser, now someone else's: it moves
    bad = {"endpoint": "not a url", "keys": {"p256dh": "k" * 20, "auth": "a" * 10}}
    assert (await client.post("/me/push-subscriptions", json=bad, headers=h)).status_code == 422
    r = await client.request("DELETE", "/me/push-subscriptions", json={"endpoint": sub["endpoint"]},
                             headers=scene.viewer.headers)  # fmt: skip
    assert r.status_code == 204
    p = (await client.get("/me/notification-prefs", headers=h)).json()
    assert p == {"push": True, "email": True, "min_push_severity": "service_soon",
                 "quiet_start": "22:00:00", "quiet_end": "07:00:00",
                 "weekly_email": False}  # fmt: skip
    r = await client.patch("/me/notification-prefs", headers=h,
                           json={"min_push_severity": "watch", "weekly_email": True})  # fmt: skip
    assert r.json()["min_push_severity"] == "watch" and r.json()["push"] is True
    r = await client.patch("/me/notification-prefs", headers=h,
                           json={"min_push_severity": "loud"})  # fmt: skip
    assert r.status_code == 422


async def test_push_subscription_count(client, session, scene):  # noqa: F811
    sub = {"endpoint": "https://push.example/x", "keys": {"p256dh": "k" * 20, "auth": "a" * 10}}
    await client.post("/me/push-subscriptions", json=sub, headers=scene.owner.headers)
    assert await session.scalar(select(func.count()).select_from(PushSubscription)) == 1
