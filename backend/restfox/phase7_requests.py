"""Phase 7 Restfox request list: what the web app needs from the API (step 1).

    uv run python restfox/phase7_requests.py export                       # Postman v2.1 file
    uv run python restfox/phase7_requests.py run http://localhost:8000    # replay + check

No admin needed. Checks the web login (refresh token in an httpOnly cookie, never in the
body), live status and the status tiles on a new car, the fleet view, Quick Health Scan
refusals without a device, an invite link end to end (made by the owner, previewed logged
out, accepted once by someone else, refused the second time), that a viewer can't start a
scan, that the admin overview is hidden, and the demo session. In Restfox, set `base` and
`run` (any new word per run). The demo answers 503 until step 5 seeds it.
"""

import json
import re
import sys
import uuid
from pathlib import Path

import httpx

PW = "restfox-pass-123"
J = "application/json"


def R(
    n,
    name,
    method,
    path,
    *,
    body=None,
    auth=None,
    expect,
    save=None,
    check=None,
    note="",
    headers=None,
    hdr=None,
):
    return dict(n=n, name=name, method=method, path=path, body=body, auth=auth, expect=expect,
                save=save or {}, check=check or {}, note=note, headers=headers or {},
                hdr=hdr or {})  # fmt: skip


def user(var):
    return {"email": f"{{{{{var}}}}}", "password": PW, "display_name": var,
            "consents": ["service_processing"]}  # fmt: skip


VEHICLE = {"make": "Toyota", "model": "Corolla", "year": 2009, "displacement_l": 1.8,
           "cylinders": 4}  # fmt: skip
V = "/vehicles/{{vid}}"
WEB = {"X-AutoCare-Client": "web"}  # the web app's marker (ADR-018)

REQUESTS = [
    R(1, "Liveness", "GET", "/health", expect=200),
    R(2, "Readiness (DB + migrations)", "GET", "/health/ready", expect=200,
      check={"checks.migrations": "head"}),
    R(3, "Register owner", "POST", "/auth/register", body=user("email_owner"), expect=201),
    R(4, "Log in owner", "POST", "/auth/login",
      body={"email": "{{email_owner}}", "password": PW}, expect=200,
      save={"token": "access_token"}),
    R(5, "Web log in: refresh token in an httpOnly cookie", "POST", "/auth/login",
      body={"email": "{{email_owner}}", "password": PW}, headers=WEB, expect=200,
      check={"refresh_token": None}, hdr={"set-cookie": "HttpOnly"}),
    R(6, "Web refresh with no cookie", "POST", "/auth/refresh", headers=WEB, expect=401),
    R(7, "Add a car", "POST", "/vehicles", auth="token", body=VEHICLE, expect=201,
      save={"vid": "id"}),
    R(8, "Live status on a new car: not driving, tiles unknown", "GET", f"{V}/live",
      auth="token", expect=200, check={"driving": False, "poll_after_s": None,
                                       "tiles.0.key": "engine_temp", "tiles.0.state": "unknown"}),
    R(9, "Fleet: the car, no alerts, score 100", "GET", "/fleet", auth="token", expect=200,
      check={"0.name": "Toyota Corolla", "0.worst_tier": None, "0.score": 100}),
    R(10, "Quick Health Scan with no device", "POST", f"{V}/health-scans", auth="token",
      expect=409),
    R(11, "Health scans: none yet", "GET", f"{V}/health-scans", auth="token", expect=200),
    R(12, "A scan that doesn't exist", "GET", f"{V}/health-scans/999999999", auth="token",
      expect=404),
    R(13, "Make an invite link (viewer)", "POST", f"{V}/invites", auth="token",
      body={"role": "viewer"}, expect=201, save={"invite": "token"}),
    R(14, "An invite can't make an owner", "POST", f"{V}/invites", auth="token",
      body={"role": "owner"}, expect=422),
    R(15, "Preview the invite, logged out", "GET", "/invites/{{invite}}", expect=200,
      check={"state": "valid", "role": "viewer", "car": "Toyota Corolla (2009)"}),
    R(16, "Register a stranger", "POST", "/auth/register", body=user("email_stranger"),
      expect=201),
    R(17, "Log in stranger", "POST", "/auth/login",
      body={"email": "{{email_stranger}}", "password": PW}, expect=200,
      save={"token_s": "access_token"}),
    R(18, "Stranger reads live status (hidden)", "GET", f"{V}/live", auth="token_s",
      expect=404),
    R(19, "Stranger accepts the invite", "POST", "/invites/{{invite}}/accept", auth="token_s",
      expect=200, check={"role": "viewer"}),
    R(20, "Now a viewer: live status", "GET", f"{V}/live", auth="token_s", expect=200),
    R(21, "A viewer can't start a scan", "POST", f"{V}/health-scans", auth="token_s",
      expect=403),
    R(22, "The same invite again", "POST", "/invites/{{invite}}/accept", auth="token_s",
      expect=410),
    R(23, "Admin overview (hidden from non-admins)", "GET", "/admin/overview", auth="token",
      expect=404),
    R(24, "Demo session, logged out (503 until step 5 seeds it)", "POST", "/demo/session",
      expect=503),
    R(25, "Delete the car", "DELETE", V, auth="token", expect=204),
    R(26, "Delete the owner account", "DELETE", "/me", auth="token", expect=204),
    R(27, "Delete the stranger account", "DELETE", "/me", auth="token_s", expect=204),
    R(28, "Consent texts before sign-up (step 2, no login)", "GET", "/consent-texts",
      expect=200, check={"purposes.0.purpose": "service_processing",
                         "purposes.0.required": True}),
]  # fmt: skip


