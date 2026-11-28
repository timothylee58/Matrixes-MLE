CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS companies (
    registration_number text PRIMARY KEY,
    company_name text,
    nature_of_business text NOT NULL DEFAULT '',
    industry text,
    state text,
    updated_at timestamptz NOT NULL,
    struck_off boolean NOT NULL DEFAULT false,
    embedding vector(384),
    embedding_model text,
    CHECK (embedding IS NULL OR embedding_model IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS processed_messages (
    message_id text PRIMARY KEY,
    body_sha256 text NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS companies_embedding_hnsw
ON companies USING hnsw (embedding vector_cosine_ops)
WHERE NOT struck_off AND embedding IS NOT NULL;
