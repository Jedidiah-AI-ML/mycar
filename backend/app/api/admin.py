"""Admin-only endpoints. `is_admin` is set by hand in the database, never via the API."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, tuple_

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.jobs.queue import enqueue
from app.models import (
    Device,
    DeviceAssignment,
    DeviceBatch,
    DeviceCommand,
    DeviceCommandStatus,
    DtcEvent,
    Job,
    JobStatus,
    LlmCall,
    Notification,
    Trip,
    User,
    Vehicle,
    positions,
    readings,
)


async def require_admin(user: CurrentUser) -> User:
    if not user.is_admin:
        # 404 rather than 403: don't advertise that admin routes exist.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return user


AdminUser = Annotated[User, Depends(require_admin)]
router = APIRouter(prefix="/admin", tags=["admin"])


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    status: JobStatus
    attempts: int
    last_error: str | None
    created_at: datetime
    finished_at: datetime | None


@router.post("/jobs/ping", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def enqueue_ping(admin: AdminUser, session: SessionDep):
    job_id = await enqueue(session, "system.ping", {"requested_by": str(admin.id)})
    await session.commit()
    return await session.get(Job, job_id)


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job_status(job_id: int, admin: AdminUser, session: SessionDep):
    job = await session.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


class TelemetryStats(BaseModel):
    vehicle_id: uuid.UUID
    readings: int
    duplicate_readings: int  # rows identical in every column: must always be 0
    positions: int
    batches: int
    trips: dict[str, int]  # status -> count
    dtc_codes: list[str]


@router.get("/vehicles/{vehicle_id}/telemetry", response_model=TelemetryStats)
async def telemetry_stats(vehicle_id: uuid.UUID, admin: AdminUser, session: SessionDep):
    """What is stored for one car. Used by the live smoke test (plan step 11) to check
    ingestion without direct database access."""
    if await session.get(Vehicle, vehicle_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vehicle not found")
    total, distinct = (
        await session.execute(
            select(
                func.count(),
                func.count(
                    func.distinct(
                        tuple_(readings.c.trip_id, readings.c.ts, readings.c.signal_id,
                               readings.c.value)
                    )
                ),
            ).where(readings.c.vehicle_id == vehicle_id)
        )
    ).one()  # fmt: skip
    n_pos = await session.scalar(
        select(func.count()).select_from(positions).where(positions.c.vehicle_id == vehicle_id)
    )
    trips = dict(
        (s.value, n)
        for s, n in (
            await session.execute(
                select(Trip.status, func.count()).where(Trip.vehicle_id == vehicle_id)
                .group_by(Trip.status)
            )
        ).all()
    )  # fmt: skip
    trip_ids = select(Trip.id).where(Trip.vehicle_id == vehicle_id)
    n_batches = await session.scalar(
        select(func.count()).select_from(DeviceBatch).where(DeviceBatch.trip_id.in_(trip_ids))
    )
    codes = (
        await session.scalars(
            select(DtcEvent.code).where(DtcEvent.vehicle_id == vehicle_id).distinct()
        )
    ).all()
    return TelemetryStats(
        vehicle_id=vehicle_id, readings=total, duplicate_readings=total - distinct,
        positions=n_pos, batches=n_batches, trips=trips, dtc_codes=sorted(codes),
    )  # fmt: skip


# ---------------------------------------------------------------- overview (Phase 7, Q6)


class DeviceRow(BaseModel):
    device_id: str
    vehicle_id: uuid.UUID | None
    last_seen_at: datetime | None
    batches_24h: int
    data_used_this_month_bytes: int
    commands_failed_30d: int


class AdminOverview(BaseModel):
    llm_month_usd: float
    llm_budget_usd: float
    llm_calls_month: int
    notifications_month: dict[str, dict[str, int]]  # channel -> status -> count
    dead_jobs: int
    devices: list[DeviceRow]


@router.get("/overview", response_model=AdminOverview)
async def overview(admin: AdminUser, session: SessionDep) -> AdminOverview:
    """One read-only screen for the PRD 9 costs and device dashboard."""
    now = datetime.now(UTC)
    month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    calls, cost = (await session.execute(
        select(func.count(), func.coalesce(func.sum(LlmCall.cost_usd), 0))
        .where(LlmCall.ts >= month))).one()  # fmt: skip
    notes: dict[str, dict[str, int]] = {}
    for channel, st, n in (await session.execute(
            select(Notification.channel, Notification.status, func.count())
            .where(Notification.ts >= month)
            .group_by(Notification.channel, Notification.status))).all():  # fmt: skip
        notes.setdefault(channel, {})[st] = n
    dead = await session.scalar(select(func.count()).where(Job.status == JobStatus.dead))
    devices = []
    for d in (await session.scalars(select(Device).order_by(Device.id))).all():
        vid = await session.scalar(
            select(DeviceAssignment.vehicle_id).where(
                DeviceAssignment.device_id == d.id, DeviceAssignment.unassigned_at.is_(None)
            )
        )
        b24 = await session.scalar(
            select(func.count()).where(
                DeviceBatch.device_id == d.id, DeviceBatch.received_at >= now - timedelta(hours=24)
            )
        )
        failed = await session.scalar(select(func.count()).where(
            DeviceCommand.device_id == d.id, DeviceCommand.status == DeviceCommandStatus.failed,
            DeviceCommand.created_at >= now - timedelta(days=30)))  # fmt: skip
        devices.append(DeviceRow(device_id=d.id, vehicle_id=vid, last_seen_at=d.last_seen_at,
                                 batches_24h=b24 or 0, data_used_this_month_bytes=d.bytes_month,
                                 commands_failed_30d=failed or 0))  # fmt: skip
    return AdminOverview(llm_month_usd=round(float(cost), 4),
                         llm_budget_usd=get_settings().llm_monthly_budget_usd,
                         llm_calls_month=calls, notifications_month=notes,
                         dead_jobs=dead or 0, devices=devices)  # fmt: skip
