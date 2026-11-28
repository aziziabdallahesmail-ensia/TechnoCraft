# Backend architecture and operations

## Components and ownership

| Component | Responsibility |
| --- | --- |
| Docker PostgreSQL `public.training_transactions` | Immutable source records, including their original imperfections |
| Docker PostgreSQL `public.training_labels` | Merchant-day targets, independent of transaction arrivals |
| Debezium / Kafka Connect | Initial consistent snapshot, committed source changes, source offsets |
| Kafka | Seven-day retained source log; one partition per source topic in this deployment |
| Python consumer | Validation, deduplication, transformation, publication, manual offset commits |
| `pipeline` schema | Frozen preprocessing artifacts, canonical records, aliases, labels, event ledger, worker state |
| `feast_offline` schema | Versioned historical feature rows |
| `feast_online` schema | Feast-managed online feature values |
| `feast_registry` schema | Feast SQL registry and feature definitions |
| Web console (`frontend/`, nginx) | Operator UI; serves the React build and proxies `/api/*` to FastAPI on the private Compose network |
| FastAPI | Authenticated monitoring, merchant/transaction browsing, operational status and feature reads |
| SQLModel / Pydantic | Read-only monitoring queries over private pipeline tables and validated API contracts |

Source capture is allowlisted to the two public source tables, `pipeline.cdc_heartbeat`,
and `pipeline.debezium_signal`. Consumer subscriptions include only the two source
topics. Writing cleaned records or Feast values cannot cause another source event.
The publication and slot have their own names, scoped to this application.
The connector excludes the generated source `transaction_day` column from capture.
PostgreSQL logical replication omits generated columns; explicit exclusion also
keeps incremental snapshot queries aligned with Debezium's schema. The cleaner
derives the day from `transaction_date`.

## Module interactions

```mermaid
flowchart LR
    Source[PostgreSQL source tables] -->|logical replication| CDC[Debezium / Kafka Connect]
    CDC --> Kafka[Kafka topics]
    Kafka --> Worker[Preprocessing worker]
    Worker --> Pipeline[PostgreSQL pipeline tables]
    Worker --> Feast[Feast features]
    Pipeline --> Profiling[Profiling worker]
    Feast --> Detection[Detection worker / ML engine]
    Pipeline --> Detection
    Profiling --> Pipeline
    Detection --> Pipeline
    Detection --> Alerts[Alert dispatch / SMTP]
    UI[React console] -->|nginx /api proxy| API[FastAPI]
    API --> Pipeline
    API --> Feast
    API --> Assistant[Assistant / restricted views]
    Assistant --> Pipeline
```

1. Initialization creates schemas and registers the connector. Debezium snapshots the
   source tables, then captures committed changes into Kafka.
2. The preprocessing worker validates and deduplicates events, persists results in
   PostgreSQL, publishes features to Feast, and commits Kafka offsets after publication.
3. Profiling reads canonical data and publishes cluster snapshots. Detection consumes
   model-compatible features, publishes anomaly results and dispatches critical alerts.
4. The console calls authenticated FastAPI routes through nginx. Routes read pipeline
   results and features; the optional assistant uses restricted views for its queries.
   Detection may instead serve stored artifacts when `DETECTION_RESULTS_SOURCE=artifacts`.

## Chosen stack and rationale

| Technology | Role and reason for choosing it |
| --- | --- |
| PostgreSQL | Source, pipeline state and Feast storage in one transactional database; logical replication supports change capture and persisted state supports recovery. |
| Debezium, Kafka Connect and Kafka | Capture an initial snapshot and subsequent source changes, retain a replayable event stream, and decouple ingestion from processing. |
| Python, FastAPI, SQLModel and Pydantic | Share the data and ML ecosystem across workers and API; typed contracts validate requests while SQLModel separates monitoring queries from routes. |
| Feast | Version and serve consistent historical and online features for preprocessing and detection. |
| React, TypeScript, Vite and nginx | Provide a typed operator interface, a fast development server, and a single-origin `/api` proxy in the deployed console. |
| ML engine and tslearn | The anomaly engine produces merchant-day scores and explanations; separate tslearn profiling groups similar activity patterns without blocking API requests. |
| Docker Compose and uv | Run the local services in dependency order with persistent volumes; locked Python dependencies and separate worker images keep environments reproducible. |
| LangChain and Gemini (optional) | Support operational questions through guarded tools and restricted database views; see [assistant.md](assistant.md) for the access boundaries. |
| SMTP / Mailpit | Deliver critical anomaly notifications; local Mailpit captures development mail for inspection. |

