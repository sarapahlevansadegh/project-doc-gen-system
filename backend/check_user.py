import asyncio

from core.database import AsyncSessionLocal
from models.user import User
from sqlalchemy import select


async def main():
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(User).where(
                User.email == "sara@gmail.com"
            )
        )

        user = result.scalar_one_or_none()

        if user:
            print("USER FOUND")
            print("EMAIL:", user.email)
            print("HASH:", user.hashed_password)
        else:
            print("USER NOT FOUND")


asyncio.run(main())