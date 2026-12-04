"""Builds 04_detection_eval.ipynb (Phase 5, step 2: the exit-gate report). Regenerate + execute:

    cd ml
    uv run python -m ml.health.eval_set        # once: the simulated evaluation set (~10 min)
    uv run python notebooks/_build_04_detection_eval.py
    uv run jupyter nbconvert --to notebook --execute --inplace notebooks/04_detection_eval.ipynb
"""

from pathlib import Path

import nbformat as nbf

CELLS: list[tuple[str, str]] = []


def md(src: str) -> None:
    CELLS.append(("md", src.strip()))


def code(src: str) -> None:
    CELLS.append(("code", src.strip()))


# =====================================================================================
md(r"""
# 04 · Detection and the evaluation report (Phase 5, step 2)

**Question.** Do the per-trip indicators (notebook 03), scored against each car's own
baseline, catch slowly developing faults **before the car's own fault code sets**, without
crying wolf on healthy cars?

**PRD 5 targets (v1):**
- detect **≥ 70 %** of injected gradual faults;
- median lead time **≥ 500 km** before the DTC (before the **pending** code, decision Q6);
- **≤ 1 false "Service soon" per 2,000 km** (0.5 per 1,000 km) on clean drives.

**Method**
- **Simulated evaluation set** (`ml/health/eval_set.py`), built on the 5 profiles:
  - 20 clean runs (4 seeds) and 90 fault runs (9 faults × 2 seeds), 90 days each;
  - faults start after burn-in;
  - the ground truth gives when each fault started and when its code went pending and confirmed.
- **Real-level noise** (decision after step 1): the simulator is 3–12× too clean, so each
  indicator gets per-trip noise up to the real within-car spread (VED, KIT, or a SEED where
  no real data exists).
- **Split by vehicle:** seeds 1–2 (clean) and 11 (faults) tune the thresholds; seeds 3–4
  and 12 are only used to report.
- **Detector:** `ml/health/detect.py`. Burn-in baseline with a prior → robust z → EWMA and
  CUSUM drift → hysteresis.
- **Trivial baseline:** a fixed population threshold on the raw value.
- **Isolation Forest** (decision Q2): evaluated as an extra signal, promoted only if it earns it.
- **Real traces:** fault ramps added to VED cars' real indicator series, so two fault types
  are judged against real noise.

**Mode 06 (step 3)** adds the ECU's own self-tests: O2 sensor response, catalyst
efficiency and misfire counts per cylinder, as margins to the ECU's limits. With them, the
target covers **all 9 library faults**.
""")

code(r"""
import os, sys, time, math, itertools
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
import matplotlib.pyplot as plt
from dotenv import load_dotenv

REPO = Path.cwd().resolve().parents[1] if Path.cwd().name == "notebooks" else Path.cwd().resolve().parent
load_dotenv(REPO / ".env")
DATASETS_DIR = Path(os.environ["DATASETS_DIR"])
RAW, INTERIM = DATASETS_DIR / "raw", DATASETS_DIR / "interim"
sys.path[:0] = [str(REPO), str(REPO / "simulator")]
pd.set_option("display.width", 170, "display.max_columns", 30)
plt.rcParams.update({"figure.dpi": 80, "figure.figsize": (7, 3.2)})

from ml.health.detect import LEVELS, SPECS, Settings, with_
from ml.health.evaluate import RANK, add_noise, false_alarms, raises, rmad, run_car, score_fault
from ml.health.datasets import kit_indicators

trips = pd.read_parquet(INTERIM / "phase5_eval_trips.parquet")
truth = pd.read_parquet(INTERIM / "phase5_eval_truth.parquet").set_index("run")
step1 = yaml.safe_load((REPO / "ml/reports/phase5_indicators.yaml").read_text("utf-8"))
DET = [k for k, s in SPECS.items() if s.detect and k in trips]
# Which indicators can physically see each fault. A detection counts for the gate only if
# one of these raised it; an alert on an unrelated indicator during the fault is a
# coincidence (a false alarm), not a detection.
TRIMS = ["trim_idle_b1", "trim_idle_b2", "trim_cruise_b1", "trim_cruise_b2", "ltft_b1"]
RELEVANT = {
    "weak_battery": ["batt_rest_v", "batt_crank_min_v"],
    "failing_alternator": ["charging_v_idle", "batt_rest_v", "batt_crank_min_v"],
    "stuck_open_thermostat": ["warmup_s", "coolant_10min_c", "coolant_idle_peak_c"],
    "low_coolant": ["coolant_idle_peak_c", "overheat_s", "warmup_s", "coolant_10min_c"],
    "vacuum_leak": TRIMS + ["maf_idle_norm", "maf_vs_map", "idle_rpm_std"],
    "dirty_maf": TRIMS + ["maf_idle_norm", "maf_vs_map"],
    "misfire": ["idle_rpm_std", "m06_misfire"] + TRIMS,
    "ageing_o2": TRIMS + ["m06_o2_b1s1", "m06_o2_b2s1"],
    "catalyst_degradation": TRIMS + ["m06_cat_b1", "m06_cat_b2"],
}
MODE01_FAULTS = ["weak_battery", "failing_alternator", "stuck_open_thermostat", "low_coolant",
                 "vacuum_leak", "dirty_maf", "misfire"]
# Since step 3 (Mode 06), the O2 sensor and catalyst are covered too: the target is all 9.
ALL_FAULTS = MODE01_FAULTS + ["ageing_o2", "catalyst_degradation"]
OUT = {"version": 1}
print(f"{trips.run.nunique()} runs, {len(trips):,} trips, {trips.groupby('run').km.max().sum():,.0f} km")
print(truth.groupby("fault")[["pending_km", "confirmed_km"]].apply(lambda d: d.notna().mean()).round(2))
""")

