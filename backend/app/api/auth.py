"""Register, log in, refresh, log out.

Two ways to hold the refresh token (ADR-018):
- **JSON** (scripts, Restfox, a future mobile client): it's in the response body and sent
  back in the request body.
- **Web app:** requests carry `X-AutoCare-Client: web`; the refresh token is set as an
  `httpOnly` cookie (JavaScript can't read it) and left out of the body. The custom header
  also stops cross-site forgery: another site can't add it without a CORS preflight, which
  the API refuses.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.core import security
from app.core.config import get_settings
from app.models import RefreshToken, User
from app.schemas.auth import LoginIn, RefreshIn, RegisterIn, TokenPair, UserOut
from app.services import audit, consents

router = APIRouter(prefix="/auth", tags=["auth"])

_BAD_LOGIN = HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
_BAD_REFRESH = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
WEB_HEADER = "x-autocare-client"


def is_web(request: Request) -> bool:
    return request.headers.get(WEB_HEADER) == "web"


def _set_cookie(response: Response, raw: str) -> None:
    s = get_settings()
    response.set_cookie(s.refresh_cookie_name, raw, max_age=s.jwt_refresh_ttl_days * 86400,
                        path=s.refresh_cookie_path, httponly=True,
                        secure=s.refresh_cookie_secure, samesite="lax")  # fmt: skip


def _clear_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(s.refresh_cookie_name, path=s.refresh_cookie_path, httponly=True,
                           secure=s.refresh_cookie_secure, samesite="lax")  # fmt: skip


def _deliver(pair: TokenPair, request: Request, response: Response) -> TokenPair:
    if is_web(request):
        _set_cookie(response, pair.refresh_token or "")
        return pair.model_copy(update={"refresh_token": None})
    return pair


def _presented_token(body: RefreshIn | None, request: Request) -> str | None:
    if body is not None and body.refresh_token:
        return body.refresh_token
    if is_web(request):
        return request.cookies.get(get_settings().refresh_cookie_name)
    return None


async def find_user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(
        select(User).where(func.lower(User.email) == email.lower(), User.deleted_at.is_(None))
    )


async def _issue_tokens(
    session: AsyncSession, user: User, request: Request
) -> tuple[TokenPair, RefreshToken]:
    access, expires_in = security.create_access_token(user.id)
    raw, digest = security.new_refresh_token()
    row = RefreshToken(
        user_id=user.id,
        token_hash=digest,
        expires_at=security.refresh_expiry(),
        user_agent=(request.headers.get("user-agent") or "")[:255] or None,
    )
    session.add(row)
    await session.flush()
    return TokenPair(access_token=access, refresh_token=raw, expires_in=expires_in), row


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterIn, session: SessionDep) -> User:
    missing = consents.required_purposes() - set(body.consents)
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Required consent missing: {', '.join(sorted(missing))}",
        )
    if await find_user_by_email(session, body.email):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")

    user = User(
        email=body.email.strip().lower(),
        password_hash=security.hash_password(body.password),
        display_name=body.display_name.strip(),
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:  # lost a race with an identical registration
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An account with this email already exists"
        ) from None

    for purpose in set(body.consents):
        await consents.grant(session, user.id, purpose)
    await audit.record(session, user.id, "account.created", "user", user.id)
    await session.commit()
    return user


@router.post("/login", response_model=TokenPair)
async def login(
    body: LoginIn, request: Request, response: Response, session: SessionDep
) -> TokenPair:
    user = await find_user_by_email(session, body.email)
    if not security.verify_password(body.password, user.password_hash if user else None):
        raise _BAD_LOGIN
    assert user is not None
    pair, _ = await _issue_tokens(session, user, request)
    await session.commit()
    return _deliver(pair, request, response)


@router.post("/refresh", response_model=TokenPair)
async def refresh(
    request: Request, response: Response, session: SessionDep, body: RefreshIn | None = None
) -> TokenPair:
    token = _presented_token(body, request)
    if not token:
        raise _BAD_REFRESH
    # FOR UPDATE: two simultaneous refreshes with the same token can't both succeed.
    row = await session.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == security.hash_refresh_token(token))
        .with_for_update()
    )
    if row is None:
        raise _BAD_REFRESH

    now = datetime.now(UTC)
    if row.revoked_at is not None:
        # Reuse of a rotated-out token: someone else has a copy. End every session.
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == row.user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await audit.record(session, row.user_id, "auth.refresh_reuse", "user", row.user_id)
        await session.commit()
        raise _BAD_REFRESH

    user = await session.get(User, row.user_id)
    if row.expires_at <= now or user is None or user.deleted_at is not None:
        raise _BAD_REFRESH

    pair, new_row = await _issue_tokens(session, user, request)
    row.revoked_at = now
    row.replaced_by = new_row.id
    await session.commit()
    return _deliver(pair, request, response)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, session: SessionDep, body: RefreshIn | None = None) -> Response:
    """Revokes the given refresh token. Always 204, so it reveals nothing about the token."""
    token = _presented_token(body, request)
    if token:
        await session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.token_hash == security.hash_refresh_token(token),
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )
        await session.commit()
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    if is_web(request):
        _clear_cookie(out)
    return out
