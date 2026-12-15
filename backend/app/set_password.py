"""Set a user's password from the command line (there's no reset email until a later phase).

    cd backend; uv run python -m app.set_password you@example.com

It works on whatever DATABASE_URL points at (your .env: the live Neon database). The password
is typed twice and never shown or logged. Every refresh token of that user is revoked, so
other sessions must sign in again.
"""

import asyncio
import getpass
import sys
from datetime import UTC, datetime

from sqlalchemy import func, select, update

from app.core.security import hash_password
from app.db.session import get_sessionmaker
from app.models import RefreshToken, User

MIN_LEN = 10  # the same rule as registration


async def set_password(email: str, password: str) -> bool:
    async with get_sessionmaker()() as session:
        user = await session.scalar(
            select(User).where(
                func.lower(User.email) == email.strip().lower(), User.deleted_at.is_(None)
            )  # fmt: skip
        )
        if user is None:
            return False
        user.password_hash = hash_password(password)
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        await session.commit()
        return True


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    email = sys.argv[1]
    pw = getpass.getpass(f"New AutoCare password for {email}: ")
    if len(pw) < MIN_LEN:
        print(f"Too short: at least {MIN_LEN} characters.")
        return 1
    if getpass.getpass("Again: ") != pw:
        print("The two didn't match. Nothing changed.")
        return 1
    if not asyncio.run(set_password(email, pw)):
        print("No account with that email. Nothing changed.")
        return 1
    print("Password changed. Other sessions were signed out.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
