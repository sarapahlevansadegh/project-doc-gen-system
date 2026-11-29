import asyncio

from core.database import AsyncSessionLocal
from models.user import User
from sqlalchemy import select


async def main():
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User))

        users = result.scalars().all()

        print("Users count:", len(users))

        for user in users:
            print(
                user.id,
                user.email
            )


asyncio.run(main())