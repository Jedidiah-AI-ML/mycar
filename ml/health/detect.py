"""Per-car, per-indicator anomaly detection (Phase 5, Layer 3). Plain functions: notebook 04
tunes and evaluates them, and the backend promotes the same code (step 4).

For one car and one indicator, the trips' values arrive in order. For each value:
1. **Baseline:** centre and scale.
   - **Burn-in** (the first `burn_n` values or `burn_days` days): a blend of the car's own
     median and the engine family's prior, scaled by the prior's typical trip-to-trip
     noise. Alerts are capped at Watch here (lower confidence, PRD 5).
   - **After burn-in:** the median and MAD (x 1.4826) of the last `window` accepted values,
     never below the indicator's `floor`. Values are accepted only while the indicator is
     normal and |z| < `z_accept`, so a developing fault isn't learnt as normal.
2. **Scores:** a robust z-score, plus two drift detectors on z (EWMA and CUSUM) for slow trends.
3. **Raw level** for this trip: normal / watch / service_soon, from the z-score, EWMA and CUSUM.
4. **Hysteresis:**
   - **Raise:** a level is raised only once it has been seen on `raise_n` of the last `raise_of` trips.
   - **Clear:** it clears after `clear_m` normal trips in a row; then the drift detectors reset.

Every number in `SETTINGS` and `SPECS` is a SEED (Phase 5 plan H4-H6), tuned in notebook 04.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace

import numpy as np

MAD_K = 1.4826
LEVELS = ("normal", "watch", "service_soon")


@dataclass(frozen=True)
class Settings:
    burn_n: int = 10  # H4
    burn_days: float = 14.0  # H4
    prior_k: float = 5.0  # the prior counts as this many trips while blending
    window: int = 60
    z_accept: float = 3.0
    z_watch: float = 4.0  # H5
    z_ss: float = 7.0  # H5
    ewma_lambda: float = 0.2  # H5
    ewma_watch: float = 2.5  # EWMA of z, in z units
    ewma_ss: float = 4.5
    cusum_k: float = 0.75  # H5: allowance per trip, in z units
    cusum_watch: float = 10.0
    cusum_ss: float = 25.0
    raise_n: int = 2  # H6
    raise_of: int = 3  # H6
    clear_m: int = 5  # H6


@dataclass(frozen=True)
class Spec:
    """How one indicator is scored."""

    direction: str  # up / down / both: which way is bad
    floor: float  # the smallest scale allowed (sensor resolution, or real noise)
    detect: bool = True  # False: shown, never alarmed on (e.g. driving stress)


SPECS: dict[str, Spec] = {
    "batt_rest_v": Spec("down", 0.03),
    "batt_crank_min_v": Spec("down", 0.08),
    "charging_v_idle": Spec("both", 0.03),
    "warmup_s": Spec("up", 40.0),
    "coolant_10min_c": Spec("down", 1.5),
    "coolant_idle_peak_c": Spec("up", 1.5),
    "overheat_s": Spec("up", 10.0),
    "trim_idle_b1": Spec("both", 0.8),
    "trim_idle_b2": Spec("both", 0.8),
    "trim_cruise_b1": Spec("both", 0.8),
    "trim_cruise_b2": Spec("both", 0.8),
    "ltft_b1": Spec("both", 0.8),
    "maf_idle_norm": Spec("both", 0.02),
    "maf_vs_map": Spec("both", 0.01),
    "idle_rpm_std": Spec("up", 1.0),
    "km_since_clear": Spec("down", 1.0, detect=False),  # a rule in Phase 6, not a z-score
    "high_rpm_share": Spec("up", 0.01, detect=False),  # driving stress: wear, not a fault
    # Mode 06 margins (step 3): bad = shrinking. The floor stands for unknown real noise.
    "m06_o2_b1s1": Spec("down", 0.05),
    "m06_o2_b2s1": Spec("down", 0.05),
    "m06_cat_b1": Spec("down", 0.05),
    "m06_cat_b2": Spec("down", 0.05),
    "m06_misfire": Spec("down", 0.02),
}


@dataclass
class Step:
    """What the detector saw and decided for one value."""

    x: float
    center: float
    scale: float
    source: str  # prior / blended / own / none
    z: float  # signed so that positive = the bad direction (for "both": |z| is used)
    ewma: float
    cusum: float
    raw: str
    level: str


@dataclass
class State:
    own: deque = field(default_factory=deque)
    n_seen: int = 0
    first_day: float | None = None
    ewma: float = 0.0
    cus_hi: float = 0.0
    cus_lo: float = 0.0
    recent: deque = field(default_factory=deque)
    level: str = "normal"
    normal_run: int = 0


def _rank(level: str) -> int:
    return LEVELS.index(level)


def _baseline(st: State, s: Settings, spec: Spec, prior: dict | None, day: float):
    own = np.fromiter(st.own, float)
    burning = len(own) < s.burn_n or (st.first_day is not None and day - st.first_day < s.burn_days)
    if burning:
        if prior is None:
            if len(own) < s.burn_n:
                return None, None, "none", True
            c = float(np.median(own))
            return c, max(MAD_K * float(np.median(np.abs(own - c))), spec.floor), "own", True
        w = len(own) / (len(own) + s.prior_k)
        c = w * float(np.median(own)) + (1 - w) * prior["median"] if len(own) else prior["median"]
        scale = max(prior.get("within_car") or 0.0, spec.floor)
        return c, scale, ("blended" if len(own) else "prior"), True
    c = float(np.median(own))
    return c, max(MAD_K * float(np.median(np.abs(own - c))), spec.floor), "own", False


def _signed(z: float, direction: str) -> float:
    return -z if direction == "down" else (abs(z) if direction == "both" else z)


def step(st: State, x: float, day: float, s: Settings, spec: Spec, prior: dict | None) -> Step:
    """Score one new value and update the state."""
    if st.first_day is None:
        st.first_day = day
    center, scale, source, burning = _baseline(st, s, spec, prior, day)
    if center is None:  # no prior and not enough own values yet: just learn
        st.own.append(x)
        return Step(x, np.nan, np.nan, "none", np.nan, 0.0, 0.0, "normal", "normal")
    z_raw = (x - center) / scale
    z = _signed(z_raw, spec.direction)
    if spec.direction == "both":
        # Average the signed z (|z| averages ~0.8 even when healthy), then take its size;
        # two one-sided CUSUMs, one per direction.
        st.ewma = s.ewma_lambda * z_raw + (1 - s.ewma_lambda) * st.ewma
        st.cus_hi = max(0.0, st.cus_hi + z_raw - s.cusum_k)
        st.cus_lo = max(0.0, st.cus_lo - z_raw - s.cusum_k)
        cus, ewma = max(st.cus_hi, st.cus_lo), abs(st.ewma)
    else:
        st.ewma = s.ewma_lambda * z + (1 - s.ewma_lambda) * st.ewma
        st.cus_hi = max(0.0, st.cus_hi + z - s.cusum_k)
        cus, ewma = st.cus_hi, st.ewma

    if z >= s.z_ss or ewma >= s.ewma_ss or cus >= s.cusum_ss:
        raw = "service_soon"
    elif z >= s.z_watch or ewma >= s.ewma_watch or cus >= s.cusum_watch:
        raw = "watch"
    else:
        raw = "normal"
    if burning and raw == "service_soon":
        raw = "watch"  # lower confidence during burn-in

    # Hysteresis.
    st.recent.append(raw)
    while len(st.recent) > s.raise_of:
        st.recent.popleft()
    for lvl in ("service_soon", "watch"):
        hits = sum(_rank(r) >= _rank(lvl) for r in st.recent)
        if hits >= s.raise_n and _rank(lvl) > _rank(st.level):
            st.level = lvl
            break
    st.normal_run = st.normal_run + 1 if raw == "normal" else 0
    if st.level != "normal" and st.normal_run >= s.clear_m:
        st.level, st.ewma, st.cus_hi, st.cus_lo = "normal", 0.0, 0.0, 0.0
    if st.level != "normal":
        # While an anomaly is open, CUSUM is held at zero: it finds a drift, it doesn't
        # judge whether one persists (the z-score and EWMA do). Left running, it would
        # pile up and take dozens of healthy trips to drain after a repair.
        st.cus_hi = st.cus_lo = 0.0

    # Learn only from values that look healthy.
    if st.level == "normal" and abs(z_raw) < s.z_accept:
        st.own.append(x)
        while len(st.own) > s.window:
            st.own.popleft()
    st.n_seen += 1
    return Step(x, center, scale, source, z, ewma, cus, raw, st.level)


def run(values, days, spec: Spec, prior: dict | None = None, s: Settings | None = None) -> list[Step]:
    """Score a whole series (one car, one indicator) in trip order."""
    s, st = s or Settings(), State()
    return [step(st, float(x), float(d), s, spec, prior) for x, d in zip(values, days)]


def with_(s: Settings, **kw) -> Settings:
    return replace(s, **kw)
