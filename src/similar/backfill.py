"""One bounded pass: NULL vectors and vectors from a different configured model."""

import asyncio
import logging

import asyncpg

from .config import Settings
from .embedder import create_embedder, validate
from .repository import vector_literal


async def run():
    settings = Settings()
    model = create_embedder(settings.embedding_backend)
    conn = await asyncpg.connect(settings.db_url)
    try:
        rows = await conn.fetch(
            """SELECT registration_number, updated_at, nature_of_business
            FROM companies WHERE nature_of_business <> '' AND
            (embedding IS NULL OR embedding_model IS DISTINCT FROM $1)""",
            model.model_id,
        )
        for row in rows:
            try:
                vector = validate(await asyncio.to_thread(model.embed, row["nature_of_business"]))
                if vector is None:
                    continue
                await conn.execute(
                    """UPDATE companies SET embedding=$1::vector, embedding_model=$2
                    WHERE registration_number=$3 AND updated_at=$4""",
                    vector_literal(vector),
                    model.model_id,
                    row["registration_number"],
                    row["updated_at"],
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "backfill_failed company=%s", row["registration_number"]
                )
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run())
