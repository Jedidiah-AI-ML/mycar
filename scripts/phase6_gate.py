"""Phase 6 exit gate (docs/plans/phase6-plan.md step 6): fault -> alert -> push -> explanation.

    docker compose up -d db
    cd backend
    uv run python ../scripts/phase6_gate.py              # ~25-35 min

Runs in the backend's environment: it has the simulator's few dependencies, and the web-push
crypto to decrypt pushes the way a browser does. Local only: a throwaway `autocare_gate6`
database, its own API on port 8016, a local fake push service and a local fake mail server
(scripts/fake_notify.py). The LLM is off, so explanations are the plain templates.

1. Three Toyota Corollas drive 35 days of Lagos traffic, uploaded over HTTP:
   - **alternator:** a failing alternator from day 20 -> a health anomaly -> a **Service soon**
     alert -> a push and an email, each with a readable explanation;
   - **coolant:** a coolant leak (from 100 km) until it overheats -> the device's critical
     packet -> a **Stop safely** alert -> a push **within 30 s of the packet** (PRD 9);
   - **clean:** no fault -> **no push**.
2. Each owner subscribes a "browser" to push and turns quiet hours off (so the run's time of
   day doesn't matter). The API sends real VAPID-signed, encrypted pushes; the fake push
   service decrypts them with the subscription's keys.
3. Checked: the alerts and tiers, the push titles, no personal data in any push, the emails
   and their explanations, the Stop-safely latency, no push for the clean car, no dead jobs.
Writes `ml/reports/phase6_gate.md`. Exit code 1 if the gate fails.
"""

import os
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
from fake_notify import FakeMailServer, FakePushService  # noqa: E402

from app.services.notify.vapid import new_pair  # noqa: E402

g.GATE_DB, g.PORT = "autocare_gate6", 8016
g.BASE = f"http://127.0.0.1:{g.PORT}"
DAYS = 35
PID = "toyota_corolla_1_8_2009"
DAY_MS = 86_400_000
VINS = {"alternator": "GATE6VIN000000001", "coolant": "GATE6VIN000000002",
        "clean": "GATE6VIN000000003"}  # fmt: skip
CARS = [  # name, faults, seed
    ("alternator", lambda: [fault("failing_alternator", onset=20)], 61),
    ("coolant", lambda: [fault("low_coolant", onset=100, ramp=400)], 62),
    ("clean", lambda: None, 63),
]


def psql(sql: str) -> str:
    return g.psql(sql, db=g.GATE_DB)


def scalar(sql: str) -> int:
    return int(psql(sql) or 0)


