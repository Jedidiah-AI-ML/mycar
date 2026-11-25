"""Evaluation helpers for notebook 04 (and the step 6 gate): noise, running the detector
over a car, and scoring detection, lead time and false alarms."""

from __future__ import annotations

import numpy as np
import pandas as pd

from ml.health.detect import LEVELS, SPECS, Settings, run

RANK = {lvl: i for i, lvl in enumerate(LEVELS)}
MAD_K = 1.4826


def rmad(x) -> float:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return float(MAD_K * np.median(np.abs(x - np.median(x)))) if len(x) else np.nan


def add_noise(df: pd.DataFrame, targets: dict, seed: int = 7) -> pd.DataFrame:
    """Add per-trip noise so each indicator's within-car spread reaches its real target.

    `targets[k] = ("abs", sd)` or `("rel", share_of_median)`. The noise added has
    sd = sqrt(target^2 - simulated^2), so already-noisy indicators aren't over-noised.
    """
    out = df.copy()
    rng = np.random.default_rng(seed)
    for k, (kind, t) in targets.items():
        if k not in out:
            continue
        for run_id, idx in out.groupby("run").groups.items():
            x = out.loc[idx, k]
            ok = x.notna()
            if not ok.any():
                continue
            target = t if kind == "abs" else t * abs(float(np.median(x[ok])))
            sim_sd = rmad(x[ok]) if ok.sum() > 3 else 0.0
            add = float(np.sqrt(max(target**2 - (sim_sd or 0.0) ** 2, 0.0)))
            out.loc[x[ok].index, k] = x[ok] + rng.normal(0.0, add, int(ok.sum()))
    return out


def run_car(car: pd.DataFrame, indicators, priors: dict | None, s: Settings) -> pd.DataFrame:
    """Level per trip per indicator (NaN where the trip gave no value), plus `level`: the
    car's highest level on that trip, and `by`: which indicator set it."""
    car = car.sort_values("trip")
    lv = pd.DataFrame(index=car.trip.to_numpy())
    zs = pd.DataFrame(index=car.trip.to_numpy())
    for k in indicators:
        if k not in car or not SPECS[k].detect:
            continue
        d = car[["trip", "day", k]].dropna()
        if d.empty:
            continue
        steps = run(d[k].to_numpy(), d.day.to_numpy(), SPECS[k], (priors or {}).get(k), s)
        lv.loc[d.trip.to_numpy(), k] = [RANK[x.level] for x in steps]
        zs.loc[d.trip.to_numpy(), k] = [x.z for x in steps]
    # A level holds until the indicator's next value (it can't change between its values).
    lv = lv.ffill().fillna(0)
    out = pd.DataFrame(index=lv.index)
    out["level"] = lv.max(axis=1) if lv.shape[1] else 0
    out["by"] = lv.idxmax(axis=1) if lv.shape[1] else None
    out = out.join(car.set_index("trip")[["day", "km"]])
    out.attrs["z"] = zs  # after the join: pandas drops attrs on join
    out.attrs["levels"] = lv
    return out


def raises(levels: pd.DataFrame, at: int) -> pd.DataFrame:
    """Alerts: each time **an indicator's** level rose to `at` or above (from below), one
    row per (trip, indicator), with `by` = the indicator. Per indicator, because that's
    the unit Phase 6 alerts on: a false alarm already open on one indicator mustn't hide a
    real fault on another (scoring on the car's combined level did exactly that).
    Without per-indicator levels (e.g. the trivial baseline), the car's level is used."""
    per = levels.attrs.get("levels")
    if per is None or per.shape[1] == 0:
        hit = levels.level >= at
        up = hit & ~hit.shift(1, fill_value=False)
        return levels[up]
    hit = per >= at
    up = hit & ~hit.shift(1, fill_value=False)
    rows = [(t, k) for k in up.columns for t in up.index[up[k].to_numpy()]]
    if not rows:
        return levels.iloc[0:0].assign(by=pd.Series(dtype=object))
    idx = [t for t, _ in rows]
    out = levels.loc[idx, ["day", "km"]].copy()
    out["by"] = [k for _, k in rows]
    return out.sort_index(kind="stable")


def score_fault(levels: pd.DataFrame, truth: dict, at: int, only=None) -> dict:
    """Detection of one injected fault: the first alert at or above `at` from the fault's
    start (from the indicators in `only`, if given), and lead times before its pending and
    confirmed DTC."""
    r = raises(levels, at)
    if only is not None and "by" in r:
        r = r[r["by"].isin(list(only))]

    def trip_or_never(v):  # NaN is truthy in Python, so `v or default` isn't enough
        return 10**9 if v is None or (isinstance(v, float) and not np.isfinite(v)) else v

    start = trip_or_never(truth["start_trip"])
    before, after = r[r.index < start], r[r.index >= start]
    deadline = trip_or_never(truth["confirmed_trip"])  # detected = before the confirmed code
    det = after[after.index < deadline]
    out = {"false_before_start": len(before), "detected": not det.empty}
    if det.empty:
        return out | {"detect_trip": None}
    d = det.iloc[0]
    out |= {"detect_trip": int(det.index[0]), "detect_day": float(d.day), "detect_km": float(d.km),
            "by": d.by, "days_after_start": float(d.day - (truth["start_day"] or 0))}  # fmt: skip
    for code in ("pending", "confirmed"):
        if truth.get(f"{code}_km") is not None and np.isfinite(truth[f"{code}_km"]):
            out[f"lead_km_{code}"] = float(truth[f"{code}_km"] - d.km)
            out[f"lead_days_{code}"] = float(truth[f"{code}_day"] - d.day)
    return out


def false_alarms(level_tables: list[pd.DataFrame], km: float) -> dict:
    """Raises on clean cars, per 1,000 km."""
    w = sum(len(raises(t, RANK["watch"])) for t in level_tables)
    ss = sum(len(raises(t, RANK["service_soon"])) for t in level_tables)
    return {"km": km, "watch": w, "service_soon": ss,
            "watch_per_1000km": 1000 * w / km if km else np.nan,
            "ss_per_1000km": 1000 * ss / km if km else np.nan}  # fmt: skip