# =====================================================================================
md(r"""
## 1. Real-level noise

The target is each indicator's **within-car** (trip-to-trip) spread on real cars:

| Indicators | Source of the target |
|---|---|
| Fuel trims, idle airflow, idle RPM spread | VED (219 cars, notebook 03) |
| MAF vs MAP, warm-up time, coolant at 10 min | KIT (one real car, 80 trips) |
| Resting / cranking / charging voltage, idle peak coolant | **SEED (H10):** no public data has them |

The noise is added per trip on top of the simulator's own:
sd = √(target² − simulated²).
""")

code(r"""
sv = step1["spread_ved"]
kit = kit_indicators(RAW)
TARGETS = {
    "trim_idle_b1": ("abs", sv["trim_idle_b1"]["within_car"]),
    "trim_idle_b2": ("abs", sv["trim_idle_b2"]["within_car"]),
    "trim_cruise_b1": ("abs", sv["trim_cruise_b1"]["within_car"]),
    "trim_cruise_b2": ("abs", sv["trim_cruise_b2"]["within_car"]),
    "ltft_b1": ("abs", sv["ltft_b1"]["within_car"]),
    "idle_rpm_std": ("abs", sv["idle_rpm_std"]["within_car"]),
    "maf_idle_norm": ("rel", sv["maf_idle_norm"]["within_car"] / sv["maf_idle_norm"]["median"]),
    "maf_vs_map": ("rel", rmad(kit.maf_vs_map) / kit.maf_vs_map.median()),
    "warmup_s": ("abs", rmad(kit.warmup_s)),
    "coolant_10min_c": ("abs", rmad(kit.coolant_10min_c)),
    # SEED - validate (H10): no real data for these
    "batt_rest_v": ("abs", 0.03), "batt_crank_min_v": ("abs", 0.15),
    "charging_v_idle": ("abs", 0.05), "coolant_idle_peak_c": ("abs", 2.0),
    # SEED - validate (H10): Mode 06 margins; no public data has Mode 06 at all
    "m06_o2_b1s1": ("abs", 0.05), "m06_o2_b2s1": ("abs", 0.05),
    "m06_cat_b1": ("abs", 0.05), "m06_cat_b2": ("abs", 0.05),
}
noisy = add_noise(trips, TARGETS, seed=7)
check = pd.DataFrame({k: {"target": (t if kind == "abs" else f"{t:.1%} of median"),
                          "sim before": rmad_clean, "sim after": rmad_noisy}
                      for k, (kind, t) in TARGETS.items() if k in trips  # e.g. no car has a bank-2 O2 test
                      for rmad_clean, rmad_noisy in [(trips[trips.fault == "clean"].groupby("run")[k].agg(rmad).median(),
                                                      noisy[noisy.fault == "clean"].groupby("run")[k].agg(rmad).median())]}).T
print(check)
OUT["noise_targets"] = {k: {"kind": kind, "value": round(float(t), 4)} for k, (kind, t) in TARGETS.items()}
""")

