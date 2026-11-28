"""SQL persistence. Call apply_event inside a transaction with mark_processed."""

import json


def vector_literal(vector):
    return json.dumps(vector, allow_nan=False) if vector is not None else None


class MessageCollision(ValueError):
    pass


async def mark_processed(conn, message_id, digest):
    inserted = await conn.fetchval(
        "INSERT INTO processed_messages(message_id, body_sha256) VALUES($1,$2) "
        "ON CONFLICT DO NOTHING RETURNING message_id",
        message_id,
        digest,
    )
    if inserted is not None:
        return True
    prior = await conn.fetchval(
        "SELECT body_sha256 FROM processed_messages WHERE message_id=$1", message_id
    )
    if prior != digest:
        raise MessageCollision("message_id reused with a different payload")
    return False


async def apply_event(conn, event, vector, model_id):
    if event.type == "company-struck-off":
        await conn.execute(
            """
            INSERT INTO companies(registration_number, updated_at, struck_off)
            VALUES($1,$2,true) ON CONFLICT(registration_number) DO UPDATE SET
            updated_at=excluded.updated_at, struck_off=true
            WHERE excluded.updated_at > companies.updated_at
        """,
            event.registrationNumber,
            event.updatedAt,
        )
        return
    data = event.data
    await conn.execute(
        """
        INSERT INTO companies(registration_number, company_name, nature_of_business,
            industry, state, updated_at, struck_off, embedding, embedding_model)
        VALUES($1,$2,$3,$4,$5,$6,false,$7::vector,$8)
        ON CONFLICT(registration_number) DO UPDATE SET
            company_name=excluded.company_name, nature_of_business=excluded.nature_of_business,
            industry=excluded.industry, state=excluded.state, updated_at=excluded.updated_at,
            struck_off=false, embedding=excluded.embedding, embedding_model=excluded.embedding_model
        WHERE excluded.updated_at > companies.updated_at
    """,
        event.registrationNumber,
        data.companyName,
        data.natureOfBusiness,
        data.industry,
        data.state,
        event.updatedAt,
        vector_literal(vector),
        model_id,
    )


async def company(conn, identifier):
    return await conn.fetchrow("SELECT * FROM companies WHERE registration_number=$1", identifier)


async def nearest(conn, identifier, vector, model_id, limit):
    # Exact cosine scan is intentional at 2k/20k rows: filtering cannot underfill ANN results.
    # HNSW is provisioned for future measured ANN rollout; see DESIGN.md.
    await conn.execute("SET LOCAL enable_indexscan = off")
    return await conn.fetch(
        """
        SELECT registration_number AS "registrationNumber", company_name AS "companyName",
            industry, state, 1-(embedding <=> $2::vector) AS similarity
        FROM companies
        WHERE registration_number <> $1 AND NOT struck_off
            AND embedding IS NOT NULL AND embedding_model=$3 AND company_name IS NOT NULL
        ORDER BY embedding <=> $2::vector, registration_number LIMIT $4
    """,
        identifier,
        vector,
        model_id,
        limit,
    )


async def same_industry(conn, row, limit):
    return await conn.fetch(
        """
        SELECT registration_number AS "registrationNumber", company_name AS "companyName",
               industry, state, NULL::float8 AS similarity, 'same_industry' AS "matchBasis"
        FROM companies
        WHERE NOT struck_off AND company_name IS NOT NULL AND registration_number <> $1
          AND lower(industry) = lower($2)
          AND ($3 OR nature_of_business = '')
        ORDER BY registration_number LIMIT $4
        """,
        row["registration_number"],
        row["industry"],
        not row["nature_of_business"],
        limit,
    )
