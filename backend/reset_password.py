import asyncio
import sys
from core.database import AsyncSessionLocal
from core.security import hash_password
from models.user import User
from sqlalchemy import select


async def go(email: str, new_password: str) -> None:
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one()
        user.hashed_password = hash_password(new_password)
        await db.commit()
        print("password reset OK for", email)


asyncio.run(go(sys.argv[1], sys.argv[2]))
