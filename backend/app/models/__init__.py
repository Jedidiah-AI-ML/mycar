"""Importing this package registers every model on `Base.metadata` (Alembic relies on it)."""

from app.models.access import AuditEvent, VehicleAccess, VehicleInvite
from app.models.alerts import (
    Alert,
    AlertEvent,
    Notification,
    NotificationPrefs,
    PushSubscription,
    RepairFeedback,
)
from app.models.consent import Consent
from app.models.device import Device, DeviceAssignment, DeviceBatch, DeviceCommand
from app.models.dtc import DtcDefinition, Insight, LlmCall
from app.models.enums import (
    ConsentPurpose,
    DeviceCommandStatus,
    DeviceCommandType,
    DtcStatus,
    JobStatus,
    TripStatus,
    VehicleRole,
    VinSource,
)
from app.models.health import Anomaly, Baseline, TripIndicator
from app.models.job import Job
from app.models.maintenance import OdometerReading, ServiceItem, ServiceRecord, ServiceRule
from app.models.telemetry import (
    DtcEvent,
    Mode06Result,
    Signal,
    Trip,
    positions,
    reading_minutes,
    readings,
)
from app.models.user import RefreshToken, User
from app.models.vehicle import Vehicle

__all__ = [
    "Alert",
    "AlertEvent",
    "Notification",
    "NotificationPrefs",
    "PushSubscription",
    "RepairFeedback",
    "Anomaly",
    "Baseline",
    "TripIndicator",
    "AuditEvent",
    "Consent",
    "ConsentPurpose",
    "Device",
    "DeviceAssignment",
    "DeviceBatch",
    "DeviceCommand",
    "DeviceCommandStatus",
    "DeviceCommandType",
    "DtcDefinition",
    "DtcEvent",
    "DtcStatus",
    "Insight",
    "Job",
    "JobStatus",
    "LlmCall",
    "Mode06Result",
    "OdometerReading",
    "RefreshToken",
    "ServiceItem",
    "ServiceRecord",
    "ServiceRule",
    "Signal",
    "Trip",
    "TripStatus",
    "User",
    "Vehicle",
    "VehicleAccess",
    "VehicleInvite",
    "VehicleRole",
    "VinSource",
    "positions",
    "reading_minutes",
    "readings",
]
