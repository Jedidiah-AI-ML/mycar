"""Build the Phase 5 evaluation set: simulated cars, clean and with faults, through the
virtual device, as per-trip indicator rows plus each fault run's ground truth.

    cd ml
    uv run python -m ml.health.eval_set          # ~10 min on 11 worker processes; cached

- **Clean:** 5 profiles x 4 seeds x 90 days. Seeds 1-2 are for tuning, 3-4 for reporting.
- **Faults:** 9 library faults x 5 profiles x 2 seeds (one for tuning, one for reporting),
  90 days each. Onset is after burn-in: day 20 for day-clock faults, 600 km for km-clock
  faults, so the baseline is learnt on a healthy car. Ramps and shapes are the library's.
- **Ground truth per fault run:** when the fault started (trip, day, km) and when its first
  DTC went pending and confirmed (None if it never set within the run, or never sets).

Writes `DATASETS_DIR/interim/phase5_eval_trips.parquet` and `phase5_eval_truth.parquet`.
"""

from __future__ import annotations

import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO), str(REPO / "simulator")]

PROFILES = {
    "toyota_corolla_1_8_2009": (1.8, 4), "toyota_camry_2_4_2007": (2.4, 4),
    "honda_accord_2_4_2008": (2.4, 4), "lexus_rx350_3_5_2010": (3.5, 6),
    "toyota_sienna_3_5_2011": (3.5, 6),
}  # fmt: skip
FAULTS = ["weak_battery", "failing_alternator", "stuck_open_thermostat", "low_coolant",
          "vacuum_leak", "dirty_maf", "misfire", "ageing_o2", "catalyst_degradation"]  # fmt: skip
DAYS = 90
ONSET = {"days": 20, "km": 600}
CLEAN_SEEDS = {1: "tune", 2: "tune", 3: "report", 4: "report"}
FAULT_SEEDS = {11: "tune", 12: "report"}


def _job(args):
    import numpy as np  # noqa: F401 - workers import lazily (Windows spawns fresh processes)

    from autocare_sim.device import Device
    from autocare_sim.faults import fault, library
    from autocare_sim.run import simulate

    from ml.health.indicators import TripInput, compute
    from ml.health.sim_io import trips_from_run

    pid, seed, fname, split = args
    disp, cyl = PROFILES[pid]
    faults = None
    if fname:
        clock = library()[fname]["clock"]
        faults = [fault(fname, onset=ONSET[clock])]
    tl = simulate(pid, days=DAYS, seed=seed, faults=faults)
    run_ = Device(f"EV-{seed}", tl, seed=seed, clock_faults=False).run(drain_days=0)
    trips = trips_from_run(run_)
    run_id = f"{pid}|{fname or 'clean'}|{seed}"
    km0 = tl.trips[0].odometer_km_start if tl.trips else 0.0
    rows = []
    for n, tr in enumerate(tl.trips, start=1):
        if n not in trips:
            continue
        v = compute(TripInput(trips[n], displacement_l=disp, parked_before_s=tr.parked_before_s))
        rows.append({"run": run_id, "profile": pid, "cyl": cyl, "disp": disp, "seed": seed,
                     "fault": fname or "clean", "split": split, "trip": n, "day": tr.days,
                     "km": tr.odometer_km_start - km0, "trip_km": tr.out.distance_km}
                    | {k: x.value for k, x in v.items()})  # fmt: skip
    truth = None
    if fname:
        gt = tl.ground_truth()
        row = next(f for f in gt["faults"] if f["fault"] == fname)
        pend = [c["pending"] for c in row["codes"].values() if c["pending"]]
        conf = [c["confirmed"] for c in row["codes"].values() if c["confirmed"]]
        first = lambda xs: min(xs, key=lambda e: e["trip"]) if xs else None  # noqa: E731
        p, c, s = first(pend), first(conf), row["start"]
        truth = {"run": run_id, "profile": pid, "fault": fname, "seed": seed, "split": split,
                 "codes": ",".join(row["codes"]),
                 "start_trip": s and s["trip"] + 1, "start_day": s and s["days"],
                 "start_km": s and s["km"] - km0,
                 "pending_trip": p and p["trip"] + 1, "pending_day": p and p["days"],
                 "pending_km": p and p["km"] - km0,
                 "confirmed_trip": c and c["trip"] + 1, "confirmed_day": c and c["days"],
                 "confirmed_km": c and c["km"] - km0,
                 "end_day": tl.trips[-1].days, "end_km": tl.trips[-1].odometer_km_end - km0}  # fmt: skip
    return rows, truth


def jobs():
    out = [(pid, s, None, sp) for pid in PROFILES for s, sp in CLEAN_SEEDS.items()]
    out += [(pid, s, f, sp) for f in FAULTS for pid in PROFILES for s, sp in FAULT_SEEDS.items()]
    return out


def build(workers: int | None = None):
    import pandas as pd

    from dotenv import load_dotenv

    load_dotenv(REPO / ".env")
    interim = Path(os.environ["DATASETS_DIR"]) / "interim"
    todo = jobs()
    t0 = time.time()
    rows, truth = [], []
    with Pool(workers or max(1, (os.cpu_count() or 2) - 1)) as pool:
        for k, (r, t) in enumerate(pool.imap_unordered(_job, todo), start=1):
            rows += r
            if t:
                truth.append(t)
            if k % 10 == 0:
                print(f"  {k}/{len(todo)} runs, {time.time() - t0:.0f} s", flush=True)
    pd.DataFrame(rows).to_parquet(interim / "phase5_eval_trips.parquet")
    pd.DataFrame(truth).to_parquet(interim / "phase5_eval_truth.parquet")
    print(f"{len(todo)} runs, {len(rows)} trips in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    build()
