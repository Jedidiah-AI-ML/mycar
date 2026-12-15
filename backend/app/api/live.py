"""`GET /vehicles/{id}/live` (viewer+, Phase 7): live values while driving, the status
tiles, the device's online state and the latest trip, in one small response for the
overview screen. See `services/live.py`.
"""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import AsViewer, SessionDep
from app.core.config import get_settings
from app.models import Device, DeviceAssignment, Trip
from app.schemas.web import DeviceBrief, LiveOut, LiveValue, TileOut, TripBrief
from app.services import live as svc

router = APIRouter(prefix="/vehicles/{vehicle_id}", tags=["web"])


async def device_brief(session, vehicle_id) -> DeviceBrief | None:
    dev = await session.scalar(
        select(Device)
        .join(DeviceAssignment, DeviceAssignment.device_id == Device.id)
        .where(DeviceAssignment.vehicle_id == vehicle_id, DeviceAssignment.unassigned_at.is_(None))
    )
    if dev is None:
        return None
    window = timedelta(seconds=get_settings().device_online_s)
    online = dev.last_seen_at is not None and datetime.now(UTC) - dev.last_seen_at <= window
    return DeviceBrief(device_id=dev.id, online=online, last_seen_at=dev.last_seen_at)


async def latest_trip(session, vehicle_id) -> TripBrief | None:
    t = await session.scalar(select(Trip).where(Trip.vehicle_id == vehicle_id)
                             .order_by(Trip.started_at.desc().nulls_last()).limit(1))  # fmt: skip
    if t is None:
        return None
    return TripBrief(id=t.id, started_at=t.started_at, ended_at=t.ended_at,
                     status=str(t.status), distance_km=t.distance_km)  # fmt: skip


@router.get("/live", response_model=LiveOut)
async def vehicle_live(ctx: AsViewer, session: SessionDep) -> LiveOut:
    vid = ctx.vehicle.id
    lv = await svc.live(session, vid)
    return LiveOut(
        driving=lv.driving, as_of=lv.as_of, poll_after_s=lv.poll_after_s,
        values={k: LiveValue(**v) for k, v in lv.values.items()},
        tiles=[TileOut(**t.__dict__) for t in await svc.tiles(session, vid)],
        device=await device_brief(session, vid), latest_trip=await latest_trip(session, vid),
    )  # fmt: skip
