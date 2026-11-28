import os
import uuid
from unittest.mock import AsyncMock

import aio_pika
import pytest
from test_parsing import body

from similar.consumer import handle
from similar.embedder import HashEmbedder


@pytest.mark.integration
async def test_publish_twice_and_dlq(pool):
    url = os.getenv("TEST_RABBITMQ_URL")
    if not url:
        pytest.skip("TEST_RABBITMQ_URL required")
    connection = await aio_pika.connect_robust(url)
    async with connection:
        channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
        name = "test-" + uuid.uuid4().hex
        queue = await channel.declare_queue(name, exclusive=True)
        dlq = await channel.declare_queue(name + "-dlq", exclusive=True)
        for payload, identifier in [(body(), "twice"), (body(), "twice"), (b"invalid", "bad")]:
            await channel.default_exchange.publish(
                aio_pika.Message(body=payload, message_id=identifier), routing_key=name
            )
        for _ in range(3):
            message = await queue.get(timeout=5)
            await handle(message, pool, HashEmbedder(), channel.default_exchange, dlq.name)
        rejected = await dlq.get(timeout=5)
        assert rejected.body == b"invalid"
        assert "rejection_reason" in rejected.headers
        await rejected.ack()
        async with pool.acquire() as conn:
            assert await conn.fetchval("SELECT count(*) FROM companies") == 1
            assert await conn.fetchval("SELECT count(*) FROM processed_messages") == 1


async def test_failed_dlq_publish_never_acks():
    message = AsyncMock()
    message.body, message.message_id = b"invalid", "bad"
    exchange = AsyncMock()
    exchange.publish.side_effect = RuntimeError("broker down")
    with pytest.raises(RuntimeError):
        await handle(message, None, HashEmbedder(), exchange, "dlq")
    message.ack.assert_not_awaited()


async def test_failed_database_never_acks():
    message = AsyncMock()
    message.body, message.message_id = body(), "valid"

    class Pool:
        def acquire(self):
            raise OSError("database down")

    with pytest.raises(OSError):
        await handle(message, Pool(), HashEmbedder(), AsyncMock(), "dlq")
    message.ack.assert_not_awaited()
