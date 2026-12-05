"""Phase 5 exit gate (docs/plans/phase5-plan.md step 6): health scoring end to end.

    docker compose up -d db
    cd simulator
    uv run python ../scripts/phase5_gate.py              # ~45-60 min

Local only (nothing touches Neon or Railway). Reuses the Phase 2 gate's plumbing: a
throwaway `autocare_gate5` database and its own API on port 8015 with the simulation clock.
The LLM is off: fault-code explanations aren't under test here.

1. Four Toyota Corollas drive 50 days of Lagos traffic, uploaded over HTTP with Lagos
   coverage: one with a vacuum leak, one with a failing alternator, one with a stuck-open
   thermostat (each starting on day 20, after burn-in), and one clean car.
2. The pipeline assembles, summarises and **health-scores** every trip in the backend.
3. Checked:
   - each fault car's first alert on an indicator that can see its fault opens before the
     simulator's pending code (lead > 0), on the **same trip** (±1) the notebook's own code
     (ml/health, the backend's settings and priors) gives on the same device data;
   - the clean car raises no Service soon;
   - `GET /vehicles/{id}/health` shows the raised indicator, and the anomaly with it;
   - no dead jobs.
Writes `ml/reports/phase5_gate.md`. Exit code 1 if the gate fails.
"""

import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "simulator"), str(REPO)]

import phase2_gate as g  # noqa: E402
import yaml  # noqa: E402
from ml.health.detect import SPECS, Settings, run  # noqa: E402
from ml.health.indicators import TripInput, compute  # noqa: E402
from ml.health.sim_io import trips_from_run  # noqa: E402

from autocare_sim.device import Device  # noqa: E402
from autocare_sim.faults import fault  # noqa: E402
from autocare_sim.network import Network  # noqa: E402
from autocare_sim.run import LAGOS, simulate  # noqa: E402

g.GATE_DB, g.PORT = "autocare_gate5", 8015
g.BASE = f"http://127.0.0.1:{g.PORT}"
DAYS = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 50
PID, DISP, CYL = "toyota_corolla_1_8_2009", 1.8, 4
FAMILY = "4-cyl 1.7-2.0 L"
DAY_MS = 86_400_000
TRIMS = ["trim_idle_b1", "trim_cruise_b1", "ltft_b1"]
CARS = [  # name, fault (onset after burn-in), indicators that can see it, seed
    ("vacuum", "vacuum_leak", TRIMS + ["maf_idle_norm", "maf_vs_map", "idle_rpm_std"], 51),
    ("alternator", "failing_alternator", ["charging_v_idle", "batt_rest_v", "batt_crank_min_v"], 52),
    ("thermostat", "stuck_open_thermostat", ["warmup_s", "coolant_10min_c", "coolant_idle_peak_c"], 53),
    ("clean", None, [], 54),
]  # fmt: skip
ONSET_DAY = 20
DET = yaml.safe_load((REPO / "backend/app/config/health/detector.yaml").read_text("utf-8"))
SETTINGS = Settings(**DET["settings"])
PRIORS = DET["priors"].get(FAMILY, {})


def psql(sql: str) -> str:
    return g.psql(sql, db=g.GATE_DB)


def scalar(sql: str) -> int:
    return int(psql(sql) or 0)


def register(email: str) -> str:
    g.api("POST", "/auth/register", {"email": email, "password": g.PASSWORD,
          "display_name": email.split("@")[0], "consents": ["service_processing"]})  # fmt: skip
    return g.api("POST", "/auth/login", {"email": email, "password": g.PASSWORD})["access_token"]


