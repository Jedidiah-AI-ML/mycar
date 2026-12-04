from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

Level = Literal["normal", "watch", "service_soon"]
# learning: no prior and too few values to score yet; low: burn-in (prior blended in);
# normal: the car's own baseline
Confidence = Literal["learning", "low", "normal"]


class IndicatorOut(BaseModel):
    indicator: str
    name: str
    system: str
    unit: str
    status: Literal["ok", "not_enough_data"]
    level: Level | None = None
    confidence: Confidence | None = None
    value: float | None = None  # the latest trip's value
    typical: float | None = None  # this car's baseline centre
    spread: float | None = None  # its trip-to-trip spread (robust)
    z: float | None = None  # how unusual the latest value is; positive = the bad direction
    n_values: int = 0
    last_trip_id: UUID | None = None


class StressOut(BaseModel):
    indicator: str
    name: str
    unit: str
    value: float
    trip_id: UUID


class AnomalyOut(BaseModel):
    id: int
    indicator: str
    name: str
    kind: Literal["level", "drift"]
    state: Literal["watch", "service_soon", "cleared"]
    peak_level: Literal["watch", "service_soon"]
    opened_at: datetime
    cleared_at: datetime | None
    peak_z: float | None


class HealthOut(BaseModel):
    overall: Level  # the worst current level
    indicators: list[IndicatorOut]
    driving: list[StressOut]  # shown, never alarmed on
    anomalies: list[AnomalyOut]  # open
    recently_cleared: list[AnomalyOut]  # cleared in the last 30 days


class PointOut(BaseModel):
    trip_id: UUID
    started_at: datetime
    value: float
    typical: float | None
    spread: float | None
    z: float | None
    level: Level
    confidence: Confidence


class IndicatorHistoryOut(BaseModel):
    indicator: str
    name: str
    system: str
    unit: str
    points: list[PointOut]  # oldest first
