"""Phase 6 Restfox request list: alerts, the score, weekly reports, notification settings.

    uv run python restfox/phase6_requests.py export                       # Postman v2.1 file
    uv run python restfox/phase6_requests.py run http://localhost:8000    # replay + check

No admin needed. Alerts come from a driving car, so this list checks the contract on a car
without a device: no alerts, a score of 100, no reports yet, 404 for an alert that doesn't
exist, strangers hidden, and your own notification settings (a push subscription and your
preferences). Alerts and pushes from real faults are checked end to end by the Phase 6 gate
(step 6). In Restfox, set `base` and `run` (any new word per run).
"""

import json
import re
import sys
import uuid
from pathlib import Path

import httpx

PW = "restfox-pass-123"
J = "application/json"


def R(n, name, method, path, *, body=None, auth=None, expect, save=None, check=None, note=""):
    return dict(n=n, name=name, method=method, path=path, body=body, auth=auth, expect=expect,
                save=save or {}, check=check or {}, note=note)  # fmt: skip


def user(var):
    return {"email": f"{{{{{var}}}}}", "password": PW, "display_name": var,
            "consents": ["service_processing"]}  # fmt: skip


VEHICLE = {"make": "Toyota", "model": "Corolla", "year": 2009, "displacement_l": 1.8,
           "cylinders": 4}  # fmt: skip
V = "/vehicles/{{vid}}"
SUB = {"endpoint": "https://push.example/{{run}}",
       "keys": {"p256dh": "BOr-test-p256dh-key-0123456789", "auth": "test-auth-123"}}  # fmt: skip

REQUESTS = [
    R(1, "Liveness", "GET", "/health", expect=200),
    R(2, "Readiness (DB + migrations)", "GET", "/health/ready", expect=200,
      check={"checks.migrations": "head"}),
    R(3, "Register owner", "POST", "/auth/register", body=user("email_owner"), expect=201),
    R(4, "Log in owner", "POST", "/auth/login",
      body={"email": "{{email_owner}}", "password": PW}, expect=200,
      save={"token": "access_token"}),
    R(5, "Add a car", "POST", "/vehicles", auth="token", body=VEHICLE, expect=201,
      save={"vid": "id"}),
    R(6, "Alerts on a new car: none, score 100", "GET", f"{V}/alerts", auth="token",
      expect=200, check={"open": [], "recently_resolved": [], "score.score": 100,
                         "score.band": "Good"}),
    R(7, "The score alone", "GET", f"{V}/score", auth="token", expect=200,
      check={"score": 100, "deductions": []}),
    R(8, "Weekly reports: none yet", "GET", f"{V}/reports/weekly", auth="token", expect=200),
    R(9, "An alert that doesn't exist", "GET", f"{V}/alerts/999999999", auth="token",
      expect=404),
    R(10, "Resolve an alert that doesn't exist", "POST", f"{V}/alerts/999999999/resolve",
      auth="token", body={"repaired": True}, expect=404),
    R(11, "Repair choices", "GET", "/alert-repair-choices", auth="token", expect=200,
      check={"alternator": "Alternator repaired or replaced"}),
    R(12, "The push key (enabled once VAPID is set)", "GET", "/me/vapid-public-key",
      auth="token", expect=200),
    R(13, "Save a browser's push subscription", "POST", "/me/push-subscriptions",
      auth="token", body=SUB, expect=201),
    R(14, "A subscription with a bad endpoint", "POST", "/me/push-subscriptions",
      auth="token", body={"endpoint": "not a url", "keys": SUB["keys"]}, expect=422),
    R(15, "Notification preferences: the defaults", "GET", "/me/notification-prefs",
      auth="token", expect=200, check={"push": True, "min_push_severity": "service_soon",
                                       "weekly_email": False}),
    R(16, "Turn on the weekly email; push from Watch up", "PATCH", "/me/notification-prefs",
      auth="token", body={"weekly_email": True, "min_push_severity": "watch"}, expect=200,
      check={"weekly_email": True, "min_push_severity": "watch"}),
    R(17, "An unknown tier", "PATCH", "/me/notification-prefs", auth="token",
      body={"min_push_severity": "loud"}, expect=422),
    R(18, "Forget the push subscription", "DELETE", "/me/push-subscriptions", auth="token",
      body={"endpoint": "https://push.example/{{run}}"}, expect=204),
    R(19, "Alerts without logging in", "GET", f"{V}/alerts", expect=401),
    R(20, "Register a stranger", "POST", "/auth/register", body=user("email_stranger"),
      expect=201),
    R(21, "Log in stranger", "POST", "/auth/login",
      body={"email": "{{email_stranger}}", "password": PW}, expect=200,
      save={"token_s": "access_token"}),
    R(22, "Stranger reads the alerts (hidden)", "GET", f"{V}/alerts", auth="token_s",
      expect=404),
    R(23, "Stranger reads the score (hidden)", "GET", f"{V}/score", auth="token_s",
      expect=404),
    R(24, "Delete the car", "DELETE", V, auth="token", expect=204),
    R(25, "Alerts of a deleted car", "GET", f"{V}/alerts", auth="token", expect=404),
    R(26, "Delete the owner account", "DELETE", "/me", auth="token", expect=204),
    R(27, "Delete the stranger account", "DELETE", "/me", auth="token_s", expect=204),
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
                 "email_owner": "p6-owner-{{run}}@example.com",
                 "email_stranger": "p6-stranger-{{run}}@example.com"}  # fmt: skip
    coll = {
        "info": {
            "name": "AutoCare Phase 6 (alerts)",
            "_postman_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "autocare-p6")),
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
    env = {"run": tag, "email_owner": f"p6-owner-{tag}@example.com",
           "email_stranger": f"p6-stranger-{tag}@example.com"}  # fmt: skip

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
            resp = c.request(r["method"], sub(r["path"]), json=sub(r["body"]), headers=headers)
            ok = resp.status_code == r["expect"]
            bad = []
            if ok and r["check"]:
                got = resp.json()
                bad = [f"{k}={_get(got, k)!r} (want {v!r})"
                       for k, v in r["check"].items() if _get(got, k) != v]  # fmt: skip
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
        export(here / "autocare_phase6.postman_collection.json")
    elif sys.argv[1:2] == ["run"]:
        sys.exit(run(sys.argv[2] if len(sys.argv) > 2 else "http://localhost:8000"))
    else:
        print(__doc__)
