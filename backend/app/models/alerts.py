"""Layer 4: alerts, their history, who was told, and what the mechanic fixed (Phase 6).

- `alerts`: one open alert per (car, rule, subject); its tier can rise and fall. Opened,
  escalated and resolved by reconciling against its sources (ADR-016).
- `alert_events`: every change, for the owner and the audit trail.
- `notifications`: every attempt to tell someone (push / email), sent or not, and why.
- `push_subscriptions`, `notification_prefs`: per user (web push over VAPID; ADR-017).
- `repair_feedback`: "did a mechanic fix it, and what?": Layer 5 labels (PRD 5).
"""

import uuid
from datetime import datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

TIERS = ("info", "watch", "service_soon", "stop_safely")  # least to most urgent
ALERT_STATES = ("open", "acknowledged", "resolved")
RESOLVED_BY = ("source", "owner_repair", "owner", "auto")
EVENT_KINDS = ("opened", "escalated", "deescalated", "acknowledged", "resolved", "reopened")
CHANNELS = ("push", "email")
NOTIFY_STATUSES = ("sent", "failed", "skipped")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    rule: Mapped[str] = mapped_column(String(32))  # health_anomaly / fault_code / ...
    subject: Mapped[str] = mapped_column(String(64))  # indicator / code / item / critical kind
    severity: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), server_default="open")
    opened_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    # When the source last asserted it (open, or a repeat critical packet). Not updated_at,
    # which any edit (e.g. acknowledging) moves.
    last_raised_at: Mapped[datetime] = mapped_column(server_default=func.now())
    resolved_at: Mapped[datetime | None]
    resolved_by: Mapped[str | None] = mapped_column(String(16))
    source_ref: Mapped[str | None] = mapped_column(String(64))  # e.g. anomaly or dtc event id
    lower_trips: Mapped[int] = mapped_column(Integer, server_default=text("0"))  # de-escalation
    lower_severity: Mapped[str | None] = mapped_column(String(16))
    last_notified_at: Mapped[datetime | None]
    last_notified_severity: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (
        CheckConstraint(_in("severity", TIERS), name="severity_known"),
        CheckConstraint(_in("state", ALERT_STATES), name="state_known"),
        CheckConstraint(
            f"resolved_by IS NULL OR {_in('resolved_by', RESOLVED_BY)}", name="resolved_by_known"
        ),
        CheckConstraint("(state = 'resolved') = (resolved_at IS NOT NULL)", name="resolved_pair"),
        # One live alert per car, rule and subject (ADR-016).
        Index(
            "uq_alerts_live",
            "vehicle_id",
            "rule",
            "subject",
            unique=True,
            postgresql_where=text("state <> 'resolved'"),
        ),  # fmt: skip
        Index("ix_alerts_vehicle_state", "vehicle_id", "state"),
    )


class AlertEvent(Base):
    __tablename__ = "alert_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(server_default=func.now())
    kind: Mapped[str] = mapped_column(String(16))
    from_severity: Mapped[str | None] = mapped_column(String(16))
    to_severity: Mapped[str | None] = mapped_column(String(16))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(String(300))

    __table_args__ = (
        CheckConstraint(_in("kind", EVENT_KINDS), name="kind_known"),
        Index("ix_alert_events_alert_ts", "alert_id", "ts"),
    )


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"))
    insight_id: Mapped[int | None] = mapped_column(ForeignKey("insights.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(8))
    reason: Mapped[str | None] = mapped_column(String(200))
    ts: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        CheckConstraint(_in("channel", CHANNELS), name="channel_known"),
        CheckConstraint(_in("status", NOTIFY_STATUSES), name="status_known"),
        Index("ix_notifications_user_ts", "user_id", "ts"),
    )


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_ok_at: Mapped[datetime | None]

    __table_args__ = (Index("ix_push_subscriptions_user", "user_id"),)


class NotificationPrefs(Base):
    """Missing row = the defaults (Q5)."""

    __tablename__ = "notification_prefs"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    push: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    email: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    min_push_severity: Mapped[str] = mapped_column(String(16), server_default="service_soon")
    quiet_start: Mapped[time] = mapped_column(Time, server_default=text("'22:00'"))
    quiet_end: Mapped[time] = mapped_column(Time, server_default=text("'07:00'"))
    weekly_email: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    __table_args__ = (CheckConstraint(_in("min_push_severity", TIERS), name="min_push_known"),)


class RepairFeedback(Base):
    __tablename__ = "repair_feedback"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"))
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    went_to_mechanic: Mapped[bool | None]
    fixed: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    notes: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index("ix_repair_feedback_vehicle", "vehicle_id"),)
