from datetime import datetime, time
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl

from app.schemas.codes import ExplanationOut

Tier = Literal["info", "watch", "service_soon", "stop_safely"]


class AlertOut(BaseModel):
    id: int
    rule: str
    subject: str
    title: str  # plain words, e.g. "Charging voltage at idle"
    severity: Tier
    state: Literal["open", "acknowledged", "resolved"]
    opened_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    resolved_by: str | None
    explanation: ExplanationOut | None = None


class AlertEventOut(BaseModel):
    ts: datetime
    kind: str
    from_severity: str | None
    to_severity: str | None
    note: str | None


class RepairOut(BaseModel):
    went_to_mechanic: bool | None
    fixed: list[str]
    fixed_labels: list[str]
    notes: str | None
    created_at: datetime


class AlertDetailOut(AlertOut):
    events: list[AlertEventOut]
    repairs: list[RepairOut]


class DeductionOut(BaseModel):
    alert_id: int
    points: int
    reason: str


class ScoreOut(BaseModel):
    score: int = Field(ge=0, le=100)
    band: str
    deductions: list[DeductionOut]


class AlertsOut(BaseModel):
    score: ScoreOut
    open: list[AlertOut]  # most urgent first
    recently_resolved: list[AlertOut]  # last 30 days


class ResolveIn(BaseModel):
    repaired: bool = Field(description="True: a repair was done, so the alert closes now")
    went_to_mechanic: bool | None = None
    fixed: list[str] = Field(default_factory=list, max_length=10,
                             description="Keys from GET /alert-repair-choices")  # fmt: skip
    notes: str | None = Field(default=None, max_length=1000)


class WeeklyReportOut(BaseModel):
    week_start: str
    created_at: datetime
    report: dict


# ---------------------------------------------------------------- notifications (/me)


class VapidKeyOut(BaseModel):
    enabled: bool
    public_key: str | None


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=10, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class PushSubscriptionIn(BaseModel):
    """What a browser's PushSubscription.toJSON() gives."""

    endpoint: HttpUrl
    keys: PushKeys


class PushUnsubscribeIn(BaseModel):
    endpoint: HttpUrl


class PrefsOut(BaseModel):
    push: bool
    email: bool
    min_push_severity: Tier
    quiet_start: time
    quiet_end: time
    weekly_email: bool


class PrefsIn(BaseModel):
    push: bool | None = None
    email: bool | None = None
    min_push_severity: Tier | None = None
    quiet_start: time | None = None
    quiet_end: time | None = None
    weekly_email: bool | None = None
