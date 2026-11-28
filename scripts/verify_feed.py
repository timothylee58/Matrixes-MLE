"""Replay the supplied feed twice through a real consumer. Use a disposable DB/queue."""

import asyncio
import hashlib
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import aio_pika
import asyncpg
import httpx

from producer.publish import publish
from similar.parsing import Rejected, parse


async def main():
    db = os.environ["TEST_DATABASE_URL"]
    amqp = os.environ["TEST_RABBITMQ_URL"]
    conn = await asyncpg.connect(db)
    # This script refuses to erase data. Run against a fresh disposable database.
    await conn.execute(Path("migrations/001_init.sql").read_text())
    if await conn.fetchval("SELECT count(*) FROM processed_messages"):
        raise RuntimeError("Use an empty disposable database for feed verification")
    lines = Path("data/feed.jsonl").read_text().splitlines()
    valid, rejected, expected = {}, Counter(), {}
    for line in lines:
        try:
            event = parse(line.encode())
        except Rejected as exc:
            rejected[str(exc).splitlines()[0]] += 1
            continue
        valid[hashlib.sha256(line.encode()).hexdigest()] = event
        previous = expected.get(event.registrationNumber)
        if previous is None or event.updatedAt > previous.updatedAt:
            expected[event.registrationNumber] = event
    env = dict(
        os.environ, DATABASE_URL=db, RABBITMQ_URL=amqp, PYTHONPATH="src", EMBEDDING_BACKEND="hash"
    )
    log = Path("/tmp/matrixes-consumer-validation.log").open("w")
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "similar.consumer", env=env, stdout=log, stderr=log
    )
    connection = await aio_pika.connect_robust(amqp)
    start = time.perf_counter()
    try:
        async with connection:
            channel = await connection.channel()
            queue = await channel.declare_queue("company-events", durable=True)
            dlq = await channel.declare_queue("company-events.rejected", durable=True)
            snapshot = None
            for replay in (1, 2):
                await publish(lines, amqp)
                for _ in range(1200):
                    await asyncio.sleep(0.1)
                    count = await conn.fetchval("SELECT count(*) FROM processed_messages")
                    await queue.declare()
                    await dlq.declare()
                    # Rejections are deliberately at-least-once, including each replay.
                    if (
                        count == len(valid)
                        and queue.declaration_result.message_count == 0
                        and dlq.declaration_result.message_count == sum(rejected.values()) * replay
                    ):
                        await asyncio.sleep(0.5)
                        break
                else:
                    raise TimeoutError("Feed did not drain; inspect consumer log")
                rows = await conn.fetch("SELECT * FROM companies ORDER BY registration_number")
                assert len(rows) == len(expected), (len(rows), len(expected))
                for row in rows:
                    latest = expected[row["registration_number"]]
                    assert row["updated_at"] == latest.updatedAt
                    assert row["struck_off"] == (latest.type == "company-struck-off")
                    if latest.data:
                        assert row["company_name"] == latest.data.companyName
                current = [dict(row) for row in rows]
                if snapshot is not None:
                    assert snapshot == current, "Second replay changed final company state"
                snapshot = current
            from similar.api.main import create_app

            pool = await asyncpg.create_pool(db)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(pool)), base_url="http://test"
            ) as client:
                response = await client.get("/companies/SYN-001550/similar")
                assert response.status_code == 200, response.text
                assert len(response.json()["companies"]) == 4
                latencies = []
                for _ in range(100):
                    before = time.perf_counter()
                    assert (await client.get("/companies/SYN-001550/similar")).status_code == 200
                    latencies.append((time.perf_counter() - before) * 1000)
            await pool.close()
            result = dict(
                lines=len(lines),
                accepted_deliveries=len(lines) - sum(rejected.values()),
                unique_processed_messages=len(valid),
                companies=len(expected),
                struck_off=sum(r["struck_off"] for r in snapshot),
                pending_embeddings=sum(r["embedding"] is None for r in snapshot),
                rejections_per_replay=sum(rejected.values()),
                rejection_reasons=dict(rejected),
                duplicate_replay_unchanged=True,
                backend="hash",
                total_seconds=round(time.perf_counter() - start, 2),
                warm_api_p50_ms=round(sorted(latencies)[49], 2),
                warm_api_p95_ms=round(sorted(latencies)[94], 2),
                latency_scope="100 sequential in-process ASGI requests; real local Docker Postgres; no HTTP transport",
                example_response=response.json(),
            )
            Path("eval/feed-validation.json").write_text(json.dumps(result, indent=2) + "\n")
            print(json.dumps(result, indent=2))
    finally:
        process.terminate()
        await process.wait()
        log.close()
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
