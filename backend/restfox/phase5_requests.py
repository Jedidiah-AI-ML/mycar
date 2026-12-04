"""Phase 5 Restfox request list: the health API's contract.

    uv run python restfox/phase5_requests.py export                       # Postman v2.1 file
    uv run python restfox/phase5_requests.py run http://localhost:8000    # replay + check

No admin needed. Health comes from a device's trips, so this list checks the contract on a
car without one: every indicator "not enough data", an empty history, 404 for an unknown
indicator, 422 for a bad name, strangers hidden. Scored health on a driving car is checked
end to end by the Phase 5 gate (step 6). In Restfox, set `base` and `run` (any new word).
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


VEHICLE = {"make": "Toyota", "model": "Corolla", "year": 2009, "engine": "1ZZ-FE 1.8L I4",
           "displacement_l": 1.8, "cylinders": 4}  # fmt: skip
V = "/vehicles/{{vid}}"

REQUESTS = [
    R(1, "Liveness", "GET", "/health", expect=200),
    R(2, "Readiness (DB + migrations)", "GET", "/health/ready", expect=200,
      check={"checks.migrations": "head"}),
    R(3, "Register owner", "POST", "/auth/register", body=user("email_owner"), expect=201),
    R(4, "Log in owner", "POST", "/auth/login",
      body={"email": "{{email_owner}}", "password": PW}, expect=200,
      save={"token": "access_token"}),
    R(5, "Add a car (1.8 L, 4 cylinders: its engine family's priors apply)", "POST",
      "/vehicles", auth="token", body=VEHICLE, expect=201, save={"vid": "id"}),
    R(6, "Health of a new car: not enough data yet", "GET", f"{V}/health", auth="token",
      expect=200, check={"overall": "normal", "anomalies": [], "driving": [],
                         "indicators.0.status": "not_enough_data"},
      note="Every indicator is listed, each with its plain-English name"),
    R(7, "One indicator's history: empty", "GET", f"{V}/health/charging_v_idle",
      auth="token", expect=200, check={"points": [], "unit": "V"}),
    R(8, "History with a page size", "GET", f"{V}/health/trim_idle_b1?limit=10",
      auth="token", expect=200, check={"name": "Fuel trim at idle (bank 1)"}),
    R(9, "Page size too big", "GET", f"{V}/health/trim_idle_b1?limit=501", auth="token",
      expect=422),
    R(10, "An indicator that doesn't exist", "GET", f"{V}/health/flux_capacitor",
      auth="token", expect=404),
    R(11, "A badly formed indicator name", "GET", f"{V}/health/BAD!", auth="token",
      expect=422),
    R(12, "Health without logging in", "GET", f"{V}/health", expect=401),
    R(13, "Register a stranger", "POST", "/auth/register", body=user("email_stranger"),
      expect=201),
    R(14, "Log in stranger", "POST", "/auth/login",
      body={"email": "{{email_stranger}}", "password": PW}, expect=200,
      save={"token_s": "access_token"}),
    R(15, "Stranger reads the health (hidden)", "GET", f"{V}/health", auth="token_s",
      expect=404),
    R(16, "Stranger reads a history (hidden)", "GET", f"{V}/health/charging_v_idle",
      auth="token_s", expect=404),
    R(17, "Delete the car", "DELETE", V, auth="token", expect=204),
    R(18, "Health of a deleted car", "GET", f"{V}/health", auth="token", expect=404),
    R(19, "Delete the owner account", "DELETE", "/me", auth="token", expect=204),
    R(20, "Delete the stranger account", "DELETE", "/me", auth="token_s", expect=204),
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
                 "email_owner": "p5-owner-{{run}}@example.com",
                 "email_stranger": "p5-stranger-{{run}}@example.com"}  # fmt: skip
    coll = {
        "info": {
            "name": "AutoCare Phase 5 (health)",
            "_postman_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "autocare-p5")),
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
    env = {"email_owner": f"p5-owner-{tag}@example.com",
           "email_stranger": f"p5-stranger-{tag}@example.com"}  # fmt: skip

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
        export(here / "autocare_phase5.postman_collection.json")
    elif sys.argv[1:2] == ["run"]:
        sys.exit(run(sys.argv[2] if len(sys.argv) > 2 else "http://localhost:8000"))
    else:
        print(__doc__)
