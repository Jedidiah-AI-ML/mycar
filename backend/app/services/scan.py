"""Quick Health Scan (PRD 6.5): an on-demand scan the owner starts from the web app.

The device protocol already carries a `health_scan` command (Phase 2): it rides on the
device's next upload acknowledgement, and the device answers with a fresh readiness
snapshot and fault-code lists, then a `cmd_result`. So the scan's report is built, when
it's read, from data the pipeline already stores (computed on read, like ADR-011):

- fault codes: open stored / pending / permanent codes, with their meaning;
- readiness monitors and the MIL, from the newest readiness snapshot;
- "codes recently cleared": distance since codes were cleared (the used-car check);
- battery and charging: the newest battery voltage and the per-trip battery indicators;
- Mode 06: how many on-board tests ran, how many are failing, and the closest to its limit.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.models import (
    DeviceCommand,
    DeviceCommandStatus,
    DtcEvent,
    Mode06Result,
    Trip,
)
from app.services import live
from app.services.alerts.rules import config as alert_rules
from app.services.dtc import definitions as dd


def status_of(cmd: DeviceCommand) -> str:
    if (
        cmd.status == DeviceCommandStatus.failed
        and (cmd.result or {}).get("status") == "unsupported"
    ):
        return "unsupported"
    return str(cmd.status)


async def _readiness(session, vehicle_id: uuid.UUID) -> dict | None:
    rows = (await session.scalars(
        select(Trip.events).where(Trip.vehicle_id == vehicle_id)
        .order_by(Trip.started_at.desc().nulls_last()).limit(10))).all()  # fmt: skip
    for events in rows:
        snaps = [e for e in (events or []) if e.get("type") == "readiness"]
        if snaps:
            r = max(snaps, key=lambda e: e.get("ts", 0))
            mons = r.get("monitors", {})
            ts = datetime.fromtimestamp(r["ts"] / 1000, UTC) if r.get("ts") else None
            todo = sorted(m for m, s in mons.items() if s == "incomplete")
            return {"mil": bool(r.get("mil")), "as_of": ts, "monitors": mons, "incomplete": todo}
    return None


async def _codes(session, vehicle_id) -> dict[str, list[dict]]:
    rows = (await session.scalars(select(DtcEvent).where(
        DtcEvent.vehicle_id == vehicle_id, DtcEvent.cleared_at.is_(None))
        .order_by(DtcEvent.code))).all()  # fmt: skip
    out: dict[str, list[dict]] = {"stored": [], "pending": [], "permanent": []}
    for e in rows:
        d = dd.get(e.code)
        out.setdefault(str(e.status), []).append(
            {"code": e.code, "meaning": d.desc if d else None, "first_seen": e.first_seen}
        )
    return out


async def _mode06(session, vehicle_id) -> dict:
    latest = (select(Mode06Result.mid, Mode06Result.tid, func.max(Mode06Result.ts).label("ts"))
              .where(Mode06Result.vehicle_id == vehicle_id)
              .group_by(Mode06Result.mid, Mode06Result.tid).subquery())  # fmt: skip
    rows = (await session.execute(
        select(Mode06Result.margin, Mode06Result.ts).join(latest, (
            (Mode06Result.mid == latest.c.mid) & (Mode06Result.tid == latest.c.tid)
            & (Mode06Result.ts == latest.c.ts)))
        .where(Mode06Result.vehicle_id == vehicle_id))).all()  # fmt: skip
    margins = [m for m, _ in rows if m is not None]
    return {"tests": len(rows), "failing": sum(1 for m in margins if m < 0),
            "closest_margin": round(min(margins), 3) if margins else None,
            "as_of": max((ts for _, ts in rows), default=None)}  # fmt: skip


async def report(session, vehicle_id: uuid.UUID) -> dict:
    km = await live.latest_indicator(session, vehicle_id, "km_since_clear")
    below = alert_rules()["rules"]["codes_cleared"]["below_km"]
    batt = await live.latest_values(session, vehicle_id, ["batt_v"], None)
    rest = await live.latest_indicator(session, vehicle_id, "batt_rest_v")
    charge = await live.latest_indicator(session, vehicle_id, "charging_v_idle")
    return {
        "codes": await _codes(session, vehicle_id),
        "readiness": await _readiness(session, vehicle_id),
        "codes_cleared": None if km is None else {
            "km_since_clear": round(km[0], 1), "recently": km[0] < below, "as_of": km[1]},
        "battery": {
            "voltage_now": round(batt["batt_v"][0], 2) if "batt_v" in batt else None,
            "resting_v": round(rest[0], 2) if rest else None,
            "charging_v_idle": round(charge[0], 2) if charge else None,
        },
        "mode06": await _mode06(session, vehicle_id),
    }  # fmt: skip
