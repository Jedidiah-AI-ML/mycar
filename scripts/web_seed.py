"""Seed the local database the web app's browser tests read (Phase 7 step 3 onwards).

    docker compose up -d db
    cd backend
    uv run python ../scripts/web_seed.py          # ~15 min, once; re-run to start fresh
    uv run python ../scripts/web_seed.py --weekly # only add past weekly reports

Local only: rebuilds a throwaway `autocare_web` database, runs its own API on port 8017
while seeding, and drives real simulated data through the real gateway and pipeline.

- **Owner** `web-owner@example.com` with two cars, each with a claimed device and 35 days
  of Lagos driving:
  - **Corolla:** healthy, no faults;
  - **Camry:** a failing alternator from day 20 (a Health anomaly and a Service-soon alert)
    and a stuck-open thermostat from day 28 (code P0128).
- **Viewer** `web-viewer@example.com` with viewer access to the Camry (for step 4).
- **Admin** `web-admin@example.com`, so tests can provision fresh devices to claim.
- A past oil change on each car, so Maintenance has history.

Writes `web/tests/e2e/.seed.json` (git-ignored): the test accounts' local password, the car
ids, and the Corolla's device token so a test can post a "live" batch stamped now.
"""

import json
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "simulator"), str(REPO / "backend")]

import phase2_gate as g  # noqa: E402
from autocare_sim.device import Device  # noqa: E402
from autocare_sim.faults import fault  # noqa: E402
from autocare_sim.network import Network  # noqa: E402
from autocare_sim.run import LAGOS, simulate  # noqa: E402

g.GATE_DB, g.PORT = "autocare_web", 8017
g.BASE = f"http://127.0.0.1:{g.PORT}"
g.PG = "autocare:autocare@127.0.0.1:5433"  # localhost can resolve to IPv6 and hang on Windows
PASSWORD = "web-e2e-password-1"  # noqa: S105 - local throwaway accounts only
DAYS = 35
DAY_MS = 86_400_000
OUT = REPO / "web" / "tests" / "e2e" / ".seed.json"

# Like the test suite: no real (paid) LLM calls, no email or push from seeding. start_api
# copies os.environ, and these override the values in .env.
NO_SECRETS = {"LLM_API_KEY": "", "RESEND_API_KEY": "", "SMTP_PASSWORD": "", "VAPID_PRIVATE_KEY": ""}


def psql(sql: str) -> str:  # g.psql's default db is bound at import, so always pass ours
    return g.psql(sql, db=g.GATE_DB)


def scalar(sql: str) -> int:
    return int(psql(sql) or 0)


CARS = [  # key, profile, vehicle fields, faults, seed
    ("corolla", "toyota_corolla_1_8_2009",
     {"make": "Toyota", "model": "Corolla", "year": 2009, "displacement_l": 1.8, "cylinders": 4,
      "nickname": "Daily Corolla", "odometer_at_install_km": 150_000, "oil_type": "semi_synthetic"},
     lambda: None, 63),
    ("camry", "toyota_camry_2_4_2007",
     {"make": "Toyota", "model": "Camry", "year": 2007, "displacement_l": 2.4, "cylinders": 4,
      "nickname": "Family Camry", "odometer_at_install_km": 210_000},
     lambda: [fault("failing_alternator", onset=20),
              fault("stuck_open_thermostat", onset=28, ramp=3)],
     64),
]  # fmt: skip


def register(email: str, consents=("service_processing", "location")) -> str:
    g.api("POST", "/auth/register", {"email": email, "password": PASSWORD,
          "display_name": email.split("@")[0].replace("web-", "").title(),
          "consents": list(consents)})  # fmt: skip
    return g.api("POST", "/auth/login", {"email": email, "password": PASSWORD})["access_token"]