The decision log records alternatives and conditions for revisiting key choices; see
[decision-log.md](decision-log.md).

## Local database and startup

Docker PostgreSQL is the default source and storage for pipeline state and all
Feast schemas. `postgres` starts with `wal_level=logical`, ten replication slots,
and ten WAL senders. PostgreSQL and Kafka retain data in separate named volumes.
Ports bind to localhost; internal service communication uses the private Compose
network and does not require internet IPv6.

Host `.env` connection strings use `127.0.0.1:55432/technocraft`. Compose application
services use `DOCKER_DATABASE_URL` at `postgres:5432/technocraft`, including the
replication connector. The configured PostgreSQL password is initialized once per
volume. No Supabase credentials or remote identity configuration are required.

Startup is PostgreSQL/Kafka → healthy Connect → one-shot `initialize` → API/worker → web console (after the API is healthy).
Initialization creates the schema and publication, loads official training CSVs
only into an empty source table, fits or reuses the immutable artifact, initializes
Feast, and registers the connector. Repeated initialization preserves data and
artifact definitions. The worker consumes the connector snapshot, then live inserts.
API liveness can precede completion of that initial backfill; inspect pipeline
status for readiness.

## Monitoring API

The operator-facing API is documented in [backend-api.md](backend-api.md). SQLModel
queries use read-only repeatable-read snapshots and do not create tables on HTTP
startup. The private `API_TOKEN` authenticates requests locally in constant time.
The HTTP service no longer depends on a hosted identity provider.

Anomaly/explanation interfaces serve the results of the AI engine in
`backend/src/technocraft_backend/ml/` (imported from the satim2 work). The engine
receives immutable, model-compatible Feast snapshots from the dedicated detection worker.
Completed merchant-days, episodes and grounded explanations publish atomically to PostgreSQL;
anomaly routes read the latest successful run. Official CSV evaluation still writes artifacts
and the submission; `DETECTION_RESULTS_SOURCE=artifacts` explicitly selects that rollback mode.
See [LIVE_DETECTION.md](LIVE_DETECTION.md) for scheduling, training-reference and recovery rules,
[models/ARCHITECTURE.md](models/ARCHITECTURE.md) and
[models/MODEL_REPORT.md](models/MODEL_REPORT.md) for the engine itself.

## Merchant profiling service

`profiling.py` shares the monitoring aggregation primitives and reads canonical
merchant/day data in one read-only repeatable-read snapshot. It fills a 30-day
calendar and computes exact-value KPIs. The API does not import tslearn or fit
models. Profile queries remain live without an additional aggregation pipeline.

`profiling_worker.py` runs separately every `PROFILING_INTERVAL_SECONDS` (300 by
default), immediately checks on startup, and skips unchanged fingerprints. It
defers fitting while ingestion is catching up. A session advisory lock per
preprocessing version prevents concurrent fitting; publication uses that same
connection so losing the lease cannot publish a competing snapshot. A separate
ten-second heartbeat stays responsive while DTW runs, and failures retry with
bounded backoff without discarding the last successful run.

`profiling_fit.py` uses tslearn 0.10.0: per-series mean/variance normalization,
DTW k-means with a two-day Sakoe–Chiba radius, three initializations and seed 42.
Candidates 2–6 are bounded by distinct patterns and available members; groups
with fewer than two members are rejected. DTW silhouette selects the best valid
candidate, with fewer groups preferred on ties. New (<30-day history), inactive,
and constant-count merchants remain unclustered. The latest day may be partial;
both API and console disclose this.

