from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI

from ..config import Settings
from .routes import router


def create_app(pool=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.pool = (
            pool
            if pool is not None
            else await asyncpg.create_pool(
                Settings().db_url, min_size=1, max_size=8, command_timeout=5
            )
        )
        try:
            yield
        finally:
            if pool is None:
                await app.state.pool.close()

    app = FastAPI(title="Matrixes", lifespan=lifespan)
    if pool is not None:
        app.state.pool = pool
    app.include_router(router)
    return app


app = create_app()
