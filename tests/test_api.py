import httpx
import pytest
from test_parsing import body

from similar.api.main import create_app
from similar.consumer import ingest
from similar.embedder import HashEmbedder


@pytest.mark.integration
async def test_api_pgvector_ranking_and_errors(pool):
    model = HashEmbedder()
    for identifier, text in [
        (1, "coffee bakery"),
        (2, "coffee bakery"),
        (3, "metal manufacturing"),
        (4, "coffee bakery"),
    ]:
        await ingest(
            pool,
            model,
            body(
                registrationNumber=identifier,
                data={
                    "companyName": f"Company {identifier}",
                    "natureOfBusiness": text,
                    "industry": None,
                    "state": "Johor",
                },
            ),
            str(identifier),
        )
    await ingest(
        pool,
        model,
        body(
            registrationNumber=4,
            type="company-struck-off",
            data=None,
            updatedAt="2026-09-01T00:00:00Z",
        ),
        "off",
    )
    await ingest(
        pool, model, body(registrationNumber=5, data={"companyName": "Pending"}), "pending"
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(pool)), base_url="http://test"
    ) as client:
        response = await client.get("/companies/SYN-000001/similar")
        assert response.status_code == 200, response.text
        cards = response.json()["companies"]
        assert [c["registrationNumber"] for c in cards] == ["SYN-000002", "SYN-000003"]
        assert cards[0]["similarity"] == pytest.approx(1)
        assert cards[0]["state"] == "Johor"
        assert (await client.get("/companies/unknown/similar")).status_code == 404
        empty = await client.get("/companies/SYN-000005/similar")
        assert empty.status_code == 200 and empty.json()["reason"] == "insufficient_business_data"
        assert empty.json()["companies"] == [] and "retry-after" not in empty.headers
        assert (await client.get("/companies/SYN-000001/similar?limit=0")).status_code == 422
        assert (await client.get("/healthz")).status_code == 200
        assert (await client.get("/readyz")).status_code == 200


async def test_database_unavailable():
    class Pool:
        def acquire(self, **kwargs):
            raise OSError("offline")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(Pool())), base_url="http://test"
    ) as client:
        assert (await client.get("/readyz")).status_code == 503
        assert (await client.get("/companies/SYN-000001/similar")).status_code == 503
        assert (await client.get("/healthz")).status_code == 200


@pytest.mark.integration
async def test_industry_fallback_and_retry(pool):
    model = HashEmbedder()
    for identifier, description in [(1, "coffee"), (2, ""), (3, "coffee roasting")]:
        await ingest(
            pool,
            model,
            body(
                registrationNumber=identifier,
                data={"companyName": "Cafe", "industry": "Food", "natureOfBusiness": description},
            ),
            str(identifier),
        )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(pool)), base_url="http://test"
    ) as client:

        async def cards(n):
            response = await client.get(f"/companies/SYN-{n:06d}/similar")
            assert response.status_code == 200 and "retry-after" not in response.headers
            return response.json()["companies"]

        assert [c["matchBasis"] for c in await cards(1)] == [
            "business_description",
            "same_industry",
        ]
        assert [(c["registrationNumber"], c["similarity"]) for c in await cards(2)] == [
            ("SYN-000001", None),
            ("SYN-000003", None),
        ]
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE companies SET embedding=NULL WHERE registration_number='SYN-000001'"
            )
        pending = await client.get("/companies/SYN-000001/similar")
        assert pending.status_code == 409 and pending.headers["retry-after"] == "30"