# =====================================================================================
md(r"""
## 2. Priors for the simulated cars, and the runs

For the simulated cars, the priors (burn-in starting points) are the engine family's typical
value from the **tuning** clean cars, with the real-level noise as the trip-to-trip spread.
VED's priors are for real cars (section 6). Applied to simulated cars, they would only
measure how far the simulator is from Michigan.
""")

code(r"""
def family(cyl, disp):
    band = ("<=1.6" if disp <= 1.6 else "1.7-2.0" if disp <= 2.0 else "2.1-2.5" if disp <= 2.5
            else "2.6-3.0" if disp <= 3.0 else "3.1-3.6" if disp <= 3.6 else ">3.6")
    return f"{int(cyl)}-cyl {band} L"
noisy["family"] = [family(c, d) for c, d in zip(noisy.cyl, noisy.disp)]

tune_clean = noisy[(noisy.fault == "clean") & (noisy.split == "tune")]
PRIORS = {}
for fam, d in tune_clean.groupby("family"):
    PRIORS[fam] = {}
    for k in DET:
        med = d.groupby("run")[k].median().dropna()
        wit = d.groupby("run")[k].agg(rmad).dropna()
        if len(med):
            PRIORS[fam][k] = {"median": float(med.median()), "within_car": float(wit.median())}

RUNS = {r: d for r, d in noisy.groupby("run")}
META = noisy.groupby("run").agg(fault=("fault", "first"), split=("split", "first"),
                                family=("family", "first"), km=("km", "max"))

def evaluate(s, runs=None, which=("tune",), extra=None):
    # Run the detector on every run of the chosen split(s). Returns (detections, false alarms).
    det, clean_tables, clean_km = [], [], 0.0
    for r, m in META.iterrows():
        if m.split not in which or (runs is not None and r not in runs):
            continue
        lv = run_car(RUNS[r], DET, PRIORS.get(m.family), s)
        if extra is not None:
            lv = extra(r, lv)
        if m.fault == "clean":
            clean_tables.append(lv); clean_km += m.km
        else:
            t = truth.loc[r].to_dict()
            for at, name in ((RANK["watch"], "watch"), (RANK["service_soon"], "service_soon")):
                rel = RELEVANT[m.fault] + ["isolation_forest"]
                det.append({"run": r, "fault": m.fault, "family": m.family, "at": name}
                           | score_fault(lv, t, at, only=rel)
                           | {"detected_any": score_fault(lv, t, at)["detected"]})
    return pd.DataFrame(det), false_alarms(clean_tables, clean_km)

t0 = time.time()
d0, f0 = evaluate(Settings())
print(f"default settings, tuning split ({time.time() - t0:.0f} s):", {k: round(v, 3) for k, v in f0.items()})
print(d0[d0["at"] == "watch"].groupby("fault").detected.mean().round(2))
""")

# =====================================================================================
md(r"""
## 3. Tuning (tuning cars only)

A small grid over the main thresholds. A setting qualifies if, on the **tuning** clean cars:
- false "Service soon" ≤ 0.5 per 1,000 km (the PRD target);
- false "Watch" ≤ 2 per 1,000 km (SEED H11: Watch is informational, but shouldn't nag).

Among those, pick the highest detection rate, then the longest median lead before the
pending code. Detection here means: Watch or above, before the confirmed code, raised by an
indicator that can physically see the fault (`RELEVANT`), on all 9 faults.

Alerts are counted **per indicator** (the unit Phase 6 alerts on). On the first run, scoring
on the car's combined level let an already-open false alarm on one indicator hide a real
fault on another: every weak-battery run scored 0 % that way, although the battery
indicators did raise it.
""")

