"""Invite links to share a car (Phase 7, decision Q5). No email needed: the owner sends the
link however they like (WhatsApp, in person). Single use, 7 days, audited like other
access changes.

- `POST   /vehicles/{id}/invites` (owner): make a link for a role (viewer or manager). The
  token is shown once; only its hash is stored.
- `GET    /vehicles/{id}/invites` (owner): links still waiting to be used.
- `DELETE /vehicles/{id}/invites/{invite_id}` (owner): cancel a link.
- `GET    /invites/{token}` (no login): what the link is for, so the page can say
  "Ada invited you to see a Toyota Corolla as a viewer" before the person signs up.
- `POST   /invites/{token}/accept` (signed in): join the car. 410 if used, expired or
  cancelled; 409 if you already have access.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import AsOwner, CurrentUser, SessionDep
from app.models import User, Vehicle, VehicleAccess, VehicleInvite, VehicleRole
from app.services import audit

INVITE_DAYS = 7
router = APIRouter(prefix="/vehicles/{vehicle_id}/invites", tags=["sharing"])
public_router = APIRouter(prefix="/invites", tags=["sharing"])


class InviteIn(BaseModel):
    role: Literal["viewer", "manager"]


class InviteOut(BaseModel):
    id: uuid.UUID
    role: str
    created_at: datetime
    expires_at: datetime
    token: str | None = None  # only in the response that creates it
    path: str | None = None  # the web app's page for it: /invite/<token>


class InvitePreview(BaseModel):
    car: str
    role: str
    invited_by: str | None
    expires_at: datetime
    state: Literal["valid", "used", "expired", "cancelled"]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _state(inv: VehicleInvite, now: datetime) -> str:
    if inv.revoked_at is not None:
        return "cancelled"
    if inv.used_at is not None:
        return "used"
    return "expired" if inv.expires_at <= now else "valid"


@router.post("", response_model=InviteOut, status_code=status.HTTP_201_CREATED)
async def create_invite(body: InviteIn, ctx: AsOwner, session: SessionDep) -> InviteOut:
    token = secrets.token_urlsafe(24)
    inv = VehicleInvite(vehicle_id=ctx.vehicle.id, role=VehicleRole(body.role),
                        token_hash=_hash(token), created_by=ctx.user.id,
                        expires_at=datetime.now(UTC) + timedelta(days=INVITE_DAYS))  # fmt: skip
    session.add(inv)
    await session.flush()
    await audit.record(session, ctx.user.id, "invite.created", "vehicle", ctx.vehicle.id,
                       invite_id=inv.id, role=body.role)  # fmt: skip
    await session.commit()
    await session.refresh(inv)
    return InviteOut(id=inv.id, role=str(inv.role), created_at=inv.created_at,
                     expires_at=inv.expires_at, token=token, path=f"/invite/{token}")  # fmt: skip


@router.get("", response_model=list[InviteOut])
async def list_invites(ctx: AsOwner, session: SessionDep) -> list[InviteOut]:
    now = datetime.now(UTC)
    rows = (await session.scalars(select(VehicleInvite).where(
        VehicleInvite.vehicle_id == ctx.vehicle.id, VehicleInvite.used_at.is_(None),
        VehicleInvite.revoked_at.is_(None), VehicleInvite.expires_at > now)
        .order_by(VehicleInvite.created_at))).all()  # fmt: skip
    return [InviteOut(id=i.id, role=str(i.role), created_at=i.created_at,
                      expires_at=i.expires_at) for i in rows]  # fmt: skip


@router.delete("/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_invite(invite_id: uuid.UUID, ctx: AsOwner, session: SessionDep) -> Response:
    inv = await session.get(VehicleInvite, invite_id)
    if inv is None or inv.vehicle_id != ctx.vehicle.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invite not found")
    if inv.revoked_at is None and inv.used_at is None:
        inv.revoked_at = datetime.now(UTC)
        await audit.record(session, ctx.user.id, "invite.cancelled", "vehicle", ctx.vehicle.id,
                           invite_id=inv.id)  # fmt: skip
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _find(session, token: str, lock: bool = False) -> tuple[VehicleInvite, Vehicle]:
    q = select(VehicleInvite).where(VehicleInvite.token_hash == _hash(token))
    # FOR UPDATE on accept: two people racing with one link can't both get in.
    inv = await session.scalar(q.with_for_update() if lock else q)
    car = await session.get(Vehicle, inv.vehicle_id) if inv else None
    if inv is None or car is None or car.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invite not found")
    return inv, car


@public_router.get("/{token}", response_model=InvitePreview)
async def preview_invite(token: str, session: SessionDep) -> InvitePreview:
    inv, car = await _find(session, token)
    by = await session.get(User, inv.created_by) if inv.created_by else None
    return InvitePreview(car=f"{car.make} {car.model} ({car.year})", role=str(inv.role),
                         invited_by=by.display_name if by else None, expires_at=inv.expires_at,
                         state=_state(inv, datetime.now(UTC)))  # fmt: skip


@public_router.post("/{token}/accept")
async def accept_invite(token: str, user: CurrentUser, session: SessionDep) -> dict:
    inv, car = await _find(session, token, lock=True)
    now = datetime.now(UTC)
    state = _state(inv, now)
    if state != "valid":
        raise HTTPException(status.HTTP_410_GONE, f"This invite was {state}.")
    has = await session.scalar(select(VehicleAccess.id).where(
        VehicleAccess.vehicle_id == car.id, VehicleAccess.user_id == user.id,
        VehicleAccess.revoked_at.is_(None)))  # fmt: skip
    if has is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have access to this car.")
    inv.used_at, inv.used_by = now, user.id
    session.add(VehicleAccess(vehicle_id=car.id, user_id=user.id, role=inv.role,
                              granted_by=inv.created_by))  # fmt: skip
    await audit.record(session, user.id, "access.granted", "vehicle", car.id, user_id=user.id,
                       role=str(inv.role), via_invite=inv.id)  # fmt: skip
    await session.commit()
    return {"vehicle_id": str(car.id), "role": str(inv.role)}