def expected_first_alert(tl, run_, relevant, from_trip: int) -> tuple[int | None, str | None]:
    """The notebook's code on the same device data: the first trip (1-based, from the fault's
    start) where a relevant indicator rises to Watch or above, and which indicator."""
    trips = trips_from_run(run_)
    series: dict[str, list] = {}
    for n, tr in enumerate(tl.trips, start=1):
        if n not in trips:
            continue
        v = compute(TripInput(trips[n], displacement_l=DISP, parked_before_s=tr.parked_before_s))
        for k, x in v.items():
            series.setdefault(k, []).append((n, tr.start.timestamp() / 86400.0, x.value))
    best = (None, None)
    for k in relevant:
        pts = series.get(k)
        if not pts or not SPECS[k].detect:
            continue
        steps = run([p[2] for p in pts], [p[1] for p in pts], SPECS[k], PRIORS.get(k), SETTINGS)
        prev = "normal"
        for (n, _, _), st in zip(pts, steps, strict=True):
            if n >= from_trip and prev == "normal" and st.level != "normal":
                if best[0] is None or n < best[0]:
                    best = (n, k)
                break
            prev = st.level
    return best


def main() -> int:
    started = time.time()
    tmp = Path(__import__("tempfile").mkdtemp(prefix="phase5_gate_"))
    os.environ["LLM_API_KEY"] = ""  # the API inherits this: no LLM calls
    print("1/5 fresh database + local API ...", flush=True)
    g.reset_database()
    proc = g.start_api(tmp / "api.log")
    try:
        return run_gate(started)
    finally:
        g.stop_api(proc)


