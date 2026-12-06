"""The health score: 100 minus fixed points per open alert (Phase 6, decision Q7).

Transparent on purpose: no model, no LLM, the same alerts always give the same score, and
the owner sees every deduction with its reason (`config/alerts/score.yaml`, SEED A6).
"""

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import select

from app.models import Alert
from app.services.dtc import definitions as dd
from app.services.health.names import LEVEL_WORDS, name

CONFIG = Path(__file__).resolve().parents[2] / "config" / "alerts" / "score.yaml"
TIER_WORDS = LEVEL_WORDS | {"info": "Info", "stop_safely": "Stop safely"}


@lru_cache
def config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Deduction:
    alert_id: int
    rule: str
    subject: str
    severity: str
    points: int
    reason: str


@dataclass
class Score:
    score: int
    band: str
    deductions: list[Deduction] = field(default_factory=list)


def label(rule: str, subject: str) -> str:
    """A plain name for what an alert is about."""
    if rule == "health_anomaly":
        return name(subject)
    if rule == "fault_code":
        d = dd.get(subject)
        return f"Fault code {subject}" + (f" ({d.desc.rstrip('.')})" if d else "")
    if rule == "maintenance":
        return f"Service: {subject.replace('_', ' ')}"
    if rule == "critical":
        return f"Stop-safely warning: {subject.replace('_', ' ')}"
    return "Fault codes cleared recently" if rule == "codes_cleared" else subject


def compute(alerts) -> Score:
    """The score for these open alerts (anything with id, rule, subject, severity)."""
    c = config()
    out = []
    for a in sorted(alerts, key=lambda a: (-c["deductions"][a.severity], a.rule, a.subject)):
        pts = c["deductions"][a.severity]
        if pts:
            why = f"{label(a.rule, a.subject)}: {TIER_WORDS[a.severity]}"
            out.append(Deduction(a.id, a.rule, a.subject, a.severity, pts, why))
    total = max(c["floor"], c["start"] - sum(d.points for d in out))
    band = next(b["name"] for b in c["bands"] if total >= b["min"])
    return Score(total, band, out)


async def vehicle_score(session, vehicle_id) -> Score:
    rows = (await session.scalars(select(Alert).where(
        Alert.vehicle_id == vehicle_id, Alert.state != "resolved"))).all()  # fmt: skip
    return compute(rows)
