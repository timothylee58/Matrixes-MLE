# Matrixes design

## Decisions and assumptions

The pipeline is RabbitMQ → pure validation/normalization → CPU embedding → one Postgres transaction → ACK. Postgres stores company cards and vector(384); the API searches with pgvector cosine distance. Each process owns one database pool. The consumer loads its model once and runs CPU work in a thread; the API needs only stored vectors.

**Identity and source time.** Trim/uppercase synthetic IDs and recover integer IDs as zero-padded `SYN-xxxxxx`. This is specific to the supplied synthetic namespace. ISO datetimes and Unix milliseconds are accepted; timezone-free values mean Asia/Kuala_Lumpur. Convert to UTC. Missing source time or ID is rejected rather than guessing. Raw control characters are tolerated during JSON parsing and replaced with spaces (including invalid surrogate characters before database encoding). Ignore unknown fields. Upserts require data and a nonblank company name; missing/null descriptions become empty. Industry/state are nullable.

**Deduplication and ordering.** `processed_messages.message_id` is unique and records a body hash. Its insertion and the company write share a transaction. A crash after commit but before ACK causes harmless redelivery. Concurrent duplicate deliveries serialize on the unique constraint. Reusing an ID for different bytes is quarantined, not silently dropped. Apply an event only when its source timestamp is strictly newer; equal timestamps are first-committed-wins because no sequence number exists. That policy is arrival-dependent for conflicting ties and should be replaced with an upstream revision number when available.

**Struck-off events.** Preserve existing profile data and set a tombstone; create a tombstone even if no prior company exists. Older upserts cannot resurrect it. A genuinely newer upsert reactivates the company. Struck-off companies are excluded as recommendation candidates but may still query similar companies using a retained vector. A tombstone without prior profile information returns an insufficient-data panel; we do not invent a card or hydrate it from stale data.

**Failures and no lost companies.** Malformed input is published durably to our own rejection queue using confirms and mandatory routing, then acknowledged. The registry queue remains durable with no added arguments. A failed DLQ publish leaves the original unacknowledged. DB failures close/reconnect the channel after a 5-second delay so unacked messages return to the queue. DLQ publication and ACK cannot be atomic: a crash in between may create duplicate rejection records; use message IDs when reviewing. Raw rejected bytes remain available for repair/replay. Embedding exceptions still commit the valid company with a NULL vector; timestamp-guarded backfill retries it. Companies with empty descriptions participate through labelled same-industry cards. When both fields are missing, the API returns an empty successful panel with an explicit reason and no retry hint. No-lost-company means durable retention, not fabricated similarity for missing descriptions.

**Model choice.** Default: reproducible 384-dimensional signed hashed words (BLAKE2b, normalized). This is a baseline, not a learned semantic model. Optional fastembed uses `BAAI/bge-small-en-v1.5` on CPU, also 384 dimensions; local model loading/inference and a complete backfill of all 1,961 nonempty descriptions were verified. `eval/semantic-validation.json` records the resulting model counts and an API response. No paid API is used. Record model identity with every vector and only compare within a model. Backfill can change models; stop the consumer and use a maintenance window because one vector column cannot provide an atomic blue/green switch. English BGE and lexical hashing both have limitations on Malay and cross-language similarity. No human relevance benchmark has been conducted.

**Search and API.** Exact cosine distance runs in Postgres; there is no Python nearest-neighbour ranking. A repeatable-read transaction gives the source vector and candidates one snapshot. At 2,000 companies, exact search avoids filtered-HNSW underfill/recall surprises. An HNSW cosine index is provisioned, but the query disables index scans locally until ANN recall is measured. Ties use registration number. Limit 1–50; exclude self, struck-off rows, NULL vectors and other models. Cards include registration number, name, nullable industry/state and score. Unknown IDs return 404, pending vectors 409, bad limits 422, DB failures 503, and no matches 200 with an empty list. Liveness and readiness are separate. Readiness is a database/schema check, not a freshness guarantee.

## Data evidence and validation

Measured from the supplied 2,518-message feed using the implemented parser and actual RabbitMQ consumer, PostgreSQL/pgvector and API:

| Measure | Result |
|---|---:|
| Accepted deliveries per pass | 2,484 |
| Unique accepted message IDs | 2,421 |
| Rejected deliveries per pass | 34 |
| Final normalized company IDs | 2,000 |
| Struck-off rows | 8 |
| Rows without an embedding (hash run) | 39 |
| Second replay changes to company state | 0 |

