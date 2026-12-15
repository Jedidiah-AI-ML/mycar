"""Quick Health Scan (PRD 6.5, Phase 7). See `services/scan.py`.

- `POST /vehicles/{id}/health-scans` (manager+): queue a scan on the car's device. 409 if
  the car has no device, the device can't take remote commands, or a scan is already
  waiting. The device picks it up on its next upload: if the car is parked and the device
  asleep, that's the next drive.
- `GET  /vehicles/{id}/health-scans` (viewer+): the latest scans.
- `GET  /vehicles/{id}/health-scans/{scan_id}` (viewer+): status, and the report once done.
"""

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import AsManager, AsViewer, SessionDep
from app.gateway import capabilities
from app.models import (
    ConsentPurpose,
    Device,
    DeviceAssignment,
    DeviceCommand,
    DeviceCommandStatus,
    DeviceCommandType,
)
from app.services import consents
from app.services import scan as svc

router = APIRouter(prefix="/vehicles/{vehicle_id}/health-scans", tags=["web"])


class ScanOut(BaseModel):
    id: int
    status: str  # queued / sent / done / failed / unsupported
    device_id: str
    requested_at: datetime
    sent_at: datetime | None
    done_at: datetime | None
    report: dict | None = None


def _out(cmd: DeviceCommand, report: dict | None = None) -> ScanOut:
    return ScanOut(id=cmd.id, status=svc.status_of(cmd), device_id=cmd.device_id,
                   requested_at=cmd.created_at, sent_at=cmd.sent_at, done_at=cmd.done_at,
                   report=report)  # fmt: skip


def _scans_of(vehicle_id):
    """Scans on any device that was ever assigned to this car (history survives a swap)."""
    devices = select(DeviceAssignment.device_id).where(DeviceAssignment.vehicle_id == vehicle_id)
    return select(DeviceCommand).where(DeviceCommand.type == DeviceCommandType.health_scan,
                                       DeviceCommand.device_id.in_(devices))  # fmt: skip


@router.post("", response_model=ScanOut, status_code=status.HTTP_202_ACCEPTED)
async def start_scan(ctx: AsManager, session: SessionDep) -> ScanOut:
    device = await session.scalar(
        select(Device)
        .join(DeviceAssignment, DeviceAssignment.device_id == Device.id)
        .where(
            DeviceAssignment.vehicle_id == ctx.vehicle.id, DeviceAssignment.unassigned_at.is_(None)
        )
    )
    if device is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This car has no device to scan with.")
    loc = await consents.owner_has_consent(session, ctx.vehicle.id, ConsentPurpose.location)
    if not capabilities.effective(device.type, device.capabilities, loc)["remote_commands"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "This device can't take remote commands.")
    waiting = await session.scalar(
        select(DeviceCommand.id).where(
            DeviceCommand.device_id == device.id,
            DeviceCommand.type == DeviceCommandType.health_scan,
            DeviceCommand.status.in_([DeviceCommandStatus.queued, DeviceCommandStatus.sent]),
        )
    )
    if waiting is not None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Scan {waiting} is already waiting for the device.")  # fmt: skip
    cmd = DeviceCommand(device_id=device.id, type=DeviceCommandType.health_scan,
                        created_by=ctx.user.id)  # fmt: skip
    session.add(cmd)
    await session.commit()
    await session.refresh(cmd)
    return _out(cmd)


@router.get("", response_model=list[ScanOut])
async def list_scans(ctx: AsViewer, session: SessionDep) -> list[ScanOut]:
    rows = (
        await session.scalars(_scans_of(ctx.vehicle.id).order_by(DeviceCommand.id.desc()).limit(10))
    ).all()
    return [_out(c) for c in rows]


@router.get("/{scan_id}", response_model=ScanOut)
async def get_scan(scan_id: int, ctx: AsViewer, session: SessionDep) -> ScanOut:
    cmd = await session.scalar(_scans_of(ctx.vehicle.id).where(DeviceCommand.id == scan_id))
    if cmd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scan not found")
    done = cmd.status == DeviceCommandStatus.done
    return _out(cmd, await svc.report(session, ctx.vehicle.id) if done else None)
