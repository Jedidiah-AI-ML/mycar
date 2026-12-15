"""The set-password command: changes the hash, revokes sessions, refuses unknown emails."""

from sqlalchemy import select

from app.core.security import verify_password
from app.models import RefreshToken, User
from app.set_password import set_password


async def test_set_password_changes_hash_and_signs_out_other_sessions(client, session):
    reg = {"email": "Owner@Example.com", "password": "old-pass-1234", "display_name": "o",
           "consents": ["service_processing"]}  # fmt: skip
    assert (await client.post("/auth/register", json=reg)).status_code == 201
    assert (await client.post("/auth/login", json=reg)).status_code == 200

    assert await set_password("owner@example.com", "new-pass-5678")
    user = await session.scalar(select(User).where(User.email == "owner@example.com"))
    await session.refresh(user)
    assert verify_password("new-pass-5678", user.password_hash)
    q = select(RefreshToken).where(RefreshToken.user_id == user.id)
    tokens = (await session.scalars(q)).all()
    assert tokens and all(t.revoked_at is not None for t in tokens)

    old = await client.post("/auth/login", json=reg)
    new = await client.post("/auth/login", json={**reg, "password": "new-pass-5678"})
    assert (old.status_code, new.status_code) == (401, 200)
    assert not await set_password("nobody@example.com", "whatever-12345")