code(r"""
# The first run's grid (z_watch 3.5-4.5, z_ss 6-8, cusum_k 0.5-1.0, cusum_watch 8-14,
# ewma_ss 4-6) tied on detection and used only ~0.25 of the Watch budget, so this grid
# explores the sensitive side.
GRID = dict(z_watch=[3.0, 3.5], cusum_k=[0.25, 0.5], cusum_watch=[5.0, 8.0],
            ewma_watch=[2.0, 2.5])
rows = []
t0 = time.time()
for combo in itertools.product(*GRID.values()):
    s = with_(Settings(), **dict(zip(GRID, combo)))
    d, f = evaluate(s)
    w = d[(d["at"] == "watch") & d.fault.isin(ALL_FAULTS)]
    rows.append(dict(zip(GRID, combo)) | {
        "detect": w.detected.mean(), "lead_km_pending": w.lead_km_pending.median() if "lead_km_pending" in w else np.nan,
        "watch_fa": f["watch_per_1000km"], "ss_fa": f["ss_per_1000km"]})
grid = pd.DataFrame(rows)
print(f"{len(grid)} settings in {time.time() - t0:.0f} s")
ok = grid[(grid.ss_fa <= 0.5) & (grid.watch_fa <= 2.0)]
best = (ok if len(ok) else grid).sort_values(["detect", "lead_km_pending"], ascending=False).iloc[0]
print(grid.sort_values(["detect", "lead_km_pending"], ascending=False).head(8).round(3).to_string(index=False))
print(f"\n{len(ok)} of {len(grid)} settings meet the false-alarm limits on the tuning cars")
CHOSEN = with_(Settings(), **{k: float(best[k]) for k in GRID})
# Wisdom's decision (2026-12-04): a stricter Service-soon rule. On real VED cars the tuned
# settings gave 0.545 false Service soon per 1,000 km (target 0.5); z_ss 9 and ewma_ss 6
# give 0.403. Watch thresholds (and so the gate's detection and lead numbers) are unchanged.
# Found by looking at the real report data, so it's recorded as a decision, not as tuning.
CHOSEN = with_(CHOSEN, z_ss=9.0, ewma_ss=6.0)
print("chosen:", {k: getattr(CHOSEN, k) for k in GRID})
OUT["settings"] = {k: getattr(CHOSEN, k) for k in Settings.__dataclass_fields__}
OUT["tuning"] = {"grid_size": len(grid), "qualifying": int(len(ok)),
                 "tune_detect": float(best.detect), "tune_lead_km_pending": float(best.lead_km_pending),
                 "tune_watch_fa": float(best.watch_fa), "tune_ss_fa": float(best.ss_fa)}
""")

# =====================================================================================
md(r"""
## 4. The report: held-out cars only

Everything below uses only the report split (clean seeds 3–4, fault seed 12): cars the
thresholds never saw.
""")

code(r"""
det, fa = evaluate(CHOSEN, which=("report",))
w = det[det["at"] == "watch"]
ss = det[det["at"] == "service_soon"]
def per_fault(d):
    g = d.groupby("fault")
    t = pd.DataFrame({"runs": g.size(), "detected": g.detected.mean(),
                      "detected_any_alert": g.detected_any.mean(),
                      "lead_km_pending_med": g.lead_km_pending.median() if "lead_km_pending" in d else np.nan,
                      "lead_km_confirmed_med": g.lead_km_confirmed.median() if "lead_km_confirmed" in d else np.nan,
                      "lead_days_pending_med": g.lead_days_pending.median() if "lead_days_pending" in d else np.nan,
                      "days_after_start_med": g.days_after_start.median(),
                      "false_before_start": g.false_before_start.sum()})
    win = (truth.pending_km - truth.start_km).rename("window_km")
    t["window_km_med"] = d.join(win, on="run").groupby("fault").window_km.median()
    t["share_of_window_med"] = (d.join(win, on="run").assign(sh=lambda x: x.lead_km_pending / x.window_km)
                                .groupby("fault").sh.median())
    return t.reindex(ALL_FAULTS)
rep_w, rep_ss = per_fault(w), per_fault(ss)
print("Watch or above:"); print(rep_w.round(2))
print("\nService soon:"); print(rep_ss.round(2))
print("\nclean held-out cars:", {k: round(v, 3) for k, v in fa.items()})
print("\nwhich indicator raised it first:")
print(w[w.detected].groupby(["fault", "by"]).size().rename("n").to_string())
""")

