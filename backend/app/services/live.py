"""Live status and the plain-word status tiles (Phase 7, PRD 6.6).

- **Live:** the latest reading of a few signals inside a short window. "Driving now" means a
  reading arrived in that window. The web app polls only while driving (ADR-008: the
  database must be able to sleep).
- **Tiles:** "Engine temperature: Normal", "Battery: Low", ... Each combines a threshold on
  its latest value (`config/web/tiles.yaml`, SEED W1) with any open alert on its indicators,
  so a tile never says "Normal" while one of its alerts is open.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import select, text

from app.gateway.signals import catalogue
from app.models import Alert, DtcEvent, Trip, TripIndicator
from app.models.alerts import TIERS

CONFIG = Path(__file__).resolve().parents[1] / "config" / "web" / "tiles.yaml"
STATES = ("unknown", "ok", "watch", "bad")  # tile states, least to most urgent
WATCH_WORD = "Keep an eye on it"


@lru_cache
def config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


@dataclass
class Tile:
    key: str
    label: str
    state: str  # unknown / ok / watch / bad
    word: str
    value: float | None = None
    unit: str | None = None
    as_of: datetime | None = None
    alert_id: int | None = None
    alert_severity: str | None = None
    detail: str | None = None


@dataclass
class Live:
    driving: bool
    as_of: datetime | None
    poll_after_s: int | None
    values: dict[str, dict] = field(default_factory=dict)


async def latest_values(session, vehicle_id: uuid.UUID, names: list[str], since: datetime | None):
    """name -> (value, ts): the newest reading of each signal (optionally after `since`)."""
    by_name = catalogue().by_name
    ids = {by_name[n].id: n for n in names if n in by_name}
    if not ids:
        return {}
    since_sql = "AND ts > :since" if since is not None else ""
    rows = await session.execute(
        text(f"""
            SELECT DISTINCT ON (signal_id) signal_id, value, ts FROM readings
            WHERE vehicle_id = :vid AND signal_id = ANY(:ids) {since_sql}
            ORDER BY signal_id, ts DESC
        """),  # noqa: S608 - only the fixed `since` clause is formatted in
        {"vid": vehicle_id, "ids": list(ids), "since": since},
    )
    return {ids[sid]: (float(v), ts) for sid, v, ts in rows}


async def live(session, vehicle_id: uuid.UUID, now: datetime | None = None) -> Live:
    c = config()["live"]
    now = now or datetime.now(UTC)
    vals = await latest_values(session, vehicle_id, c["signals"],
                               now - timedelta(seconds=c["window_s"]))  # fmt: skip
    units = catalogue().by_name
    out = {n: {"value": v, "unit": units[n].unit, "ts": ts} for n, (v, ts) in vals.items()}
    as_of = max((ts for _, ts in vals.values()), default=None)
    driving = bool(vals)
    return Live(driving=driving, as_of=as_of, poll_after_s=c["poll_s"] if driving else None,
                values=out)  # fmt: skip


async def latest_indicator(session, vehicle_id, indicator: str):
    row = (await session.execute(
        select(TripIndicator.value, Trip.started_at)
        .join(Trip, Trip.id == TripIndicator.trip_id)
        .where(TripIndicator.vehicle_id == vehicle_id, TripIndicator.indicator == indicator)
        .order_by(Trip.started_at.desc().nulls_last())
        .limit(1))).first()  # fmt: skip
    return (float(row[0]), row[1]) if row else None


def _worst_alert(alerts: list[Alert], rules_subjects: set[tuple[str, str]]) -> Alert | None:
    hits = [a for a in alerts if (a.rule, a.subject) in rules_subjects]
    return max(hits, key=lambda a: TIERS.index(a.severity), default=None)


def _apply_alert(tile: Tile, alert: Alert | None, bad_word: str) -> Tile:
    if alert is None or alert.severity == "info":
        return tile
    tile.alert_id, tile.alert_severity = alert.id, alert.severity
    state = "watch" if alert.severity == "watch" else "bad"
    if STATES.index(state) > STATES.index(tile.state):
        tile.state, tile.word = state, (WATCH_WORD if state == "watch" else bad_word)
    return tile


async def tiles(session, vehicle_id: uuid.UUID) -> list[Tile]:
    cfg = config()["tiles"]
    open_alerts = (await session.scalars(select(Alert).where(
        Alert.vehicle_id == vehicle_id, Alert.state != "resolved"))).all()  # fmt: skip
    units = catalogue().by_name
    out: list[Tile] = []
    for key in ("engine_temp", "battery", "charging"):
        t = cfg[key]
        words = t["words"]
        if "signal" in t:
            got = (await latest_values(session, vehicle_id, [t["signal"]], None)).get(t["signal"])
            unit = units[t["signal"]].unit
        else:
            got = await latest_indicator(session, vehicle_id, t["indicator"])
            unit = "V"
        tile = Tile(key, t["label"], "unknown", "No data yet", unit=unit)
        if got is not None:
            value, as_of = got
            bad = ("above" in t and value >= t["above"]) or ("below" in t and value < t["below"])
            tile.value, tile.as_of = round(value, 2), as_of
            tile.state, tile.word = ("bad", words["bad"]) if bad else ("ok", words["ok"])
        subjects = {("health_anomaly", i) for i in t["indicators"]}
        subjects |= {("critical", k) for k in t["critical"]}
        out.append(_apply_alert(tile, _worst_alert(open_alerts, subjects), words["bad"]))

    codes = (await session.execute(
        select(DtcEvent.status, DtcEvent.code).where(
            DtcEvent.vehicle_id == vehicle_id, DtcEvent.cleared_at.is_(None)))).all()  # fmt: skip
    counts: dict[str, int] = {}
    for status, _code in codes:
        counts[str(status)] = counts.get(str(status), 0) + 1
    any_trip = await session.scalar(select(Trip.id).where(Trip.vehicle_id == vehicle_id).limit(1))
    tile = Tile("fault_codes", cfg["fault_codes"]["label"], "unknown", "No data yet")
    if counts:
        order = ("stored", "permanent", "pending")
        tile.detail = ", ".join(f"{counts[s]} {s}" for s in order if counts.get(s))
        serious = counts.get("stored") or counts.get("permanent")
        tile.state = "bad" if serious else "watch"
        tile.word = tile.detail
    elif any_trip is not None:
        tile.state, tile.word = "ok", "None"
    code_alerts = {("fault_code", c) for _, c in codes}
    out.append(_apply_alert(tile, _worst_alert(open_alerts, code_alerts), tile.word))
    return out
