import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio


@pytest_asyncio.fixture
async def pool():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable database (tests truncate its tables)")
    pool = await asyncpg.create_pool(url, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await conn.execute(Path("migrations/001_init.sql").read_text())
        await conn.execute("TRUNCATE companies, processed_messages")
    yield pool
    await pool.close()