`pipeline.profiling_runs`, `profiling_clusters`, and `profiling_memberships` store
configuration, input fingerprints, quality, centroids, distances, and snapshot
series/KPIs. All rows publish atomically and follow existing private-schema RLS
and grants. Runs are immutable, version-scoped, and linked explicitly in group
URLs. Tables are additive bootstrap changes: no source or AI-artifact rewrite.
The worker's Docker target alone installs the locked `profiling` extra. Stop its
Compose service to disable fitting while continuing normal ingestion and reads.
Container entrypoints use `uv run --no-sync`: the image build installs the locked
environment, and startup never needs to rebuild the package or fetch dependencies.

## Preprocessing contract

Artifact fitting reads only `source_split='train'` from the database, excludes exact
duplicate/invalid records, and freezes the global median of observed finite amounts.
It also freezes sorted category vocabularies and an ordered feature schema. A saved
artifact version cannot be overwritten with a different checksum. Validation/model
experiments must fit artifacts within their training split rather than reusing an
artifact fitted on their validation period.

Processing retains negative/zero/large amounts, imputes missing amounts with the
frozen median, normalizes category text with NFC and trimming, and handles missing
and unknown categories explicitly. Quality flags stay metadata. Invalid required
fields or nonfinite amounts are quarantined. Exact-repeat fingerprints use the
original seven transaction fields before imputation; source rows remain unchanged.
The first processed member of a fingerprint group establishes its persisted
canonical transaction ID. Replays of the retained source log preserve that mapping.

The three categorical fields produce 22 one-hot indicators with the current training
vocabulary. Five calendar features are extracted: day of month, month, hour, minute,
second. Amount is passed through as the 28th numeric feature. Identifiers and labels
are not encoded into the feature vector. Unknown merchants need no vocabulary entry.

Some existing legacy imports omit `masked_pan` and the generated day column. Setup
adds the day projection without restoring card data. Card-free inputs use a null
card component in the fingerprint and carry `card_identifier_unavailable` metadata;
all six operational fields remain required. When a card identifier is supplied it
continues to distinguish otherwise identical rows. The official dataset retains
24,429 distinct records under either representation. If source identifier
availability changes, use a new preprocessing version rather than mixing identity
conventions in an existing processed version.

The source `transaction_date` is a PostgreSQL timestamp without timezone. Debezium's
MicroTimestamp integer represents that **wall clock**, not its actual UTC instant.
The decoder reconstructs the naive wall clock, localizes to Africa/Algiers, and only
then converts to UTC. Calendar features and label dates retain Algerian local time.

## Delivery and recovery

For each consumed batch, one PostgreSQL transaction persists canonical records,
source-to-canonical aliases, historical features, label records, and event outcomes.
Only finite/schema-valid feature values reach the store. After that transaction
commits, the worker publishes pending canonical feature rows using Feast PushSource
with `PushMode.ONLINE`, then records successful publication. Kafka offsets are
committed synchronously only after the entire batch reaches a terminal outcome.

Failure after the historical commit or online publication can cause redelivery.
Source/version keys, fingerprint uniqueness, and deterministic feature values make
these repetitions safe. There is no distributed exactly-once claim across Kafka,
PostgreSQL, and Feast. Invalid data is recorded with safe reason codes; it does not
block later valid records. Infrastructure failures keep offsets uncommitted and use
bounded exponential retry delays while maintaining Kafka polling.

One worker holds a PostgreSQL session advisory lock for the writer role; another
writer cannot start concurrently. A lost lock connection terminates the worker.
Source processing is insert-only (`r` snapshots and `c` creates). Unexpected updates
and deletes produce explicit quarantined events for review; correction propagation
is a later feature. Kafka tombstones are ignored.

### Restart

