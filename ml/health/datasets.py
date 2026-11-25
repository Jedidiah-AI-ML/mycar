"""Small loaders shared by the Phase 5 notebooks."""

import re
from pathlib import Path

import numpy as np
import pandas as pd

from ml.health.indicators import TripInput, compute

KIT_COLS = {"engine coolant temperature": "coolant", "intake manifold absolute pressure": "map",
            "engine rpm": "rpm", "vehicle speed sensor": "speed", "intake air temperature": "iat",
            "air flow rate from mass flow sensor": "maf", "ambient air temperature": "ambient"}  # fmt: skip


def kit_trip(path: Path) -> dict:
    """One KIT CSV as {signal: (t_s, values)}. Each row updates only one PID (round robin)
    and repeats the rest, so only changed values are kept."""
    df = pd.read_csv(path)
    df.columns = [re.sub(r"\s*\[.*$", "", c).strip().lower() for c in df.columns]
    df = df.rename(columns=KIT_COLS)
    t = pd.to_datetime(df["time"], format="%H:%M:%S.%f", errors="coerce")
    t = (t - t.iloc[0]).dt.total_seconds().to_numpy()
    sig = {}
    for name in KIT_COLS.values():
        if name in df:
            v = pd.to_numeric(df[name], errors="coerce").to_numpy()
            ok = np.isfinite(v) & np.isfinite(t)
            keep = ok & np.r_[True, np.diff(np.where(ok, v, np.nan)) != 0]
            if keep.sum() >= 2:
                sig[name] = (t[keep], v[keep])
    return sig


def kit_indicators(raw_dir: Path, displacement_l: float = 1.4) -> pd.DataFrame:
    rows = []
    for p in sorted((raw_dir / "kit_obd").glob("*.csv")):
        if "Messfehler" in p.name:  # measurement-error file
            continue
        v = compute(TripInput(kit_trip(p), displacement_l=displacement_l))
        rows.append({"file": p.name} | {k: x.value for k, x in v.items()})
    return pd.DataFrame(rows)