code(r"""
m01 = w[w.fault.isin(ALL_FAULTS)]
lead = m01.lead_km_pending.dropna()
TARGET = {
    "detection_rate": float(m01.detected.mean()),
    "median_lead_km_pending": float(lead.median()) if len(lead) else None,
    "median_lead_km_confirmed": float(m01.lead_km_confirmed.dropna().median()) if m01.lead_km_confirmed.notna().any() else None,
    "with_a_pending_code": int(m01.lead_km_pending.notna().sum()),
    # The most any detector could achieve: alerting the moment each fault began.
    "median_window_km": float((truth.pending_km - truth.start_km)[truth.index.isin(m01.run)].dropna().median()),
    "median_share_of_window": float((m01.lead_km_pending / m01.run.map(truth.pending_km - truth.start_km)).dropna().median()),
    "false_ss_per_1000km": fa["ss_per_1000km"], "false_watch_per_1000km": fa["watch_per_1000km"],
    "clean_km": fa["km"],
}
print(TARGET)
""")

# =====================================================================================
md(r"""
## 5. Against a trivial baseline, and with an Isolation Forest

**Trivial baseline:** a fixed threshold per indicator and engine family. Any trip outside
the tuning clean cars' 0.5–99.5 % range raises Watch, with no per-car baseline, no drift
detector and no hysteresis. If the detector can't beat this, it isn't earning its keep.

**Isolation Forest (Q2):** it's trained on the tuning clean cars' per-trip vectors of
z-scores, and flags a trip as unusual above the 99.5th percentile of their scores. Two
unusual trips in three raise Watch, and it can never raise more (PRD 5). It's promoted
only if, on the held-out cars, it adds detections or lead time within the Watch
false-alarm limit.
""")

code(r"""
# Trivial baseline
lim = {}
for fam, d in tune_clean.groupby("family"):
    lim[fam] = {k: (np.nanpercentile(d[k], 0.5), np.nanpercentile(d[k], 99.5)) for k in DET if d[k].notna().sum() > 20}

def trivial_levels(r):
    car, fam = RUNS[r].sort_values("trip"), META.loc[r, "family"]
    out = pd.DataFrame(index=car.trip.to_numpy())
    flag = np.zeros(len(car), bool)
    for k, (lo, hi) in lim.get(fam, {}).items():
        x = car[k].to_numpy()
        sp = SPECS[k].direction
        bad = (x < lo) if sp == "down" else (x > hi) if sp == "up" else ((x < lo) | (x > hi))
        flag |= np.where(np.isfinite(x), bad, False)
    out["level"] = np.where(flag, RANK["watch"], RANK["normal"])
    out["by"] = "threshold"
    return out.join(car.set_index("trip")[["day", "km"]])

tdet, tclean, tkm = [], [], 0.0
for r, m in META[META.split == "report"].iterrows():
    lv = trivial_levels(r)
    if m.fault == "clean":
        tclean.append(lv); tkm += m.km
    else:
        tdet.append({"fault": m.fault} | score_fault(lv, truth.loc[r].to_dict(), RANK["watch"]))
tdet = pd.DataFrame(tdet); tfa = false_alarms(tclean, tkm)
tm = tdet[tdet.fault.isin(ALL_FAULTS)]
TRIVIAL = {"detection_rate": float(tm.detected.mean()),
           "median_lead_km_pending": float(tm.lead_km_pending.median()) if tm.lead_km_pending.notna().any() else None,
           "false_watch_per_1000km": tfa["watch_per_1000km"]}
print("trivial baseline:", TRIVIAL)
""")

code(r"""
from sklearn.ensemble import IsolationForest

def zmatrix(r, s):
    lv = run_car(RUNS[r], DET, PRIORS.get(META.loc[r, "family"]), s)
    z = lv.attrs["z"].reindex(columns=DET)
    return z.ffill().fillna(0.0).clip(-20, 20), lv

Xs = [zmatrix(r, CHOSEN)[0] for r in META[(META.fault == "clean") & (META.split == "tune")].index]
X = pd.concat(Xs).to_numpy()
iso = IsolationForest(n_estimators=300, random_state=0).fit(X)
thr = np.percentile(-iso.score_samples(X), 99.5)

def with_iso(r, lv):
    z, _ = zmatrix(r, CHOSEN)
    unusual = (-iso.score_samples(z.to_numpy()) > thr).astype(int)
    roll = pd.Series(unusual, index=z.index).rolling(3, min_periods=1).sum()
    iso_level = np.where(roll >= 2, RANK["watch"], RANK["normal"])
    per = lv.attrs["levels"].copy()
    per["isolation_forest"] = pd.Series(iso_level, index=z.index).reindex(per.index).fillna(0)
    lv = lv.copy()
    lv["level"] = np.maximum(lv.level.to_numpy(), per["isolation_forest"].to_numpy())
    lv.attrs["levels"] = per
    lv.attrs["z"] = z
    return lv

idet, ifa = evaluate(CHOSEN, which=("report",), extra=with_iso)
iw = idet[(idet["at"] == "watch") & idet.fault.isin(ALL_FAULTS)]
ISO = {"detection_rate": float(iw.detected.mean()),
       "median_lead_km_pending": float(iw.lead_km_pending.median()) if iw.lead_km_pending.notna().any() else None,
       "false_watch_per_1000km": ifa["watch_per_1000km"], "false_ss_per_1000km": ifa["ss_per_1000km"],
       "faults_first_by_iso": int((iw["by"] == "isolation_forest").sum()) if "by" in iw else 0}
gain = (ISO["detection_rate"] > TARGET["detection_rate"] + 1e-9
        or (ISO["median_lead_km_pending"] or 0) >= (TARGET["median_lead_km_pending"] or 0) + 100)
PROMOTE_ISO = bool(gain and ISO["false_watch_per_1000km"] <= 2.0)
print("detector + Isolation Forest:", ISO)
print("promote Isolation Forest:", PROMOTE_ISO)
""")