def run_gate(started: float) -> int:  # noqa: C901, PLR0915 - a linear script reads best top to bottom
    now = datetime.now(UTC)
    today = now.astimezone(LAGOS).date()
    start = datetime.combine(today - timedelta(days=DAYS), datetime.min.time(), LAGOS)

    print("2/5 owners, cars, devices (via the API) ...", flush=True)
    admin_email = "gate5-admin@example.com"
    register(admin_email)
    psql(f"UPDATE users SET is_admin = true WHERE email = '{admin_email}'")
    admin = g.api("POST", "/auth/login", {"email": admin_email, "password": g.PASSWORD})
    admin = admin["access_token"]
    cars = []
    for name, fname, relevant, seed in CARS:
        email = f"gate5-{name}@example.com"
        tok = register(email)
        v = g.api("POST", "/vehicles", {"make": "Toyota", "model": "Corolla", "year": 2009,
                  "engine": "1ZZ-FE 1.8L I4", "displacement_l": DISP, "cylinders": CYL,
                  "odometer_at_install_km": 150_000, "installed_at": start.date().isoformat()},
                  tok)  # fmt: skip
        dev = g.api("POST", "/admin/devices", {}, admin)
        g.api("POST", f"/vehicles/{v['id']}/device",
              {"device_id": dev["id"], "claim_code": dev["claim_code"]}, tok)  # fmt: skip
        cars.append({"name": name, "fault": fname, "relevant": relevant, "seed": seed,
                     "email": email, "vid": v["id"], "dev": dev})  # fmt: skip

    print(f"3/5 simulating {DAYS} days x {len(cars)} cars, uploading ...", flush=True)
    for car in cars:
        faults = [fault(car["fault"], onset=ONSET_DAY)] if car["fault"] else None
        if car["fault"] == "low_coolant":  # (km clock; not used here)
            faults = [fault(car["fault"], onset=600)]
        tl = simulate(PID, days=DAYS, seed=car["seed"], start=start, faults=faults)
        tl.trips = [t for t in tl.trips if t.end < now - timedelta(minutes=10)]
        t0, t1 = int(tl.trips[0].t_ms[0]), int(tl.trips[-1].t_ms[-1])
        sink = g.RecordingSink(g.BASE, car["dev"]["id"], car["dev"]["token"].split(".", 1)[1],
                               sim_clock=True)  # fmt: skip
        net = Network.lagos(t0, t1 + 3 * DAY_MS, seed=car["seed"])
        tt = time.time()
        run_ = Device(car["dev"]["id"], tl, seed=car["seed"], network=net, sink=sink).run()
        car.update(tl=tl, run=run_)
        if car["fault"]:
            gt = tl.ground_truth()
            row = next(f for f in gt["faults"] if f["fault"] == car["fault"])
            pend = [c["pending"] for c in row["codes"].values() if c["pending"]]
            car["pending"] = min(pend, key=lambda e: e["trip"]) if pend else None
            car["fault_start"] = row["start"]
        if car["fault"]:
            # The notebook's side: the same device replayed offline with a true clock (the
            # uploaded data carries device-clock times, which the backend corrects on ingest).
            # Its samples come from the same seeded streams, so the values are identical.
            true_clock = Device(car["dev"]["id"], tl, seed=car["seed"], clock_faults=False).run(
                drain_days=0)  # fmt: skip
            start_trip = (car["fault_start"] or {}).get("trip", 0) + 1
            car["expected"] = expected_first_alert(tl, true_clock, car["relevant"], start_trip)
        else:
            car["expected"] = None
        print(f"    {car['name']:10s} {len(tl.trips):3d} trips, {len(run_.produced):5d} batches, "
              f"{time.time() - tt:.0f} s", flush=True)  # fmt: skip

    print("4/5 waiting for assembly, summaries and health scoring ...", flush=True)
    for _ in range(1200):
        busy = scalar("SELECT count(*) FROM jobs WHERE status IN ('queued','running','failed') "
                      "AND run_at < now() + interval '1 minute'")  # fmt: skip
        if busy == 0:
            break
        time.sleep(2)

    print("5/5 checking ...", flush=True)
    checks, rows = [], []
    for car in cars:
        tl, vid = car["tl"], car["vid"]
        starts = {round(t.start.timestamp()): n for n, t in enumerate(tl.trips, start=1)}

        def trip_no(ts_epoch: float) -> int | None:
            for d in (0, -1, 1, -2, 2):
                if round(ts_epoch) + d in starts:
                    return starts[round(ts_epoch) + d]
            return None

        anomalies = psql(
            "SELECT indicator, state, peak_level, extract(epoch from opened_at) FROM anomalies "
            f"WHERE vehicle_id = '{vid}' ORDER BY opened_at"
        )  # fmt: skip
        anom = [r.split("|") for r in anomalies.splitlines() if r.strip()]
        scored = scalar(f"SELECT count(DISTINCT trip_id) FROM trip_indicators WHERE vehicle_id = '{vid}'")
        tok = g.api("POST", "/auth/login", {"email": car["email"], "password": g.PASSWORD})["access_token"]
        health = g.api("GET", f"/vehicles/{vid}/health", None, tok)
        if car["fault"] is None:
            ss = [a for a in anom if a[2] == "service_soon"]
            watch = [a for a in anom if a[2] == "watch"]
            km = tl.trips[-1].odometer_km_end - tl.trips[0].odometer_km_start
            checks.append((f"clean car: no Service soon ({km:,.0f} km)", not ss,
                           f"{len(ss)} Service soon, {len(watch)} Watch: "
                           f"{sorted({a[0] for a in anom}) or 'none'}"))  # fmt: skip
            rows.append({"car": car["name"], "trips": len(tl.trips), "scored": scored,
                         "alerts": len(anom), "first": "-", "expected": "-", "lead": "-"})  # fmt: skip
            continue
        start_trip = (car["fault_start"] or {}).get("trip", 0) + 1
        opened = [(trip_no(float(a[3])), a) for a in anom]
        # Alerts before the fault started are false alarms (e.g. burn-in); reported, not hidden.
        before = [a for n, a in opened if n is not None and n < start_trip]
        rel = [(n, a) for n, a in opened if a[0] in car["relevant"] and n is not None
               and n >= start_trip]  # fmt: skip
        first = (rel[0][0], rel[0][1][0], rel[0][1][2]) if rel else None
        exp_trip, exp_ind = car["expected"]
        pend = car["pending"]
        ok_found = first is not None and first[0] is not None and first[0] >= start_trip
        lead_km = None
        if ok_found and pend:
            det_km = tl.trips[first[0] - 1].odometer_km_start
            lead_km = pend["km"] - det_km
        checks += [
            (f"{car['name']}: alert from a relevant indicator after the fault started", ok_found,
             f"{first[1]} on trip {first[0]} ({first[2]}); fault from trip {start_trip}" if first else "none"),
            (f"{car['name']}: before the pending code",
             ok_found and (pend is None or first[0] < pend["trip"] + 1),
             f"lead {lead_km:,.0f} km" if lead_km is not None else
             ("no code set in the run" if not pend else "after the code")),
            (f"{car['name']}: same trip as the notebook's code (±1)",
             ok_found and exp_trip is not None and abs(first[0] - exp_trip) <= 1,
             f"backend trip {first[0] if first else None} ({first[1] if first else '-'}) vs "
             f"notebook trip {exp_trip} ({exp_ind})"),
            (f"{car['name']}: no Service soon before the fault started",
             not [a for a in before if a[2] == "service_soon"],
             f"{len(before)} earlier alerts: "
             + (", ".join(f"{a[0]} ({a[2]})" for a in before) or "none")),
            (f"{car['name']}: GET /health shows it", any(
                i["indicator"] == (first[1] if first else None) and i["status"] == "ok"
                for i in health["indicators"]) and bool(health["anomalies"] or health["recently_cleared"]),
             f"overall {health['overall']}, {len(health['anomalies'])} open"),
        ]  # fmt: skip
        rows.append({"car": car["name"], "trips": len(tl.trips), "scored": scored, "alerts": len(anom),
                     "first": f"{first[1]} @ trip {first[0]}" if first else "none",
                     "expected": f"{exp_ind} @ trip {exp_trip}",
                     "lead": f"{lead_km:,.0f} km" if lead_km is not None else "-"})  # fmt: skip
    dead = scalar("SELECT count(*) FROM jobs WHERE status = 'dead'")
    scored_all = all(r["scored"] > 0 for r in rows)
    checks += [("no dead jobs", dead == 0, f"{dead} dead"),
               ("every car's trips were health-scored", scored_all,
                ", ".join(f"{r['car']} {r['scored']}/{r['trips']}" for r in rows))]  # fmt: skip
    passed = all(ok for _, ok, _ in checks)

    out = REPO / "ml" / "reports" / "phase5_gate.md"
    lines = ["# Phase 5 gate: health scoring end to end\n",
             f"Run by `scripts/phase5_gate.py` on {datetime.now():%Y-%m-%d %H:%M} ({DAYS} days, "
             f"4 Corollas, faults from day {ONSET_DAY}). Local Docker stack only; LLM off.\n",
             f"**Result: {'PASSED' if passed else 'FAILED'}**: {sum(ok for _, ok, _ in checks)} of "
             f"{len(checks)} checks.\n", "## Cars\n",
             "| Car | Trips | Scored | Alerts | First relevant alert (backend) | Notebook's code | Lead before pending code |",
             "|---|---|---|---|---|---|---|"]  # fmt: skip
    lines += [f"| {r['car']} | {r['trips']} | {r['scored']} | {r['alerts']} | {r['first']} | "
              f"{r['expected']} | {r['lead']} |" for r in rows]  # fmt: skip
    lines += ["\n## Checks\n", "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {n} | {'PASS' if ok else 'FAIL'} | {d} |" for n, ok, d in checks]
    lines += ["\n## Notes\n",
              "- The notebook's code here is `ml/health` run on the very device data that was uploaded, "
              "with the backend's generated settings and priors (`backend/app/config/health/`).",
              "- Simulated data has no added noise here (unlike notebook 04), so alerts come early; "
              "the realistic numbers are in `phase5_detection.md`.",
              f"- Took {time.time() - started:.0f} s."]  # fmt: skip
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print()
    for n, ok, d in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {n}: {d}")
    print(f"\n{'PASSED' if passed else 'FAILED'}; report: {out.relative_to(REPO)}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
