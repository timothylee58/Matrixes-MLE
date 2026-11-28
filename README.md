# Matrixes — similar companies

RabbitMQ consumer and FastAPI service backed by Postgres/pgvector. Original assessment instructions are preserved in [ASSESSMENT.md](ASSESSMENT.md). No paid APIs.

## Start

Requires Docker Compose, [uv](https://docs.astral.sh/uv/), [just](https://just.systems/), and Python 3.14 (uv can install it).

```sh
just setup
just up           # start Postgres/RabbitMQ, then apply migration
just consume      # leave running in terminal 1
```

In terminal 2:

```sh
just publish      # replay data/feed.jsonl; safe to repeat
just serve        # http://127.0.0.1:8000/docs
```

In terminal 3:

```sh
curl 'http://127.0.0.1:8000/companies/SYN-001550/similar?limit=4'
```

`just stop` preserves containers/data. **`just down` deletes containers and volumes.** Do not run a reset against data you need.

If `just` is unavailable, these are equivalent commands from this directory:

```sh
python3 scripts/init_env.py
uv sync --locked
export PYTHONPATH=src
# Export alternate ports here if defaults are occupied; see .env.example.
docker compose up -d --wait
uv run python -m similar.migrate
uv run python -m similar.consumer          # terminal 1
uv run python -m producer.publish          # terminal 2
uv run uvicorn similar.api.main:app --host 127.0.0.1 --port 8000
```

Setup generates private passwords in an ignored, owner-readable .env file. Add port overrides there if needed. Just loads it for all commands; for direct shell commands, export the same values before starting Docker and the producer. `DATABASE_URL` and `RABBITMQ_URL` override port-based defaults. Run all processes from the repository root. Queue defaults are `company-events` and `company-events.rejected`; rejected payloads keep their original bytes and have a `rejection_reason` header. Inspect them via RabbitMQ's local management UI on port 15672 (user matrixes and the locally generated RabbitMQ password).

## Embeddings

The default `hash` backend is a deterministic, normalized 384-dimensional signed bag-of-words baseline. It requires no model download. It **does not understand synonyms or cross-language meaning**; it is an explicitly limited first version.

To use the tested open-source CPU model instead:

```sh
uv sync --locked --extra semantic
export EMBEDDING_BACKEND=fastembed
export PYTHONPATH=src
uv run --extra semantic python -m similar.backfill
uv run --extra semantic python -m similar.consumer
```

Stop the old consumer before switching backends. Set `EMBEDDING_BACKEND=fastembed` in `.env` as well if using just. `uv run` without `--extra semantic` can remove optional dependencies, so **use `uv run --extra semantic` for model-dependent commands**, or invoke `.venv/bin/python` directly after installation. Model weights download on first use. The API never embeds text and does not load the model.

Backfill performs one pass over missing or differently modelled vectors, guarded by source timestamp. Switching models on a live database temporarily partitions recommendations by model; use a maintenance window for this assessment. Never run consumers/backfills with different model configurations concurrently. `just backfill` is the default hash retry command; use the command above for semantic backfill.

## API

`GET /companies/{id}/similar?limit=4` returns:

```json
{"registrationNumber":"SYN-001550","model":"hash-blake2b-word-v1:384","companies":[{"registrationNumber":"SYN-000539","companyName":"Seri Sejahtera Food Sdn. Bhd.","industry":"Food & Beverage","state":"Johor","similarity":1.0}]}
```

The example is shortened to one card. Cosine similarity is a ranking score, not a probability. Results are most similar first, with ID as the tie-breaker, excluding self and struck-off candidates. Up to `limit` results (1–50) are returned. Empty results are a successful 200 response. Industry/state may be null.

| Status | Meaning |
|---|---|
| 404 | `detail.code=company_not_found` |
| 409 | `detail.code=embedding_pending`; Retry-After: 30 |
| 422 | FastAPI validation error, e.g. invalid limit |
| 503 | `detail.code=database_unavailable`; similarity requests include Retry-After: 5 |

`/healthz` checks process liveness. `/readyz` checks database access and the companies table. Startup fails if the database is unreachable; use a process supervisor to restart it. A blank description uses same-industry cards where available. A company missing both fields returns HTTP 200 with an empty list and reason `insufficient_business_data`. Only a missing vector for a supplied description returns the retryable 409. Description matches come first; remaining slots can show active same-industry companies with blank descriptions. Display fallback cards as “Same industry” (`matchBasis=same_industry`, `similarity=null`). The response model is null for industry-only searches.

## Verify

```sh
just test               # unit/failure-path tests; no services required
just lint
just profile
```

Integration tests **truncate tables**: use a disposable database, never the populated service database.

```sh
set -a; . ./.env; set +a
# Example isolated services, with ports separate from normal development:
POSTGRES_PORT=55432 RABBITMQ_PORT=55672 RABBITMQ_UI_PORT=55673 docker compose -p matrixes-validation up -d --wait
docker compose -p matrixes-validation exec -T postgres createdb -U postgres matrixes_test
TEST_DATABASE_URL=postgresql://postgres:${POSTGRES_PASSWORD}@localhost:55432/matrixes_test TEST_RABBITMQ_URL=amqp://matrixes:${RABBITMQ_PASSWORD}@localhost:55672/ just test-integration
```

Full-feed replay, including API checks and a small warm-request timing measurement:

```sh
docker compose -p matrixes-validation exec -T postgres createdb -U postgres feed_validation
PYTHONPATH=src:. TEST_DATABASE_URL=postgresql://postgres:${POSTGRES_PASSWORD}@localhost:55432/feed_validation TEST_RABBITMQ_URL=amqp://matrixes:${RABBITMQ_PASSWORD}@localhost:55672/ uv run python scripts/verify_feed.py
```

Use fresh DB and queue state for each full-feed run. The script refuses nonempty processed-message tables and writes `eval/feed-validation.json`. The checked-in report records the actual run. `DESIGN.md` describes assumptions, evidence, tradeoffs and remaining work.
