"""Sources -> the alerts that *should* be open for a car right now (Phase 6, ADR-016).

Severity comes from these rules and `app/config/alerts/rules.yaml` only, never from the LLM
(PRD principle 2). The lifecycle (`lifecycle.py`) compares this list with what is open.

| Rule | Source | Subject | Tier |
|---|---|---|---|
| health_anomaly | open Phase 5 anomalies | indicator | its level |
| fault_code | active codes (Phase 4) | code | its definition's severity (pending: Watch max*) |
| maintenance | the Phase 3 forecast | service item | overdue / due -> Watch, soon -> Info |
| codes_cleared | the latest trip's distance since codes were cleared | "codes_cleared" | Info |
| critical | device critical packets | kind | Stop safely (fast path, step 2; not built here) |

*A pending code is capped at Watch unless the code itself means stop safely (decision Q3).
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import select

from app.models import Anomaly, DtcEvent, Trip, TripIndicator, Vehicle
from app.models.alerts import TIERS
from app.services.dtc import definitions as dd
from app.services.maintenance_vehicle import forecast_vehicle

CONFIG = Path(__file__).resolve().parents[2] / "config" / "alerts" / "rules.yaml"
STATUS_RANK = {"pending": 0, "stored": 1, "permanent": 2}


@lru_cache
def config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def rank(tier: str) -> int:
    return TIERS.index(tier)


def cap(tier: str, ceiling: str) -> str:
    return tier if rank(tier) <= rank(ceiling) else ceiling


@dataclass(frozen=True)
class Desired:
    rule: str
    subject: str
    severity: str
    source_ref: str | None = None


def fault_code_tier(code: str, status: str) -> str:
    c = config()["rules"]["fault_code"]
    d = dd.get(code)
    tier = d.severity if d else c["unknown_code"]
    if status == "pending" and tier not in c["pending_cap_exempt"]:
        tier = cap(tier, c["pending_cap"])
    return tier


async def health_anomalies(session, vehicle_id) -> list[Desired]:
    levels = config()["rules"]["health_anomaly"]["levels"]
    rows = (await session.scalars(select(Anomaly).where(
        Anomaly.vehicle_id == vehicle_id, Anomaly.state.in_(list(levels))))).all()  # fmt: skip
    return [Desired("health_anomaly", a.indicator, levels[a.state], f"anomaly:{a.id}")
            for a in rows]  # fmt: skip


async def fault_codes(session, vehicle_id) -> list[Desired]:
    rows = (await session.scalars(select(DtcEvent).where(
        DtcEvent.vehicle_id == vehicle_id, DtcEvent.cleared_at.is_(None)))).all()  # fmt: skip
    best: dict[str, DtcEvent] = {}
    for e in rows:  # one alert per code: its most serious status (stored beats pending)
        cur = best.get(e.code)
        if cur is None or STATUS_RANK[e.status.value] > STATUS_RANK[cur.status.value]:
            best[e.code] = e
    return [Desired("fault_code", code, fault_code_tier(code, e.status.value), f"dtc:{e.id}")
            for code, e in sorted(best.items())]  # fmt: skip


async def maintenance(session, vehicle: Vehicle) -> list[Desired]:
    statuses = config()["rules"]["maintenance"]["statuses"]
    fv = await forecast_vehicle(session, vehicle)
    return [Desired("maintenance", f.item, statuses[f.status])
            for f in fv.forecasts if f.status in statuses]  # fmt: skip


async def codes_cleared(session, vehicle_id) -> list[Desired]:
    c = config()["rules"]["codes_cleared"]
    km = await session.scalar(
        select(TripIndicator.value)
        .join(Trip, Trip.id == TripIndicator.trip_id)
        .where(TripIndicator.vehicle_id == vehicle_id, TripIndicator.indicator == "km_since_clear")
        .order_by(Trip.started_at.desc())
        .limit(1)
    )
    if km is not None and km < c["below_km"]:
        return [Desired("codes_cleared", "codes_cleared", c["tier"])]
    return []


async def desired_alerts(session, vehicle: Vehicle) -> list[Desired]:
    """Every alert that should be open for this car now (critical packets excepted)."""
    return [
        *await health_anomalies(session, vehicle.id),
        *await fault_codes(session, vehicle.id),
        *await maintenance(session, vehicle),
        *await codes_cleared(session, vehicle.id),
    ]