class TimedSink(g.RecordingSink):
    """Remembers when (wall clock) each critical packet was posted, for the latency check."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.critical_posted: list[float] = []

    def post(self, kind, body, true_ms=None):
        if kind == "critical":
            self.critical_posted.append(time.time())
        return super().post(kind, body, true_ms)


def main() -> int:
    started = time.time()
    push = FakePushService().start()
    mail = FakeMailServer().start()
    pub, priv = new_pair()
    os.environ.update({
        "LLM_API_KEY": "", "VAPID_PUBLIC_KEY": pub, "VAPID_PRIVATE_KEY": priv,
        "VAPID_SUBJECT": "mailto:gate@example.com", "SMTP_HOST": "127.0.0.1",
        "SMTP_PORT": str(mail.port), "SMTP_STARTTLS": "false", "SMTP_USER": "gate",
        "SMTP_PASSWORD": "gate", "EMAIL_FROM": "autocare-gate@example.com",
    })  # fmt: skip
    tmp = Path(__import__("tempfile").mkdtemp(prefix="phase6_gate_"))
    print("1/5 fresh database + local API, fake push service and mail server ...", flush=True)
    g.reset_database()
    proc = g.start_api(tmp / "api.log")
    try:
        return run(started, push, mail)
    finally:
        g.stop_api(proc)
        push.stop()
        mail.stop()


def register(email: str) -> str:
    g.api("POST", "/auth/register", {"email": email, "password": g.PASSWORD,
          "display_name": email.split("@")[0], "consents": ["service_processing"]})  # fmt: skip
    return g.api("POST", "/auth/login", {"email": email, "password": g.PASSWORD})["access_token"]


def run(started: float, push: FakePushService, mail: FakeMailServer) -> int:  # noqa: C901, PLR0915
    now = datetime.now(UTC)
    start = datetime.combine(now.astimezone(LAGOS).date() - timedelta(days=DAYS),
                             datetime.min.time(), LAGOS)  # fmt: skip

    print("2/5 owners, cars, devices, push subscriptions (via the API) ...", flush=True)
    admin_email = "gate6-admin@example.com"
    register(admin_email)
    psql(f"UPDATE users SET is_admin = true WHERE email = '{admin_email}'")
    admin = g.api("POST", "/auth/login", {"email": admin_email, "password": g.PASSWORD})
    admin = admin["access_token"]
    cars = []
    for name, faults, seed in CARS:
        email = f"gate6-{name}@example.com"
        tok = register(email)
        v = g.api("POST", "/vehicles", {"make": "Toyota", "model": "Corolla", "year": 2009,
                  "displacement_l": 1.8, "cylinders": 4, "nickname": f"Gate {name} car",
                  "odometer_at_install_km": 150_000, "installed_at": start.date().isoformat()},
                  tok)  # fmt: skip
        psql(f"UPDATE vehicles SET vin = '{VINS[name]}' WHERE id = '{v['id']}'")
        dev = g.api("POST", "/admin/devices", {}, admin)
        g.api("POST", f"/vehicles/{v['id']}/device",
              {"device_id": dev["id"], "claim_code": dev["claim_code"]}, tok)  # fmt: skip
        g.api("POST", "/me/push-subscriptions", push.subscription(name), tok)
        g.api("PATCH", "/me/notification-prefs", {"quiet_start": "00:00", "quiet_end": "00:00"}, tok)
        cars.append({"name": name, "faults": faults, "seed": seed, "email": email,
                     "vid": v["id"], "dev": dev})  # fmt: skip

    print(f"3/5 simulating {DAYS} days x {len(cars)} cars, uploading ...", flush=True)
    for car in cars:
        tl = simulate(PID, days=DAYS, seed=car["seed"], start=start, faults=car["faults"]())
        tl.trips = [t for t in tl.trips if t.end < now - timedelta(minutes=10)]
        t0, t1 = int(tl.trips[0].t_ms[0]), int(tl.trips[-1].t_ms[-1])
        sink = TimedSink(g.BASE, car["dev"]["id"], car["dev"]["token"].split(".", 1)[1],
                         sim_clock=True)  # fmt: skip
        net = Network.lagos(t0, t1 + 3 * DAY_MS, seed=car["seed"])
        tt = time.time()
        run_ = Device(car["dev"]["id"], tl, seed=car["seed"], network=net, sink=sink).run()
        car.update(tl=tl, sink=sink)
        print(f"    {car['name']:10s} {len(tl.trips):3d} trips, {len(run_.produced):5d} batches, "
              f"{len(sink.critical_posted)} critical packets, {time.time() - tt:.0f} s", flush=True)  # fmt: skip

    print("4/5 waiting for the pipeline, alerts and notifications ...", flush=True)
    for _ in range(900):
        busy = scalar("SELECT count(*) FROM jobs WHERE status IN ('queued','running','failed') "
                      "AND run_at < now() + interval '1 minute'")  # fmt: skip
        if busy == 0:
            break
        time.sleep(2)
    time.sleep(2)

    print("5/5 checking ...", flush=True)
    checks, rows = [], []
    by_car = {c["name"]: c for c in cars}
    for car in cars:
        name, vid = car["name"], car["vid"]
        alerts = [r.split("|") for r in psql(
            f"SELECT rule, subject, severity, state FROM alerts WHERE vehicle_id = '{vid}' "
            "ORDER BY id").splitlines() if r.strip()]  # fmt: skip
        pushes = [p for p in push.pushes if p.name == name]
        mails = [m for m in mail.mails if car["email"] in m.to]
        car.update(alerts=alerts, pushes=pushes, mails=mails)
        rows.append({"car": name, "alerts": ", ".join(f"{a[1]} ({a[2]})" for a in alerts) or "none",
                     "pushes": "; ".join((p.payload or {}).get("title", "?") for p in pushes) or "none",
                     "emails": "; ".join(m.subject for m in mails) or "none"})  # fmt: skip

    alt = by_car["alternator"]
    ss = [a for a in alt["alerts"] if a[1] == "charging_v_idle" and a[2] == "service_soon"]
    alt_push = [p for p in alt["pushes"] if (p.payload or {}).get("title") ==
                "Service soon: Charging voltage at idle"]  # fmt: skip
    alt_mail = [m for m in alt["mails"] if "Service soon: Charging voltage at idle" in m.subject]
    checks += [
        ("alternator: Service soon alert on charging voltage", bool(ss),
         ", ".join(f"{a[1]} {a[2]}" for a in alt["alerts"]) or "no alerts"),
        ("alternator: push received (VAPID-signed, decrypted)",
         bool(alt_push) and all(p.vapid for p in alt_push),
         f"{len(alt_push)} matching of {len(alt['pushes'])} pushes"),
        ("alternator: email with a readable explanation",
         bool(alt_mail) and "lower than this car's usual" in alt_mail[0].body
         and "What to do now:" in alt_mail[0].body,
         alt_mail[0].subject if alt_mail else "no email"),
    ]  # fmt: skip

    cool = by_car["coolant"]
    crit = [a for a in cool["alerts"] if a[0] == "critical" and a[2] == "stop_safely"]
    cool_push = [p for p in cool["pushes"] if (p.payload or {}).get("severity") == "stop_safely"]
    latency = (cool_push[0].at - cool["sink"].critical_posted[0]
               if cool_push and cool["sink"].critical_posted else None)  # fmt: skip
    cool_mail = [m for m in cool["mails"] if m.subject.startswith("AutoCare Stop safely")]
    checks += [
        ("coolant: the device sent a critical packet", bool(cool["sink"].critical_posted),
         f"{len(cool['sink'].critical_posted)} packets"),
        ("coolant: Stop safely alert", bool(crit),
         ", ".join(f"{a[1]} {a[2]}" for a in crit) or "none"),
        ("coolant: Stop safely pushed within 30 s of the packet",
         latency is not None and latency < 30,
         f"{latency:.2f} s" if latency is not None else "no push"),
        ("coolant: Stop safely email, with the fixed safety wording",
         bool(cool_mail) and "never open the radiator cap while hot" in cool_mail[0].body,
         cool_mail[0].subject if cool_mail else "no email"),
    ]  # fmt: skip

    clean = by_car["clean"]
    checks.append(("clean car: no push", not clean["pushes"],
                   f"{len(clean['pushes'])} pushes; alerts: "
                   + (", ".join(f"{a[1]} ({a[2]})" for a in clean["alerts"]) or "none")))  # fmt: skip

    leaks = [p for p in push.pushes if p.payload and any(
        s in str(p.payload) for s in (*VINS.values(), "Gate ", "@example.com"))]  # fmt: skip
    undecrypted = [p for p in push.pushes if p.payload is None]
    dead = scalar("SELECT count(*) FROM jobs WHERE status = 'dead'")
    checks += [
        ("no personal data in any push", not leaks and not undecrypted,
         f"{len(push.pushes)} pushes, {len(leaks)} with personal data, "
         f"{len(undecrypted)} undecryptable"),
        ("no VIN in any email",
         not any(vin in m.body + m.subject for m in mail.mails for vin in VINS.values()),
         f"{len(mail.mails)} emails"),
        ("no dead jobs", dead == 0, f"{dead} dead"),
    ]  # fmt: skip
    passed = all(ok for _, ok, _ in checks)

    out = REPO / "ml" / "reports" / "phase6_gate.md"
    lines = ["# Phase 6 gate: fault -> alert -> push -> explanation\n",
             f"Run by `scripts/phase6_gate.py` on {datetime.now():%Y-%m-%d %H:%M} ({DAYS} days, "
             "3 Corollas). Local Docker stack, a local fake push service (real VAPID-signed, "
             "encrypted pushes, decrypted as a browser would) and a local fake mail server. "
             "LLM off: explanations are the templates.\n",
             f"**Result: {'PASSED' if passed else 'FAILED'}**: {sum(ok for _, ok, _ in checks)} "
             f"of {len(checks)} checks.\n", "## Cars\n",
             "| Car | Alerts | Pushes | Emails |", "|---|---|---|---|"]  # fmt: skip
    lines += [f"| {r['car']} | {r['alerts']} | {r['pushes']} | {r['emails']} |" for r in rows]
    lines += ["\n## Checks\n", "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {n} | {'PASS' if ok else 'FAIL'} | {d} |" for n, ok, d in checks]
    if alt_mail:
        lines += ["\n## The Service-soon email (as received)\n", "```",
                  f"Subject: {alt_mail[0].subject}", "", alt_mail[0].body.strip(), "```"]  # fmt: skip
    lines += ["\n## Notes\n", f"- Took {time.time() - started:.0f} s."]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print()
    for n, ok, d in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {n}: {d}")
    print(f"\n{'PASSED' if passed else 'FAILED'}; report: {out.relative_to(REPO)}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
