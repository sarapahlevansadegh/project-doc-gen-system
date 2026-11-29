import asyncio

from core.database import AsyncSessionLocal
from core.security import hash_password
from models.user import User
from sqlalchemy import select


async def go():
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(User).where(
                User.email == "sara@gmail.com"
            )
        )

        user = result.scalar_one()

        user.hashed_password = hash_password(
            "123456789"
        )

        await db.commit()

        print("password reset OK")


asyncio.run(go())