def main() -> int:
    if sys.argv[1:] == ["--weekly"]:  # add reports to an existing seed, without re-simulating
        __import__("os").environ.update(NO_SECRETS)
        proc = g.start_api(Path(__import__("tempfile").mkdtemp(prefix="web_seed_")) / "api.log")
        try:
            weekly_reports(datetime.now(UTC))
        finally:
            g.stop_api(proc)
        return 0
    started = time.time()
    tmp = Path(__import__("tempfile").mkdtemp(prefix="web_seed_"))
    print("1/4 fresh autocare_web database + local API ...", flush=True)
    g.reset_database()
    __import__("os").environ.update(NO_SECRETS)
    proc = g.start_api(tmp / "api.log")
    try:
        seed = run()
    finally:
        g.stop_api(proc)
    OUT.write_text(json.dumps(seed, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT} in {(time.time() - started) / 60:.1f} min", flush=True)
    return 0


def weekly_reports(now: datetime, weeks: int = 4) -> None:
    """The real `weekly.reports` job for the last few Mondays (it normally runs on real Mondays,
    after the simulated data would have arrived). Run by the seed API's own worker."""
    print(f"    weekly reports for the last {weeks} Mondays ...", flush=True)
    monday = (now - timedelta(days=now.weekday())).replace(hour=6, minute=0, second=0)
    for i in range(weeks):
        at = (monday - timedelta(days=7 * i)).isoformat()
        payload = json.dumps({"for": at})
        sql = f"INSERT INTO jobs (name, payload) VALUES ('weekly.reports', '{payload}')"  # noqa: S608
        psql(sql)  # our own timestamp, nothing from outside
    for _ in range(150):
        if (
            scalar(
                "SELECT count(*) FROM jobs WHERE name = 'weekly.reports' "
                "AND status IN ('queued','running','failed') AND run_at < now()"
            )
            == 0
        ):
            break
        time.sleep(2)
    n = scalar("SELECT count(*) FROM insights WHERE kind = 'weekly_report'")
    print(f"    {n} stored", flush=True)


def run() -> dict:
    now = datetime.now(UTC)
    start = datetime.combine(now.astimezone(LAGOS).date() - timedelta(days=DAYS),
                             datetime.min.time(), LAGOS)  # fmt: skip

    print("2/4 accounts, cars, devices ...", flush=True)
    register("web-admin@example.com")
    psql("UPDATE users SET is_admin = true WHERE email = 'web-admin@example.com'")
    admin = g.api("POST", "/auth/login", {"email": "web-admin@example.com",
                  "password": PASSWORD})["access_token"]  # fmt: skip
    owner = register("web-owner@example.com")
    register("web-viewer@example.com", consents=("service_processing",))
    cars = {}
    for key, pid, fields, faults, seed in CARS:
        v = g.api("POST", "/vehicles", {**fields, "installed_at": start.date().isoformat()}, owner)
        dev = g.api("POST", "/admin/devices", {}, admin)
        g.api("POST", f"/vehicles/{v['id']}/device",
              {"device_id": dev["id"], "claim_code": dev["claim_code"]}, owner)  # fmt: skip
        oil = (start - timedelta(days=60)).date().isoformat()
        g.api("POST", f"/vehicles/{v['id']}/service-records",
              {"item_key": "engine_oil", "done_on": oil, "before_install": True,
               "notes": "Seeded: last oil change before the device"}, owner)  # fmt: skip
        cars[key] = {"pid": pid, "faults": faults, "seed": seed, "vid": v["id"], "dev": dev}
    g.api("POST", f"/vehicles/{cars['camry']['vid']}/access",
          {"email": "web-viewer@example.com", "role": "viewer"}, owner)  # fmt: skip

    print(f"3/4 simulating {DAYS} days x {len(cars)} cars, uploading ...", flush=True)
    for key, car in cars.items():
        tt = time.time()
        tl = simulate(car["pid"], days=DAYS, seed=car["seed"], start=start, faults=car["faults"]())
        tl.trips = [t for t in tl.trips if t.end < now - timedelta(minutes=10)]
        t0, t1 = int(tl.trips[0].t_ms[0]), int(tl.trips[-1].t_ms[-1])
        sink = g.RecordingSink(g.BASE, car["dev"]["id"], car["dev"]["token"].split(".", 1)[1],
                               sim_clock=True)  # fmt: skip
        net = Network.lagos(t0, t1 + 3 * DAY_MS, seed=car["seed"])
        out = Device(car["dev"]["id"], tl, seed=car["seed"], network=net, sink=sink).run()
        print(f"    {key:8s} {len(tl.trips):3d} trips, {len(out.produced):5d} batches, "
              f"{time.time() - tt:.0f} s", flush=True)  # fmt: skip

    print("4/4 waiting for the pipeline (trips, health, alerts) ...", flush=True)
    for _ in range(900):
        busy = scalar("SELECT count(*) FROM jobs WHERE status IN ('queued','running','failed') "
                        "AND run_at < now() + interval '1 minute'")  # fmt: skip
        if busy == 0:
            break
        time.sleep(2)
    weekly_reports(now)
    alerts = psql("SELECT v.nickname || ': ' || a.subject || ' (' || a.severity || ')' "
                    "FROM alerts a JOIN vehicles v ON v.id = a.vehicle_id "
                    "WHERE a.state <> 'resolved' ORDER BY a.id")  # fmt: skip
    codes = psql("SELECT DISTINCT code || ' ' || status FROM dtc_events")
    print("    open alerts:", alerts.replace("\n", "; ") or "none", flush=True)
    print("    codes:", codes.replace("\n", "; ") or "none", flush=True)

    return {
        "password": PASSWORD,
        "owner": "web-owner@example.com",
        "viewer": "web-viewer@example.com",
        "admin": "web-admin@example.com",
        "cars": {k: {"id": c["vid"], "device_id": c["dev"]["id"], "device_token": c["dev"]["token"]}
                 for k, c in cars.items()},
        "seeded_at": now.isoformat(),
    }  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
