"""Phase 6 step 4 gate: notifications, against a fake push service and a fake mailbox.

- Stop safely pushes and emails everyone with access, even in quiet hours or past the cap
- Service soon: no push in quiet hours, but the email goes; Watch: no push, no email
- the daily push cap holds; preferences are respected; revoked access gets nothing
- a 404/410 removes the subscription; an unconfigured channel is skipped, not an error
- push payloads carry no personal data; emails no VIN; every attempt is logged
"""

import json
import uuid
from datetime import UTC, datetime, time

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import get_settings
from app.models import (
    Alert,
    Notification,
    NotificationPrefs,
    PushSubscription,
    VehicleAccess,
    VehicleRole,
)
from app.services import notify
from app.services.notify import email, push
from tests.test_models import make_user, make_vehicle

VIN = "JTDBR32E720123456"
NOON = datetime(2026, 12, 7, 11, 0, tzinfo=UTC)  # 12:00 in Lagos
NIGHT = datetime(2026, 12, 7, 22, 30, tzinfo=UTC)  # 23:30 in Lagos: quiet hours


class Fakes:
    def __init__(self):
        self.pushes: list[tuple[str, dict]] = []
        self.emails: list[tuple[str, str, str]] = []
        self.status: dict[str, int] = {}  # endpoint -> HTTP status (default 201)


@pytest.fixture
def fakes(monkeypatch):
    f = Fakes()
    s = get_settings()
    monkeypatch.setattr(s, "vapid_private_key", SecretStr("test-private"))
    monkeypatch.setattr(s, "vapid_public_key", "test-public")
    monkeypatch.setattr(s, "vapid_subject", "mailto:test@example.com")
    monkeypatch.setattr(s, "smtp_password", SecretStr("test-app-password"))
    monkeypatch.setattr(s, "smtp_user", "autocare@example.com")
    monkeypatch.setattr(s, "email_from", "autocare@example.com")

    def fake_push(sub, data):
        f.pushes.append((sub["endpoint"], json.loads(data)))
        return f.status.get(sub["endpoint"], 201)

    monkeypatch.setattr(push, "send_raw", fake_push)
    monkeypatch.setattr(email, "send_raw", lambda to, subj, text: f.emails.append((to, subj, text)))
    return f


async def scene(session, *, viewer_access=True):
    owner = await make_user(session, f"owner-{uuid.uuid4().hex[:6]}@example.com")
    viewer = await make_user(session, f"driver-{uuid.uuid4().hex[:6]}@example.com")
    v = await make_vehicle(session, owner, vin=VIN, nickname="Mama's Corolla")
    session.add(VehicleAccess(vehicle_id=v.id, user_id=owner.id, role=VehicleRole.owner))
    acc = VehicleAccess(vehicle_id=v.id, user_id=viewer.id, role=VehicleRole.viewer)
    if not viewer_access:
        acc.revoked_at = NOON
    session.add(acc)
    for u in (owner, viewer):
        session.add(PushSubscription(user_id=u.id, endpoint=f"https://push.test/{u.id}",
                                     p256dh="k", auth="a"))  # fmt: skip
    await session.flush()
    return owner, viewer, v


async def alert(session, v, severity, subject="charging_v_idle", rule="health_anomaly"):
    a = Alert(vehicle_id=v.id, rule=rule, subject=subject, severity=severity)
    session.add(a)
    await session.flush()
    return a


async def logged(session):
    rows = (await session.scalars(select(Notification).order_by(Notification.id))).all()
    return [(r.channel, r.status, r.reason) for r in rows]


# ---------------------------------------------------------------- tiers and timing


async def test_stop_safely_reaches_everyone_even_in_quiet_hours(session, fakes):
    owner, viewer, v = await scene(session)
    a = await alert(session, v, "stop_safely", "coolant_high", "critical")
    sent = await notify.dispatch(session, a, "opened", now=NIGHT)
    assert sent == 4  # push + email for the owner and the driver
    assert {e for e, _ in fakes.pushes} == {f"https://push.test/{owner.id}",
                                             f"https://push.test/{viewer.id}"}  # fmt: skip
    assert {to for to, _, _ in fakes.emails} == {owner.email, viewer.email}
    assert a.last_notified_at == NIGHT and a.last_notified_severity == "stop_safely"


async def test_service_soon_waits_out_quiet_hours_for_push_but_emails(session, fakes):
    _, _, v = await scene(session)
    a = await alert(session, v, "service_soon")
    await notify.dispatch(session, a, "opened", now=NIGHT)
    assert fakes.pushes == [] and len(fakes.emails) == 2
    assert ("push", "skipped", "quiet hours") in await logged(session)


