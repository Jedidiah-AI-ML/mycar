"""Layer 3: health indicators per trip, each car's baseline, and anomalies (Phase 5).

- `trip_indicators`: the values a trip gave (only indicators whose gate passed).
- `baselines`: the latest picture per car and indicator (centre, spread, z, level), for
  the API. Recomputed by replaying the car's history (ADR-014), so never stale.
- `anomalies`: each episode an indicator spent above normal: when it opened, its worst
  level, when it cleared. Phase 6 turns these into alerts.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Double,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

LEVELS = ("normal", "watch", "service_soon")
BASELINE_SOURCES = ("none", "prior", "blended", "own")
ANOMALY_STATES = ("watch", "service_soon", "cleared")
ANOMALY_KINDS = ("level", "drift")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class TripIndicator(Base):
    __tablename__ = "trip_indicators"

    trip_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("trips.id", ondelete="CASCADE"), primary_key=True
    )
    indicator: Mapped[str] = mapped_column(String(32), primary_key=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    value: Mapped[float] = mapped_column(Double)
    n: Mapped[int] = mapped_column(Integer)  # samples (or seconds) the value rests on

    __table_args__ = (Index("ix_trip_indicators_vehicle_indicator", "vehicle_id", "indicator"),)


class Baseline(Base):
    __tablename__ = "baselines"

    vehicle_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True
    )
    indicator: Mapped[str] = mapped_column(String(32), primary_key=True)
    n_values: Mapped[int] = mapped_column(Integer)
    last_value: Mapped[float | None] = mapped_column(Double)
    center: Mapped[float | None] = mapped_column(Double)
    scale: Mapped[float | None] = mapped_column(Double)
    source: Mapped[str] = mapped_column(String(8))  # none / prior / blended / own
    z: Mapped[float | None] = mapped_column(Double)  # positive = the bad direction
    level: Mapped[str] = mapped_column(String(16))
    last_trip_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trips.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint(_in("source", BASELINE_SOURCES), name="source_known"),
        CheckConstraint(_in("level", LEVELS), name="level_known"),
    )


class Anomaly(Base):
    __tablename__ = "anomalies"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    indicator: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))  # level (one trip far off) / drift (EWMA, CUSUM)
    state: Mapped[str] = mapped_column(String(16))  # watch / service_soon / cleared
    peak_level: Mapped[str] = mapped_column(String(16))
    opened_trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"))
    opened_at: Mapped[datetime]
    cleared_at: Mapped[datetime | None]
    peak_z: Mapped[float | None] = mapped_column(Double)
    evidence: Mapped[dict] = mapped_column(JSONB)  # centre, scale, z, EWMA, CUSUM when opened

    __table_args__ = (
        CheckConstraint(_in("state", ANOMALY_STATES), name="state_known"),
        CheckConstraint(_in("kind", ANOMALY_KINDS), name="kind_known"),
        CheckConstraint("peak_level IN ('watch', 'service_soon')", name="peak_level_known"),
        UniqueConstraint("vehicle_id", "indicator", "opened_trip_id", name="uq_anomalies_episode"),
        Index("ix_anomalies_vehicle_state", "vehicle_id", "state"),
    )