def _get(doc, dotted: str):
    for part in dotted.split("."):
        doc = doc[int(part)] if isinstance(doc, list) else doc[part]
    return doc


def export(path: Path) -> None:
    items = []
    for r in REQUESTS:
        headers = [{"key": "Content-Type", "value": J}] if r["body"] is not None else []
        if r["auth"]:
            headers.append({"key": "Authorization", "value": f"Bearer {{{{{r['auth']}}}}}"})
        headers += [{"key": k, "value": v} for k, v in r["headers"].items()]
        desc = f"Expect HTTP {r['expect']}."
        if r["check"]:
            desc += " Check: " + ", ".join(f"{k} = {json.dumps(v)}" for k, v in r["check"].items())
            desc += "."
        if r["save"]:
            desc += " Then save: " + ", ".join(f"{v} = response.{f}" for v, f in r["save"].items())
            desc += "."
        if r["note"]:
            desc += " " + r["note"] + "."
        req = {"method": r["method"], "header": headers, "url": "{{base}}" + r["path"],
               "description": desc}  # fmt: skip
        if r["body"] is not None:
            req["body"] = {"mode": "raw", "raw": json.dumps(r["body"], indent=2),
                           "options": {"raw": {"language": "json"}}}  # fmt: skip
        items.append({"name": f"{r['n']:02d} {r['name']} -> {r['expect']}", "request": req})
    variables = {"base": "http://localhost:8000", "run": "r1",
                 "email_owner": "p7-owner-{{run}}@example.com",
                 "email_stranger": "p7-stranger-{{run}}@example.com"}  # fmt: skip
    coll = {
        "info": {
            "name": "AutoCare Phase 7 (web app API)",
            "_postman_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "autocare-p7")),
            "description": "Run in order. Change `run` before each full run.",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "item": items,
        "variable": [{"key": k, "value": v} for k, v in variables.items()],
    }
    path.write_text(json.dumps(coll, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {path} ({len(items)} requests)")


def run(base: str) -> int:
    tag = uuid.uuid4().hex[:6]
    env = {"run": tag, "email_owner": f"p7-owner-{tag}@example.com",
           "email_stranger": f"p7-stranger-{tag}@example.com"}  # fmt: skip

    def sub(x):
        if isinstance(x, str):
            return re.sub(r"\{\{(\w+)\}\}", lambda m: str(env[m.group(1)]), x)
        if isinstance(x, dict):
            return {k: sub(v) for k, v in x.items()}
        return x

    base = base.rstrip("/")
    print(f"Target: {base}\n")
    failures = skipped = 0
    with httpx.Client(base_url=base, timeout=30) as c:
        for r in REQUESTS:
            needed = set(re.findall(r"\{\{(\w+)\}\}", json.dumps([r["path"], r["body"]])))
            if r["auth"]:
                needed.add(r["auth"])
            missing = sorted(needed - env.keys())
            if missing:
                skipped += 1
                print(f"SKIP {r['n']:02d} {r['method']:6} {r['name']}: needs {missing}")
                continue
            headers = {"Authorization": f"Bearer {env[r['auth']]}"} if r["auth"] else {}
            headers |= r["headers"]
            resp = c.request(r["method"], sub(r["path"]), json=sub(r["body"]), headers=headers)
            ok = resp.status_code == r["expect"]
            bad = []
            if ok and r["check"]:
                got = resp.json()
                bad = [f"{k}={_get(got, k)!r} (want {v!r})"
                       for k, v in r["check"].items() if _get(got, k) != v]  # fmt: skip
                ok = not bad
            if ok and r["hdr"]:
                bad = [f"header {k} lacks {v!r}" for k, v in r["hdr"].items()
                       if v not in resp.headers.get(k, "")]  # fmt: skip
                ok = not bad
            failures += not ok
            print(f"{'PASS' if ok else 'FAIL'} {r['n']:02d} {r['method']:6} {r['name']}: "
                  f"{resp.status_code} (want {r['expect']})"
                  + (f"  {'; '.join(bad)}" if bad else ""))  # fmt: skip
            if not ok and not bad:
                print(f"     body: {resp.text[:200]!r}")
                if r["n"] == 1:
                    print("\n/health failed: wrong URL or the app is down. Stopping.")
                    return 1
            if resp.status_code == r["expect"]:
                for var, field in r["save"].items():
                    env[var] = str(resp.json()[field])
    passed = len(REQUESTS) - failures - skipped
    print(f"\n{passed}/{len(REQUESTS)} passed, {failures} failed, {skipped} skipped")
    return 1 if failures or skipped else 0


if __name__ == "__main__":
    here = Path(__file__).parent
    if sys.argv[1:2] == ["export"]:
        export(here / "autocare_phase7.postman_collection.json")
    elif sys.argv[1:2] == ["run"]:
        sys.exit(run(sys.argv[2] if len(sys.argv) > 2 else "http://localhost:8000"))
    else:
        print(__doc__)
