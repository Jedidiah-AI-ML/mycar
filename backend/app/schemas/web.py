"""Response models for the web app's endpoints (Phase 7)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class LiveValue(BaseModel):
    value: float
    unit: str
    ts: datetime


class TileOut(BaseModel):
    key: str
    label: str
    state: Literal["unknown", "ok", "watch", "bad"]
    word: str
    value: float | None = None
    unit: str | None = None
    as_of: datetime | None = None
    alert_id: int | None = None
    alert_severity: str | None = None
    detail: str | None = None


class TripBrief(BaseModel):
    id: uuid.UUID
    started_at: datetime | None
    ended_at: datetime | None
    status: str
    distance_km: float | None


class DeviceBrief(BaseModel):
    device_id: str
    online: bool
    last_seen_at: datetime | None


class LiveOut(BaseModel):
    driving: bool
    as_of: datetime | None
    poll_after_s: int | None  # the web app polls again after this many seconds; None = stop
    values: dict[str, LiveValue]
    tiles: list[TileOut]
    device: DeviceBrief | None
    latest_trip: TripBrief | None