async def test_watch_is_in_app_only(session, fakes):
    _, _, v = await scene(session)
    a = await alert(session, v, "watch")
    assert await notify.dispatch(session, a, "opened", now=NOON) == 0
    assert fakes.pushes == [] and fakes.emails == []
    assert {r[2] for r in await logged(session)} == {"below this person's push level"}


async def test_the_daily_push_cap_holds_but_never_for_stop_safely(session, fakes):
    owner, _, v = await scene(session)
    for i in range(4):
        a = await alert(session, v, "service_soon", subject=f"item_{i}", rule="maintenance")
        await notify.dispatch(session, a, "opened", now=NOON)
    owner_pushes = [e for e, _ in fakes.pushes if e.endswith(str(owner.id))]
    assert len(owner_pushes) == 3  # the cap
    assert ("push", "skipped", "daily push cap reached") in await logged(session)
    crit = await alert(session, v, "stop_safely", "coolant_high", "critical")
    await notify.dispatch(session, crit, "opened", now=NOON)
    assert len([e for e, _ in fakes.pushes if e.endswith(str(owner.id))]) == 4


# ---------------------------------------------------------------- people and preferences


async def test_preferences_are_respected(session, fakes):
    owner, viewer, v = await scene(session)
    session.add_all([
        NotificationPrefs(user_id=owner.id, push=False, email=False),
        NotificationPrefs(user_id=viewer.id, min_push_severity="watch",
                          quiet_start=time(0, 0), quiet_end=time(0, 0)),
    ])  # fmt: skip
    await session.flush()
    a = await alert(session, v, "watch")
    await notify.dispatch(session, a, "opened", now=NIGHT)
    assert [e for e, _ in fakes.pushes] == [f"https://push.test/{viewer.id}"]  # chose Watch
    assert ("push", "skipped", "push turned off") in await logged(session)


async def test_revoked_access_gets_nothing(session, fakes):
    owner, _, v = await scene(session, viewer_access=False)
    a = await alert(session, v, "stop_safely", "coolant_high", "critical")
    await notify.dispatch(session, a, "opened", now=NOON)
    assert [to for to, _, _ in fakes.emails] == [owner.email]


# ---------------------------------------------------------------- channel failures


async def test_a_gone_subscription_is_removed(session, fakes):
    owner, viewer, v = await scene(session)
    fakes.status[f"https://push.test/{owner.id}"] = 410
    a = await alert(session, v, "stop_safely", "coolant_high", "critical")
    await notify.dispatch(session, a, "opened", now=NOON)
    left = (await session.scalars(select(PushSubscription.user_id))).all()
    assert left == [viewer.id]
    assert ("push", "failed", "410 (subscription removed)") in await logged(session)


async def test_unconfigured_channels_are_skipped_not_errors(session, fakes, monkeypatch):
    monkeypatch.setattr(get_settings(), "vapid_private_key", SecretStr(""))
    monkeypatch.setattr(get_settings(), "smtp_password", SecretStr(""))
    _, _, v = await scene(session)
    a = await alert(session, v, "stop_safely", "coolant_high", "critical")
    assert await notify.dispatch(session, a, "opened", now=NOON) == 0
    reasons = {r[2] for r in await logged(session)}
    assert reasons == {"web push not configured", "email not configured"}


async def test_a_user_with_no_subscription_is_skipped(session, fakes):
    owner, viewer, v = await scene(session)
    for s in (await session.scalars(select(PushSubscription))).all():
        await session.delete(s)
    await session.flush()
    a = await alert(session, v, "service_soon")
    await notify.dispatch(session, a, "opened", now=NOON)
    assert ("push", "skipped", "no push subscription") in await logged(session)


# ---------------------------------------------------------------- content


async def test_push_has_no_personal_data_and_email_no_vin(session, fakes):
    _, _, v = await scene(session)
    a = await alert(session, v, "stop_safely", "coolant_high", "critical")
    await notify.dispatch(session, a, "opened", now=NOON)
    _, payload = fakes.pushes[0]
    text = json.dumps(payload)
    assert "Mama" not in text and VIN not in text and str(v.id) not in text
    assert payload["title"] == "Stop safely: Stop-safely warning: coolant high"
    _, subject, body = fakes.emails[0]
    assert "Mama's Corolla" in subject and VIN not in subject + body
    assert "Stop the car as soon as it is safe" in body  # the fixed Stop-safely wording
    assert payload["url"] == f"/alerts/{a.id}"  # the web app finds the car after login
    assert f"/cars/{v.id}/alerts/{a.id}" in body  # the web app's alert page


