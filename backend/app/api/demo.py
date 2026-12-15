"""The public demo (PRD 6.13, ADR-019): "Try the demo" without signing up.

`POST /demo/session` needs no login. It returns a short-lived access token for the demo
account, which holds only simulated cars. There's no refresh token: when it expires, the
web app asks for a new session. Every write by the demo account is refused centrally
(`deps.current_user`), so the demo can't be changed by its visitors.
"""

import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select

from app.api.deps import SessionDep
from app.core import security
from app.core.config import get_settings
from app.models import User
from app.schemas.auth import TokenPair

router = APIRouter(prefix="/demo", tags=["demo"])

_recent: dict[str, deque] = defaultdict(deque)  # client IP -> request times (one instance)


def _rate_limited(ip: str) -> bool:
    now, q = time.monotonic(), _recent[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= get_settings().demo_sessions_per_minute:
        return True
    q.append(now)
    return False


def client_ip(request: Request) -> str:
    # Behind Railway's proxy (and Vercel's rewrite) the first forwarded address is the client.
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


@router.post("/session", response_model=TokenPair)
async def demo_session(request: Request, session: SessionDep) -> TokenPair:
    if _rate_limited(client_ip(request)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many demo sessions; wait.")
    user = await session.scalar(select(User).where(
        User.email == get_settings().demo_email, User.is_demo.is_(True),
        User.deleted_at.is_(None)))  # fmt: skip
    if user is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The demo isn't set up yet.")
    access, expires_in = security.create_access_token(user.id)
    return TokenPair(access_token=access, refresh_token=None, expires_in=expires_in)
