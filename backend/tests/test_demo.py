"""The public demo (ADR-019): a logged-out session into a read-only account."""

import re
import uuid

from app.api import demo as demo_api
from app.core.config import get_settings
from app.models import User

FILL = {"vehicle_id": str(uuid.uuid4()), "user_id": str(uuid.uuid4()), "purpose":
        "service_processing", "code": "P0300", "indicator": "x", "device_type":
        "freematics_one_plus"}  # fmt: skip
OPEN = ("/auth/", "/demo/", "/ingest/", "/health")  # no user token involved


async def _demo_user(session) -> User:
    u = User(email=get_settings().demo_email, password_hash="!", display_name="Demo",
             is_demo=True)  # fmt: skip
    session.add(u)
    await session.commit()
    return u


async def test_demo_session_without_login(client, session):
    demo_api._recent.clear()
    assert (await client.post("/demo/session")).status_code == 503  # not seeded yet
    await _demo_user(session)
    r = await client.post("/demo/session")
    assert r.status_code == 200 and r.json()["refresh_token"] is None
    me = await client.get("/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == get_settings().demo_email


async def test_demo_sessions_are_rate_limited(client, session, monkeypatch):
    demo_api._recent.clear()
    await _demo_user(session)
    monkeypatch.setattr(get_settings(), "demo_sessions_per_minute", 2)
    codes = [(await client.post("/demo/session")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


async def test_every_write_route_refuses_the_demo_account(client, session):
    demo_api._recent.clear()
    await _demo_user(session)
    tok = (await client.post("/demo/session")).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    checked = []
    for route_path, ops in client.app.openapi()["paths"].items():
        if route_path.startswith(OPEN):
            continue
        for method in {m.upper() for m in ops} - {"GET", "HEAD", "OPTIONS"}:
            path = re.sub(r"{(\w+)}", lambda m: FILL.get(m[1], "1"), route_path)
            r = await client.request(method, path, headers=h, json={})
            assert r.status_code == 403, (method, route_path, r.status_code, r.text[:120])
            checked.append((method, route_path))
    assert len(checked) > 20  # the walk really covered the API
    # Reading still works.
    assert (await client.get("/vehicles", headers=h)).status_code == 200
