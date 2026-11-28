import asyncio
from pathlib import Path

import asyncpg

from .config import Settings


async def migrate():
    conn = await asyncpg.connect(Settings().db_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(7132401)")
            await conn.execute(
                (Path(__file__).resolve().parents[2] / "migrations/001_init.sql").read_text()
            )
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(migrate())
