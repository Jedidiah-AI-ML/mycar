"""Your notification settings (Phase 6 step 5; ADR-017). Signed-in users only, and only ever
their own: no vehicle role is involved.

- `GET    /me/vapid-public-key`: the key a browser needs to subscribe to push (and whether
  push is on at all).
- `POST   /me/push-subscriptions`: save a browser's subscription (`PushSubscription.toJSON()`).
  The same endpoint again just updates it; a browser that changed hands moves to you.
- `DELETE /me/push-subscriptions`: forget one of your subscriptions.
- `GET / PATCH /me/notification-prefs`: push and email on or off, the lowest tier that
  pushes, quiet hours, the weekly email. Missing settings are the defaults (decision Q5).
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Response, status
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.models import NotificationPrefs, PushSubscription
from app.schemas.alerts import (
    PrefsIn,
    PrefsOut,
    PushSubscriptionIn,
    PushUnsubscribeIn,
    VapidKeyOut,
)
from app.services.notify import DEFAULT_PREFS, push

router = APIRouter(prefix="/me", tags=["notifications"])


@router.get("/vapid-public-key", response_model=VapidKeyOut)
async def vapid_public_key(user: CurrentUser):
    on = push.configured()
    return VapidKeyOut(enabled=on, public_key=get_settings().vapid_public_key if on else None)


@router.post("/push-subscriptions", status_code=status.HTTP_201_CREATED)
async def subscribe(body: PushSubscriptionIn, user: CurrentUser, session: SessionDep):
    stmt = insert(PushSubscription).values(
        user_id=user.id, endpoint=str(body.endpoint), p256dh=body.keys.p256dh,
        auth=body.keys.auth,
    )  # fmt: skip
    stmt = stmt.on_conflict_do_update(
        index_elements=[PushSubscription.endpoint],
        set_={"user_id": stmt.excluded.user_id, "p256dh": stmt.excluded.p256dh,
              "auth": stmt.excluded.auth, "created_at": datetime.now(UTC)},
    )  # fmt: skip
    await session.execute(stmt)
    await session.commit()
    return {"ok": True}


@router.delete("/push-subscriptions", status_code=status.HTTP_204_NO_CONTENT)
async def unsubscribe(body: PushUnsubscribeIn, user: CurrentUser, session: SessionDep):
    await session.execute(
        delete(PushSubscription).where(
            PushSubscription.user_id == user.id, PushSubscription.endpoint == str(body.endpoint)
        )
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _out(p: NotificationPrefs | None) -> PrefsOut:
    if p is None:
        return PrefsOut(**DEFAULT_PREFS)
    return PrefsOut(push=p.push, email=p.email, min_push_severity=p.min_push_severity,
                    quiet_start=p.quiet_start, quiet_end=p.quiet_end,
                    weekly_email=p.weekly_email)  # fmt: skip


@router.get("/notification-prefs", response_model=PrefsOut)
async def get_prefs(user: CurrentUser, session: SessionDep):
    return _out(await session.get(NotificationPrefs, user.id))


@router.patch("/notification-prefs", response_model=PrefsOut)
async def update_prefs(body: PrefsIn, user: CurrentUser, session: SessionDep):
    p = await session.get(NotificationPrefs, user.id)
    if p is None:
        p = NotificationPrefs(user_id=user.id, **DEFAULT_PREFS)
        session.add(p)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(p, k, v)
    await session.commit()
    return _out(await session.get(NotificationPrefs, user.id))