def test_quiet_hours_across_midnight():
    q = (time(22, 0), time(7, 0))
    assert notify.in_quiet_hours(time(23, 30), *q) and notify.in_quiet_hours(time(6, 59), *q)
    assert not notify.in_quiet_hours(time(7, 0), *q) and not notify.in_quiet_hours(time(12), *q)
    assert not notify.in_quiet_hours(time(3), time(0), time(0))  # start == end: none


@pytest.mark.parametrize(("port", "implicit_tls"), [(465, True), (587, False)])
def test_smtp_port_picks_tls_mode_and_strips_app_password_spaces(monkeypatch, port, implicit_tls):
    calls = []

    class FakeSMTP:
        def __init__(self, host, p, timeout=None, context=None):
            calls.append(("ssl" if context is not None else "plain", p))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            calls.append("starttls")

        def login(self, user, password):
            calls.append(("login", password))

        def send_message(self, msg):
            calls.append("sent")

    s = get_settings()
    monkeypatch.setattr(s, "smtp_port", port)
    monkeypatch.setattr(s, "smtp_starttls", True)
    monkeypatch.setattr(s, "smtp_password", SecretStr("abcd efgh ijkl mnop"))
    monkeypatch.setattr(email.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(email.smtplib, "SMTP", FakeSMTP)
    email.send_raw("owner@example.com", "subject", "body")
    assert calls[0] == ("ssl" if implicit_tls else "plain", port)
    assert ("starttls" in calls) is not implicit_tls
    assert ("login", "abcdefghijklmnop") in calls and calls[-1] == "sent"


async def test_test_notification_reaches_only_the_caller_once_a_minute(client, fakes):
    from app.api import notify as notify_api

    notify_api._last_test.clear()
    reg = {"email": "tester@example.com", "password": "pass-1234-abcd", "display_name": "t",
           "consents": ["service_processing"]}  # fmt: skip
    assert (await client.post("/auth/register", json=reg)).status_code == 201
    tok = (await client.post("/auth/login", json=reg)).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    sub = {"endpoint": "https://push.example/tester", "keys": {"p256dh": "k" * 20, "auth": "a" * 8}}
    assert (await client.post("/me/push-subscriptions", json=sub, headers=h)).status_code == 201
    r = await client.post("/me/test-notification", headers=h)
    assert r.status_code == 200 and r.json() == {"push": "sent", "email": "sent"}
    assert [p[0] for p in fakes.pushes] == ["https://push.example/tester"]
    assert [m[0] for m in fakes.emails] == ["tester@example.com"]
    assert fakes.pushes[0][1]["title"] == "AutoCare test"
    assert (await client.post("/me/test-notification", headers=h)).status_code == 429
    assert (await client.post("/me/test-notification")).status_code == 401


def test_resend_is_used_when_its_key_is_set(monkeypatch):
    sent = []

    class R:
        status_code = 200
        text = '{"id":"x"}'

    def fake_post(url, *, timeout, headers, json):
        sent.append((url, headers["Authorization"], json))
        return R()

    s = get_settings()
    monkeypatch.setattr(s, "email_provider", "auto")
    monkeypatch.setattr(s, "resend_api_key", SecretStr("re_test"))
    monkeypatch.setattr(s, "email_from", "AutoCare <onboarding@resend.dev>")
    monkeypatch.setattr(email.httpx, "post", fake_post)
    monkeypatch.setattr(email.smtplib, "SMTP", lambda *a, **k: pytest.fail("SMTP used"))
    assert email.provider() == "resend" and email.configured()
    email.send_raw("owner@example.com", "subject", "body")
    url, auth, body = sent[0]
    assert url == email.RESEND_URL and auth == "Bearer re_test"
    assert body == {"from": "AutoCare <onboarding@resend.dev>", "to": ["owner@example.com"],
                    "subject": "subject", "text": "body"}  # fmt: skip

    R.status_code, R.text = 403, '{"message":"verify a domain"}'
    with pytest.raises(RuntimeError, match="Resend 403"):
        email.send_raw("someone@else.com", "s", "b")
    monkeypatch.setattr(s, "resend_api_key", SecretStr(""))
    assert email.provider() == "smtp"
