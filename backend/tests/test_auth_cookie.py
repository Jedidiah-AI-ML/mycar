"""Web-app login (ADR-018): the refresh token rides in an httpOnly cookie, never the body."""

from http.cookies import SimpleCookie

WEB = {"X-AutoCare-Client": "web"}
REG = {"email": "web@example.com", "password": "web-pass-1234", "display_name": "w",
       "consents": ["service_processing"]}  # fmt: skip


def _cookie(r) -> tuple[str, dict]:
    raw = r.headers.get("set-cookie")
    assert raw, "no cookie set"
    c = SimpleCookie()
    c.load(raw)
    m = c["ac_refresh"]
    return m.value, {k: m[k] for k in ("path", "httponly", "secure", "samesite", "max-age")}


async def _login(client):
    assert (await client.post("/auth/register", json=REG)).status_code == 201
    r = await client.post("/auth/login", json=REG, headers=WEB)
    assert r.status_code == 200
    return r


async def test_web_login_sets_an_httponly_cookie_and_hides_the_token(client):
    r = await _login(client)
    assert r.json()["refresh_token"] is None and r.json()["access_token"]
    value, attrs = _cookie(r)
    assert value and attrs["path"] == "/api/auth" and attrs["httponly"] and attrs["secure"]
    assert attrs["samesite"].lower() == "lax" and int(attrs["max-age"]) == 30 * 86400


async def test_web_refresh_rotates_the_cookie_and_reuse_ends_every_session(client):
    old, _ = _cookie(await _login(client))
    r = await client.post("/auth/refresh", headers={**WEB, "Cookie": f"ac_refresh={old}"})
    assert r.status_code == 200 and r.json()["refresh_token"] is None
    new, _ = _cookie(r)
    assert new != old
    # The old cookie again: theft detected, every session ends (same rule as JSON mode).
    reuse = await client.post("/auth/refresh", headers={**WEB, "Cookie": f"ac_refresh={old}"})
    assert reuse.status_code == 401
    after = await client.post("/auth/refresh", headers={**WEB, "Cookie": f"ac_refresh={new}"})
    assert after.status_code == 401


async def test_the_cookie_is_ignored_without_the_web_header(client):
    old, _ = _cookie(await _login(client))
    r = await client.post("/auth/refresh", headers={"Cookie": f"ac_refresh={old}"})
    assert r.status_code == 401  # a cross-site form post can't add the header


async def test_web_logout_revokes_and_clears_the_cookie(client):
    old, _ = _cookie(await _login(client))
    out = await client.post("/auth/logout", headers={**WEB, "Cookie": f"ac_refresh={old}"})
    assert out.status_code == 204
    value, attrs = _cookie(out)
    assert value == "" and int(attrs["max-age"]) == 0
    r = await client.post("/auth/refresh", headers={**WEB, "Cookie": f"ac_refresh={old}"})
    assert r.status_code == 401


async def test_json_mode_is_unchanged(client):
    assert (await client.post("/auth/register", json=REG)).status_code == 201
    r = await client.post("/auth/login", json=REG)
    assert r.json()["refresh_token"] and "set-cookie" not in r.headers
    r2 = await client.post("/auth/refresh", json={"refresh_token": r.json()["refresh_token"]})
    assert r2.status_code == 200 and r2.json()["refresh_token"]
    assert (await client.post("/auth/refresh", json={})).status_code == 401
    assert (await client.post("/auth/logout", json={})).status_code == 204
