"""Reset one user's password in the database the app is configured to use.

Usage (from the repo root, with DATABASE_URL pointing at the right database):

    uv run --no-sync python backend/reset_user_password.py EMAIL NEW_PASSWORD

It only changes that user's password hash and makes sure the account is
active. It does not create users and does not touch anything else.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.database import AsyncSessionLocal  # noqa: E402
from core.security import hash_password  # noqa: E402
from models.user import User  # noqa: E402
from sqlalchemy import select  # noqa: E402


async def main(email: str, new_password: str) -> int:
    async with AsyncSessionLocal() as db:
        user = (
            await db.execute(select(User).where(User.email == email))
        ).scalar_one_or_none()
        if user is None:
            print(f"No user with email {email!r}. Existing users can be listed with:")
            print("  select email, role from users;")
            return 1
        user.hashed_password = hash_password(new_password)
        user.is_active = True
        await db.commit()
        print(f"Password reset for {email} (role: {user.role}).")
        return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python backend/reset_user_password.py EMAIL NEW_PASSWORD")
        raise SystemExit(2)
    raise SystemExit(asyncio.run(main(sys.argv[1], sys.argv[2])))