# =====================================================================================
md(r"""
## 6. Real traces: VED cars with injected faults

The simulator can't tell us how real noise affects detection. VED can, for the two faults
its signals see. Cars with ≥ 30 qualifying trips are used, in time order:
- **clean:** false alarms per 1,000 km on the real series, with VED's priors;
- **injected** (from the 13th trip, ramping linearly to the last trip):
  - **vacuum leak:** idle trim +25 %, cruise trim +8 %, LTFT +15 %;
  - **dirty MAF:** idle airflow −22 %, cruise trim +12 %, idle trim +6 %.

  These are indicator-level effects taken from the simulator's fault physics (notebook 03,
  SEED). The "code" point is where the injected shift reaches 60 % (leak) or 80 % (MAF) of
  its end value, standing in for where the ECU would set P0171 / P0101.

This is an approximation, adding a ramp to real indicator series rather than to raw
signals. Its value is the **real noise**, not the fault physics.
""")

code(r"""
ved = pd.read_parquet(INTERIM / "phase5_ved_indicators.parquet")
stats = pd.read_parquet(INTERIM / "ved_trip_stats.parquet")[["veh", "trip", "start_day", "dist_km"]]
ved = ved.merge(stats, left_on=["car", "trip"], right_on=["veh", "trip"], how="left").dropna(subset=["start_day"])
ved = ved.sort_values(["car", "start_day"])
vpri = step1["priors"]
VDET = [k for k in ["trim_idle_b1", "trim_cruise_b1", "ltft_b1", "maf_idle_norm", "idle_rpm_std"] if k in ved]

def ved_levels(d, s):
    d = d.reset_index(drop=True).assign(trip=lambda x: np.arange(1, len(x) + 1),
                                        day=lambda x: x.start_day, km=lambda x: x.dist_km.cumsum())
    pri = {k: v for k, v in vpri.get(d.family.iloc[0], {}).items() if v.get("source") == "ved"}
    return run_car(d, VDET, pri, s), d

long = ved.groupby("car").trim_idle_b1.apply(lambda s: s.notna().sum())
cars = long[long >= 30].index
clean_tbl, clean_km = [], 0.0
for c in ved.car.unique():
    lv, d = ved_levels(ved[ved.car == c], CHOSEN)
    clean_tbl.append(lv); clean_km += float(d.dist_km.sum())
VFA = false_alarms(clean_tbl, clean_km)
print(f"VED clean: {ved.car.nunique()} cars, {clean_km:,.0f} km:", {k: round(v, 3) for k, v in VFA.items()})

EFFECT = {"vacuum_leak": ({"trim_idle_b1": 25.0, "trim_cruise_b1": 8.0, "ltft_b1": 15.0}, {}, 0.6),
          "dirty_maf": ({"trim_cruise_b1": 12.0, "trim_idle_b1": 6.0}, {"maf_idle_norm": -0.22}, 0.8)}
vrows = []
for c in cars:
    base = ved[ved.car == c].reset_index(drop=True)
    for name, (add, mul, code_at) in EFFECT.items():
        d = base.copy()
        n, start = len(d), 12
        sev = np.clip((np.arange(n) - start) / max(n - 1 - start, 1), 0, 1)
        for k, a in add.items():
            d[k] = d[k] + a * sev
        for k, m in mul.items():
            d[k] = d[k] * (1 + m * sev)
        lv, dd = ved_levels(d, CHOSEN)
        code_i = int(np.argmax(sev >= code_at)) + 1
        t = {"start_trip": start + 1, "start_day": float(dd.day.iloc[start]),
             "pending_km": float(dd.km.iloc[code_i - 1]), "pending_day": float(dd.day.iloc[code_i - 1]),
             "confirmed_trip": code_i, "confirmed_km": float(dd.km.iloc[code_i - 1]),
             "confirmed_day": float(dd.day.iloc[code_i - 1])}
        vrows.append({"car": c, "fault": name, "trips": n} | score_fault(lv, t, RANK["watch"]))
vdet = pd.DataFrame(vrows)
VED_RES = vdet.groupby("fault").agg(cars=("car", "size"), detected=("detected", "mean"),
                                    lead_km_med=("lead_km_pending", "median"),
                                    false_before_start=("false_before_start", "sum"))
print(VED_RES.round(2))
""")

