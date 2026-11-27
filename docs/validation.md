# Verification record

Verified on 2026-11-27 using Python 3.12.14, uv 0.12.5, and the locked dependencies.
The current deployment is local Docker PostgreSQL, Kafka, Connect, initializer,
FastAPI, and the feature worker. No hosted database or identity service is used.

## Local deployment

- `docker compose up -d --build --wait` built the application image, created fresh
  application-owned volumes, completed initialization, and started healthy local
  services. The generated `.env` uses local host/container URLs and a local database
  password. Its API token was preserved, permissions are 0600, and Git ignores it.
- PostgreSQL 16.6 reports `wal_level=logical`, ten available replication slots, and
  replication permission. The main connector uses `postgres:5432/technocraft`
  directly over the Compose network; the host uses `127.0.0.1:55432`.
- The official training CSVs were imported once into the fresh local database:
  **24,582 source transactions**, **1,890 source labels**, and **35 merchants**.
  No remote records or remote schema settings were changed during this migration.
- Debezium's initial snapshot and the worker accounted for **24,429 canonical
  transactions**, **153 duplicates**, and **1,890 ingested labels**, with zero pending
  publications. Connector/task state is RUNNING and consumer lag is zero.
- The immutable artifact has 28 features and checksum
  `8b0fb678f4ac4f1215ff8cff040cc85016254340730b849d82e5cd091f8960dd`.
- Real HTTP requests returned 200 for summary, trends, breakdowns, merchant and
  transaction lists, filter options, data status, transaction detail, and feature
  retrieval. Missing credentials returned 401. Product responses excluded card
  identifiers. Full-period summary, trend, and breakdown amounts agree exactly.
- A canonical transaction's Feast online values contain all 28 fields and the same
  amount as its API transaction record. The online, offline, and registry stores
  all use the local PostgreSQL database.
- Supabase settings, keys, and remote URLs were removed from `.env`, Compose, and
  application authentication. API authentication uses the existing private local
  token without network calls. The prior hosted-auth-only crypto dependency was
  removed; any remaining JWT library is a transitive Feast dependency.

## Regression tests

- **46 unit/PostgreSQL integration tests passed**; the separate E2E test is opt-in.
  The only warning is an upstream Starlette TestClient/httpx deprecation notice.
- Tests cover categorical encoding, amount policies, immutable artifacts,
  deduplication and replay effects, publication-failure recovery, Feast historical/
  online parity, SQLModel metrics/filters/pagination, local authentication, privacy,
  inactive merchants/days, timezone boundaries, input validation, and data freshness.
- Initialization was exercised twice in a disposable `technocraft_test` database;
  source counts and artifact checksum were unchanged on the second run.
- Legacy card-free imports still work: setup adds the missing generated date
  without restoring card identifiers, and all official rows preserve the same
  fitted artifact. Compatibility tests use only disposable local databases.
- The default database integration suite rejects names outside `technocraft_test*`.
  E2E verification rejects non-local databases and names outside `technocraft_e2e*`,
  and assigns a separate Kafka/connector/slot namespace derived from its database.

## End-to-end and restart checks

- The separate E2E test passed in 111.23 seconds using its own disposable database,
  connector, replication slot/publication, topics, and consumer groups. It shared
  infrastructure with the running main stack without appending fixtures to the
  main source tables.
- The snapshot accounted for 24,583 records including one concurrent arrival,
  producing 24,430 canonical rows and all 1,890 labels in the test database.
- Five commit-to-Feast timings were **1.015, 1.215, 1.013, 1.013, and 1.012 seconds**,
  all below the five-second target.
- A hard-killed worker resumed, processed the downtime arrival, and a fresh Kafka
  group replayed retained events without increasing canonical feature counts.
- A second `docker compose up -d --wait` reapplied the final environment and
  completed initialization using the existing source records and frozen artifact.
  The main database retained its original source counts and published features.

## Persistent storage and limits

The main deployment owns `technocraft_postgres-data` and `technocraft_kafka-data`.
Existing unrelated databases, older test volumes, and the prior hosted project
were preserved. Verification arrival fixtures are confined to a separate E2E
PostgreSQL database and never appended to the main source or CSV files.

This is a single-broker local deployment with loopback-only published ports.
Anomaly interfaces serve the integrated AI engine's stored results (32 episodes,
82 flagged merchant-days, 50 flagged test days in `backend/outputs/y_pred_anomalies.csv`).
Engine metrics and benchmarks are recorded in [models/TEST_METRICS.md](models/TEST_METRICS.md)
and the notebooks. Beyond Detection extensions ship inside `technocraft_backend.ml`
but are not exposed by this API.
