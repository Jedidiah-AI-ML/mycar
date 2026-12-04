"""Mode 06 for the notebooks: the same logic as backend/app/services/health/mode06.py, reading
the same config file (one source of truth for the scaling table).

Scale the ECU's own self-test results, and work out the margin to the limit
(PRD 5; Phase 5 step 3).

A Mode 06 result is a raw value plus the ECU's pass limits (min, max), in units given by
its unit-and-scaling ID (UASID). What matters for health is the **margin**: how far the value
sits from failing, as a share of the limit. It shrinks as a part wears.
- upper limit only (e.g. misfire counts): (max - value) / max
- lower limit only:                      (value - min) / |min|
- both:                                  the nearer side, against half the range
1 = comfortably healthy, 0 = at the limit, negative = failing. A limit at the type's own
extreme (0 or 65535 unsigned, -32768 or 32767 signed) means "no limit on that side".

v1 scales CAN vehicles only (PRD 5); others keep the raw values.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[2] / "backend" / "app" / "config" / "health" / "mode06.yaml"


@lru_cache
def config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Scaled:
    value: float
    min: float
    max: float
    unit: str
    margin: float | None  # None: no limit on either side


def is_can(protocol: str | None) -> bool:
    return bool(protocol) and ("15765" in protocol or "CAN" in protocol.upper())


def _signed(uasid: int) -> bool:
    return uasid >= 0x80


def _to_int16(raw: int) -> int:
    return raw - 65536 if raw > 32767 else raw


def margin(value: float, lo: float | None, hi: float | None) -> float | None:
    """Margin to the limit(s); `None` for a side with no limit."""
    if lo is not None and hi is not None:
        half = (hi - lo) / 2
        return min(value - lo, hi - value) / half if half > 0 else None
    if hi is not None:
        return (hi - value) / abs(hi) if hi != 0 else None
    if lo is not None:
        return (value - lo) / abs(lo) if lo != 0 else None
    return None


def scale(uasid: int, value: int, lo: int, hi: int) -> Scaled | None:
    """Scaled value and limits, and the margin. `None` if the UASID isn't known."""
    spec = config()["uasids"].get(uasid)
    if spec is None:
        return None
    signed = _signed(uasid)
    if signed:
        value, lo, hi = _to_int16(value), _to_int16(lo), _to_int16(hi)
    type_lo, type_hi = (-32768, 32767) if signed else (0, 65535)
    k, off = float(spec["scale"]), float(spec.get("offset", 0.0))

    def conv(raw: int) -> float:
        return raw * k + off

    v = conv(value)
    s_lo = None if lo <= type_lo else conv(lo)
    s_hi = None if hi >= type_hi else conv(hi)
    return Scaled(v, conv(lo), conv(hi), spec.get("unit", ""), margin(v, s_lo, s_hi))


def names(mid: int, tid: int) -> tuple[str, str, str | None]:
    """(monitor name, test name, indicator it feeds)."""
    cfg = config()
    cyl = cfg["misfire_cylinders"]
    if cyl["first_mid"] <= mid <= cyl["last_mid"]:
        n = mid - cyl["first_mid"] + 1
        mon, ind = f"Misfire, cylinder {n}", cyl["indicator"]
    else:
        m = cfg["monitors"].get(mid, {})
        mon, ind = m.get("name", f"Unknown monitor 0x{mid:02X}"), m.get("indicator")
    test = cfg["tests"].get(tid) or (
        f"Manufacturer test 0x{tid:02X}" if tid >= 0x80 else f"Unknown test 0x{tid:02X}"
    )
    return mon, test, ind


def indicator_values(results) -> dict[str, float]:
    """One trip's Mode 06 results -> indicator values: the smallest margin per indicator
    (e.g. the worst cylinder for misfire). `results`: (mid, tid, uasid, value, min, max)."""
    out: dict[str, float] = {}
    for mid, tid, uasid, value, lo, hi in results:
        _, _, ind = names(mid, tid)
        s = scale(uasid, value, lo, hi)
        if ind is None or s is None or s.margin is None:
            continue
        out[ind] = min(out.get(ind, s.margin), s.margin)
    return out
