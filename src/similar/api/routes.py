import asyncpg
from fastapi import APIRouter, HTTPException, Query, Request

from .. import repository
from ..models import Recommendations

router = APIRouter()


@router.get("/healthz")
async def healthz():
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request):
    try:
        async with request.app.state.pool.acquire(timeout=3) as conn:
            await conn.fetchval("SELECT count(*) FROM companies WHERE false", timeout=3)
    except asyncpg.PostgresError, OSError, TimeoutError:
        raise HTTPException(503, detail={"code": "database_unavailable"}) from None
    return {"status": "ready"}


@router.get("/companies/{identifier}/similar", response_model=Recommendations)
async def similar(identifier: str, request: Request, limit: int = Query(4, ge=1, le=50)):
    try:
        async with request.app.state.pool.acquire(timeout=3) as conn:
            async with conn.transaction(isolation="repeatable_read", readonly=True):
                row = await repository.company(conn, identifier.strip().upper())
                if row is None:
                    raise HTTPException(404, detail={"code": "company_not_found"})
                if row["embedding"] is None and row["nature_of_business"]:
                    raise HTTPException(
                        409, detail={"code": "embedding_pending"}, headers={"Retry-After": "30"}
                    )
                cards = []
                if row["embedding"] is not None:
                    cards = await repository.nearest(
                        conn,
                        row["registration_number"],
                        row["embedding"],
                        row["embedding_model"],
                        limit,
                    )
                if row["industry"] and len(cards) < limit:
                    cards.extend(await repository.same_industry(conn, row, limit - len(cards)))
        return Recommendations(
            registrationNumber=row["registration_number"],
            model=row["embedding_model"] if row["embedding"] is not None else None,
            reason="insufficient_business_data"
            if not row["nature_of_business"] and not row["industry"]
            else None,
            companies=[dict(c) for c in cards],
        )
    except asyncpg.PostgresError, OSError, TimeoutError:
        raise HTTPException(
            503, detail={"code": "database_unavailable"}, headers={"Retry-After": "5"}
        ) from None