Rejections: 5 broken JSON, 6 non-object payloads, 9 upserts without data, 7 missing/invalid source timestamps and 7 missing/invalid identifiers. The 39 pending rows have empty descriptions. Counts come from `eval/feed-validation.json`; `scripts/verify_feed.py` reproduces them and checks source-time winners, card availability and complete state equality after replay. The producer's original line hashing is preserved.

All 27 tests passed with disposable Postgres and RabbitMQ services (19 unit/failure-path tests and 8 integration tests). Tests cover parsing variants and bad input, normalized vectors, stale/equal ordering, tombstone/reactivation, duplicate concurrency, ID/body collisions, transactional rollback, embedding failure retention, ACK suppression on DB/DLQ failures, queue replay/DLQ delivery and API sorting/filtering/errors against real pgvector. Integration fixtures deliberately truncate a disposable database and skip unless explicitly configured.

## Optional deep dive: retrieval timing and operating signals

On this laptop's Docker Postgres, 100 sequential warm ASGI requests against the 2,000-row hash dataset measured p50 **4.22 ms**, p95 **11.52 ms**. This includes Python request handling and the real database round trip, but excludes HTTP/TLS transport and concurrent load. It is a smoke measurement, not a production SLA or 10× benchmark. Two complete feed passes plus these checks took 14.89 seconds. The script records the scope beside the measurements.

Consumer logs distinguish stored, duplicate, rejected and embedding-failed outcomes. Before production, add counters and latency histograms, queue age/lag, oldest source-event age, DLQ depth, NULL-vector backlog and age, pool saturation, and API error rate. Alert on sustained growing lag/backlog rather than single malformed events. Monitor readiness separately from event freshness. Current logs are operational breadcrumbs, not a deployed metrics/alert system.

## At 10× volume

First benchmark 20,000 realistic rows under concurrent request and ingestion load. Batch embedding and bounded parallel consumers can improve throughput; preserve transactional dedup and last-source-time ordering. Cache repeated descriptions by model+text. Cap batch memory and tune prefetch from measured CPU/DB capacity. Compare HNSW recall against this exact baseline, tune ef_search/iterative scans and filtering, then enable ANN only if latency requires it. Add a second vector column/table for atomic model rollouts. Consider read replicas and versioned result caching only after profiling, with explicit replication/freshness limits. Add a reviewed retention policy for dedup records and DLQ messages; deleting dedup keys changes replay guarantees.

## What's left and AI assistance

Human relevance labels and multilingual model comparison; concurrent/10× load tests; automated chaos/restart tests; metrics export and alert deployment; authentication/TLS for nonlocal deployment; bounded retry/quarantine for unexpected persistent DB errors; and a model-change migration workflow. Empty descriptions require source repair, not another model call. A single sequential consumer prioritizes correctness over throughput. Migration 001 is idempotent initialization; schema evolution needs versioned migrations. API startup requires a live DB. Local dev credentials are for loopback-only use.

Codex assisted with implementation, test execution, feed profiling and this documentation. The candidate should review and be able to explain all code. No elapsed human-work claim or recommendation-quality score is fabricated.

## Portal acceptance and small relevance review

Of the 39 active companies with empty descriptions, 35 have an industry and four lack both signals. Industry-only panels use registration number for stable ordering. For a described company, industry-only candidates fill unused slots after description matches. A full panel of four description matches leaves no fallback slots. Fallback cards carry a match basis and a null similarity score.

Codex reviewed the top four returned business descriptions for six deliberately selected queries across English and Malay. A relevant card offers the same core product or service. Shared location or industry alone earns zero. Each cell counts relevant cards out of four.

| Query ID | Business activity | Hash | BGE |
|---|---|---:|---:|
| SYN-001550 | Cafés in the Klang Valley | 4 | 3 |
| SYN-000645 | Road and drainage works | 4 | 4 |
| SYN-001694 | Boutique hotel | 4 | 4 |
| SYN-000908 | Frozen goods transport and storage | 4 | 4 |
| SYN-001935 | Dental clinic and orthodontics | 4 | 4 |
| SYN-001994 | Mobile phone and accessory retail | 4 | 4 |

Hash scored 24/24 and BGE 23/24. BGE found two Malay café descriptions for the English café query, then ranked a parcel courier (SYN-000700) fourth. Four queries returned exact wording matches for every slot under both models. This convenience sample supports retaining the offline hash default. Its repeated synthetic wording and AI judgments limit generalization to real portal users. No human relevance labels were collected.
