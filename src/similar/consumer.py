import asyncio
import hashlib
import logging

import aio_pika
import asyncpg

from . import repository
from .config import Settings
from .embedder import create_embedder, validate
from .parsing import Rejected, parse

log = logging.getLogger(__name__)


async def ingest(pool, embedder, body, message_id):
    if not message_id:
        raise Rejected("AMQP message_id is required")
    event = parse(body)
    vector = None
    if event.data and event.type == "company-upserted":
        try:
            vector = validate(await asyncio.to_thread(embedder.embed, event.data.natureOfBusiness))
        except Exception:
            # Company data must survive a model outage. Backfill retries the vector later.
            log.exception("embedding_failed company=%s", event.registrationNumber)
    async with pool.acquire() as conn, conn.transaction():
        if not await repository.mark_processed(conn, message_id, hashlib.sha256(body).hexdigest()):
            return "duplicate"
        await repository.apply_event(conn, event, vector, embedder.model_id)
    return "stored"


async def handle(message, pool, embedder, exchange, dlq):
    try:
        outcome = await ingest(pool, embedder, message.body, message.message_id)
    except (Rejected, repository.MessageCollision) as exc:
        # Publisher confirms + mandatory routing; a failed publish leaves the original unacked.
        await exchange.publish(
            aio_pika.Message(
                body=message.body,
                message_id=message.message_id,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                headers={"rejection_reason": str(exc)[:1000]},
            ),
            routing_key=dlq,
            mandatory=True,
        )
        await message.ack()
        log.warning("rejected id=%s reason=%s", message.message_id, str(exc)[:300])
    else:
        await message.ack()
        log.info("%s id=%s", outcome, message.message_id)


async def run():
    settings = Settings()
    embedder = create_embedder(settings.embedding_backend)
    pool = await asyncpg.create_pool(settings.db_url, min_size=1, max_size=4)
    try:
        while True:
            try:
                connection = await aio_pika.connect_robust(settings.amqp_url)
                async with connection:
                    channel = await connection.channel(
                        publisher_confirms=True, on_return_raises=True
                    )
                    await channel.set_qos(prefetch_count=settings.prefetch)
                    queue = await channel.declare_queue(settings.queue_name, durable=True)
                    await channel.declare_queue(settings.dlq_name, durable=True)
                    async with queue.iterator() as messages:
                        async for message in messages:
                            await handle(
                                message, pool, embedder, channel.default_exchange, settings.dlq_name
                            )
            except Exception:
                # Closing the channel requeues unacked messages; delay prevents an outage hot-loop.
                log.exception("consumer_failure; reconnecting in 5 seconds")
                await asyncio.sleep(5)
    finally:
        await pool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
