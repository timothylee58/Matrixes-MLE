set shell := ["bash", "-euo", "pipefail", "-c"]
set dotenv-load
export PYTHONPATH := "src"

default:
    @just --list
setup:
    python3 scripts/init_env.py
    uv sync --locked
up:
    docker compose up -d --wait
    just migrate
stop:
    docker compose stop
# Destructive reset: removes volumes.
down:
    docker compose down -v
publish:
    uv run python -m producer.publish
consume:
    uv run python -m similar.consumer
serve:
    uv run uvicorn similar.api.main:app --host 127.0.0.1 --port 8000
migrate:
    uv run python -m similar.migrate
backfill:
    uv run python -m similar.backfill
test:
    uv run pytest -m 'not integration'
test-integration:
    uv run pytest -m integration
profile:
    uv run python scripts/profile_feed.py
lint:
    uv run ruff check --config pyproject.toml src tests scripts
    uv run ruff format --config pyproject.toml --check src tests scripts

consume-semantic:
    EMBEDDING_BACKEND=fastembed uv run --extra semantic python -m similar.consumer
backfill-semantic:
    EMBEDDING_BACKEND=fastembed uv run --extra semantic python -m similar.backfill
