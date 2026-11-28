import pytest
from test_parsing import body

from similar.consumer import ingest
from similar.embedder import HashEmbedder
from similar.repository import MessageCollision

pytestmark = pytest.mark.integration


async def test_older_and_equal_updates_never_win(pool):
    model = HashEmbedder()
    await ingest(pool, model, body(updatedAt="2026-09-01T00:00:00Z"), "new")
    await ingest(pool, model, body(data={"companyName": "Old"}), "old")
    await ingest(
        pool, model, body(updatedAt="2026-09-01T00:00:00Z", data={"companyName": "Tie"}), "tie"
    )
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT company_name FROM companies") == "Cafe"
        assert await conn.fetchval("SELECT count(*) FROM processed_messages") == 3


async def test_tombstone_blocks_resurrection(pool):
    model = HashEmbedder()
    await ingest(
        pool,
        model,
        body(type="company-struck-off", data=None, updatedAt="2026-09-01T00:00:00Z"),
        "off",
    )
    await ingest(pool, model, body(), "old")
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT struck_off FROM companies")
    await ingest(pool, model, body(updatedAt="2026-10-01T00:00:00Z"), "reactivated")
    async with pool.acquire() as conn:
        assert not await conn.fetchval("SELECT struck_off FROM companies")


async def test_collision_rolls_back(pool):
    model = HashEmbedder()
    await ingest(pool, model, body(), "same")
    assert await ingest(pool, model, body(), "same") == "duplicate"
    with pytest.raises(MessageCollision):
        await ingest(pool, model, body(registrationNumber="SYN-000002"), "same")
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM companies") == 1


async def test_model_outage_keeps_company(pool):
    class Broken:
        model_id = "broken"

        def embed(self, text):
            raise RuntimeError("outage")

    await ingest(pool, Broken(), body(), "outage")
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM companies")
        assert row["company_name"] == "Cafe"
        assert row["embedding"] is None


async def test_failed_write_rolls_back_dedup_marker(pool, monkeypatch):
    from similar import repository

    async def fail(*args):
        raise RuntimeError("write failure")

    monkeypatch.setattr(repository, "apply_event", fail)
    with pytest.raises(RuntimeError):
        await ingest(pool, HashEmbedder(), body(), "rollback")
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM processed_messages") == 0
        assert await conn.fetchval("SELECT count(*) FROM companies") == 0


async def test_concurrent_deliveries(pool):
    import asyncio

    model = HashEmbedder()
    results = await asyncio.gather(*(ingest(pool, model, body(), "concurrent") for _ in range(8)))
    assert results.count("stored") == 1
    assert results.count("duplicate") == 7