# =====================================================================================
md(r"""
## 7. The gate

**Context for the lead-time target.** Lead time can't exceed the window between when a fault
starts and when its code goes pending. `median_window_km` is the median of that window over
the faults that set a code: what a perfect detector, alerting the instant each fault began,
would score. `median_share_of_window` is how much of it the detector actually used.
""")

code(r"""
gate = [
    ("detect ≥ 70 % of injected gradual faults (all 9 faults, held-out)",
     TARGET["detection_rate"] >= 0.70, f"{TARGET['detection_rate']:.0%}"),
    ("median lead ≥ 500 km before the pending code",
     (TARGET["median_lead_km_pending"] or 0) >= 500,
     f"{TARGET['median_lead_km_pending']:.0f} km over {TARGET['with_a_pending_code']} detected faults that set a code; "
     f"a perfect detector would get {TARGET['median_window_km']:.0f} km (median window); "
     f"share of window used {TARGET['median_share_of_window']:.0%}"
     if TARGET["median_lead_km_pending"] is not None else "no detected fault set a code"),
    ("≤ 0.5 false Service soon per 1,000 km (clean, held-out)",
     TARGET["false_ss_per_1000km"] <= 0.5, f"{TARGET['false_ss_per_1000km']:.2f} over {TARGET['clean_km']:,.0f} km"),
]
g = pd.DataFrame(gate, columns=["target", "pass", "result"])
print(g.to_string(index=False))
print(f"\nGATE: {'PASSED' if g['pass'].all() else 'FAILED'} ({g['pass'].sum()} of {len(g)})")
print("\nfor context, on real VED noise:", VED_RES.to_dict("index"), "| VED clean:", {k: round(v, 3) for k, v in VFA.items()})

def clean(o):
    if isinstance(o, dict): return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)): return None if not np.isfinite(o) else round(float(o), 4)
    if isinstance(o, (np.integer,)): return int(o)
    if isinstance(o, np.bool_): return bool(o)
    return o
OUT |= {"target": TARGET, "trivial_baseline": TRIVIAL, "isolation_forest": ISO | {"promote": PROMOTE_ISO},
        "per_fault_watch": rep_w.reset_index().to_dict("records"),
        "per_fault_service_soon": rep_ss.reset_index().to_dict("records"),
        "false_alarms_clean": fa, "ved_clean": VFA, "ved_injected": VED_RES.reset_index().to_dict("records"),
        "gate": {"passed": bool(g["pass"].all()), "checks": g.to_dict("records")}}
(REPO / "ml/reports/phase5_detection.yaml").write_text(
    "# Phase 5 step 2 (notebook 04). SEED - validate: settings, noise targets and injected effects.\n"
    + yaml.safe_dump(clean(OUT), sort_keys=False, width=100, allow_unicode=True), encoding="utf-8")
print("wrote ml/reports/phase5_detection.yaml")
""")

nb = nbf.v4.new_notebook()
nb.cells = [nbf.v4.new_markdown_cell(s) if k == "md" else nbf.v4.new_code_cell(s) for k, s in CELLS]
nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
out = Path(__file__).with_name("04_detection_eval.ipynb")
nbf.write(nb, out)
print(f"wrote {out}")