Restart the affected Compose service. Keep Kafka volumes, connector offsets, and the
replication slot. `snapshot.mode=initial` resumes its existing position rather than
resnapshotting on each restart. A consumer detects a committed offset that precedes
Kafka's earliest retained offset and stops rather than silently skipping the gap.

### Replay and new versions

Stop the normal worker before starting another writer. To replay retained records:

```bash
docker compose stop worker
docker compose run --rm worker uv run --frozen --no-dev technocraft replay --group satim-replay-001
```

Use a new group name for a new replay. Replaying the same preprocessing version
does not increase canonical record counts. Stop that replay when status shows zero
lag, then restart the normal worker. Its original offsets are unchanged.

For changed preprocessing, choose a new `PREPROCESSING_VERSION` and consumer group,
run `fit` and `feast-apply` using the new version, and start its consumer. Each version
has an independent historical table, Feast view/service, and processing ledger.

If retained Kafka records do not cover the required history, request an incremental
source snapshot **after the consumer for the target version is active**:

```bash
docker compose run --rm backend uv run --frozen --no-dev technocraft snapshot --confirm
```

This writes a Debezium `execute-snapshot` signal; Debezium re-emits current source
rows. It preserves the existing slot and connector offsets. Snapshot records for an
already completed version remain idempotent. This rebuild covers the current state
of the append-only source, not a reconstruction of deleted historical values.

### Publication repair

For an explicit local source-amount correction followed by a full rebuild, see
[database maintenance](database-maintenance.md). Source updates alone do not refresh
the insert-only processing ledger or existing features.

Ordinary failed publications resume automatically from pending historical rows.
If an operator deliberately clears Feast online tables while keeping the processing
ledger, repopulate from historical features using Feast materialization before
resuming service. Do not treat a completed processing ledger as a signal to erase
online storage.

## Monitoring and access

`GET /pipeline/status` returns connector/task states without error traces, consumer
lag by partition, earliest/committed/latest offsets, replication-slot activity and
retained WAL bytes, source/processed totals, pending publications, worker heartbeats,
and recent non-snapshot processing p95 latency. Backfill status is derived from
accounted source rows and ingested label counts. Compare heartbeat age to distinguish
a caught-up but stopped worker from an actively processing one.

Watch lag and retained WAL while the connector is disconnected. A lost replication
slot or discarded WAL requires an explicit snapshot/recovery decision; do not drop
slots as a routine restart procedure. Capture only the intended tables and size WAL
retention for the actual write rate and outage tolerance.

Masked card identifiers are present only in restricted source records and raw CDC
topics, where exact-repeat comparison needs them. They are absent from cleaned
tables, feature tables, API responses, and application logs. Kafka/Connect endpoints
are restricted to the local Docker network/loopback in this development setup.
Protect those interfaces, the retained Kafka volume, and the replication credentials
when deploying elsewhere. Do not expose internal schemas through the Data API.

## Conversational dashboard assistant

The global Q&A panel calls authenticated FastAPI assistant routes. LangChain's
`create_agent` uses `ChatGoogleGenerativeAI` and guarded SQL tools over dedicated
PostgreSQL views. A separate reader login and deterministic SQL validation enforce
read-only access; the normal application owner connection never executes generated
SQL. Gemini receives only bounded questions/context and approved operational results.
Chat scope is independent of dashboard filters and defaults to all history. See
[assistant.md](assistant.md) for configuration, privacy boundaries and limits.

## References

- [PostgreSQL logical replication configuration](https://www.postgresql.org/docs/16/logical-replication-config.html)
- [Debezium PostgreSQL connector](https://debezium.io/documentation/reference/stable/connectors/postgresql.html)
- [Feast PostgreSQL offline store](https://docs.feast.dev/reference/offline-stores/postgres)
- [Feast PostgreSQL online store](https://docs.feast.dev/reference/online-stores/postgres)
- [Feast PushSource](https://docs.feast.dev/reference/data-sources/push)
