# SATIM Backend

Python/FastAPI backend using **uv**, **Debezium + Kafka**, and **Feast**. The normal
data source and feature storage are your existing Supabase PostgreSQL database.
Docker PostgreSQL is an optional, isolated local development/test profile.

The connector snapshots the source tables once, then captures committed inserts.
The worker validates, cleans, deduplicates, builds 28 transaction features, writes
historical features to PostgreSQL, and publishes online features through Feast.
Labels remain merchant-day records and never become input features.

## Run against your Supabase database

Requirements: Docker Compose v2, and a Supabase direct PostgreSQL endpoint reachable
from Docker. Python development uses uv and Python 3.12. Direct Supabase endpoints
use IPv6 by default, so both the backend host and its containers need IPv6 access
unless the project's paid IPv4 add-on is enabled.

1. Keep your existing untracked `.env`, or create one from `.env.example` when
   starting fresh. Set a private `API_TOKEN` and replace
   all three database connection strings with your Supabase connection details.
   `DATABASE_URL` is the backend login, `SETUP_DATABASE_URL` is the schema owner/admin
   login, and `CDC_DATABASE_URL` is the replication login. URL-encode passwords and
   use `sslmode=require` (or `verify-full` with a mounted certificate). Supabase API
   project URLs and API keys do not replace PostgreSQL connection strings.
2. Start Kafka and Connect, then run `preflight`. Continue with setup and feature
   initialization only after it reports `"ready": true`:

```bash
docker compose build backend worker
docker compose up -d --wait kafka connect
docker compose run --rm backend uv run --frozen --no-dev technocraft preflight
docker compose run --rm backend uv run --frozen --no-dev technocraft setup
docker compose run --rm backend uv run --frozen --no-dev technocraft fit
docker compose run --rm backend uv run --frozen --no-dev technocraft feast-apply
docker compose run --rm backend uv run --frozen --no-dev technocraft connector
docker compose up -d backend worker
```

Setup preserves existing records, removes the old transaction-to-label foreign
key, and tags existing transactions as training data only when first adding the
split column. New inserts default to `live`; explicitly set `source_split='test'`
when importing the official test transactions. Do not run `load-data` against a
database that already has the training transactions.

`preflight` checks logical replication and the replication login. It makes no
changes. Supabase's PostgreSQL version controls whether a dedicated replication
login can be granted replication permission; see the
[Supabase replication guide](https://supabase.com/docs/guides/database/replication/manual-replication-setup).
The connector requires a direct database endpoint, not the connection pooler.

### Connection troubleshooting

- A successful Supabase API request verifies API access. It does not verify the
  PostgreSQL password, replication privileges, or Debezium connectivity.
- If the database hostname resolves only to IPv6 and the connection fails with
  `Network unreachable` (`ENETUNREACH`, Linux errno 101), provide an IPv6-capable
  network/host or enable the project's
  [paid IPv4 add-on](https://supabase.com/docs/guides/platform/ipv4-address).
  Authentication cannot be checked until the database endpoint is reachable.
- Shared and dedicated poolers do not support logical replication; changing to a
  pooler URL cannot restore Debezium capture. See the
  [manual replication FAQ](https://supabase.com/docs/guides/database/replication/manual-replication-faq).

The latest workspace verification confirmed hosted API access and source counts,
but direct PostgreSQL ingestion is currently blocked by IPv6 reachability. See
[verification results](docs/validation.md) for the exact checks and remaining work.

Setup creates NOLOGIN groups `technocraft_runtime` and `technocraft_cdc`. Grant the
runtime group to your backend login. For a dedicated replication login, grant the
CDC group and the replication permission supported by your Supabase version. The
setup login needs DDL/publication privileges. Backend feature retrieval uses only
the runtime privileges after `feast-apply`; keep setup credentials out of frontend
code. All internal schemas are private and public source tables have RLS enabled.

The development Compose file binds its exposed ports to localhost. Its single
broker is a development deployment; broker replication and authenticated network
access belong in a production deployment configuration.

## Optional fully local run

Keep the local database URLs from `.env.example`, replace `API_TOKEN`, and run:

```bash
docker compose build backend worker
docker compose --profile local up -d --wait postgres kafka connect
docker compose run --rm backend uv run --frozen --no-dev technocraft setup
docker compose run --rm backend uv run --frozen --no-dev technocraft load-data
docker compose run --rm backend uv run --frozen --no-dev technocraft fit
docker compose run --rm backend uv run --frozen --no-dev technocraft feast-apply
docker compose run --rm backend uv run --frozen --no-dev technocraft connector
docker compose up -d backend worker
```

`load-data` imports the two official training CSVs transactionally, preserves
repeated rows, and refuses to append a second transaction-file copy. The expected
backfill is 24,582 source rows, 24,429 canonical cleaned rows, and 1,890 daily labels.
Named Docker volumes preserve PostgreSQL data and Kafka records/connector offsets.
`docker compose stop` stops services while preserving those volumes.

## API

The API listens on `http://localhost:8000`. Send `Authorization: Bearer <API_TOKEN>`
for each protected endpoint:

| Endpoint | Result |
| --- | --- |
| `GET /healthz` | Process liveness; does not claim pipeline readiness |
| `GET /pipeline/status` | Source/processed counts, publication progress, lag, slot WAL, worker and connector state |
| `GET /features/schema` | Ordered feature names/types, category mapping, immutable artifact checksum |
| `GET /transactions/{id}/features` | Processing state, canonical ID, quality flags, and Feast online features |

An unprocessed ID returns 404. Pending/quarantined records have no feature values.
Duplicate source IDs resolve to the same canonical transaction. Card identifiers
are never returned. Connector errors are summarized without their configuration
or stack traces, which could contain credentials.

## Python development and tests with uv

```bash
uv sync --frozen
uv run pytest -q
uv run ruff check src tests
uv run ruff format --check src tests
```

Database tests are skipped unless `TEST_DATABASE_URL` points to a disposable
database whose name begins with `technocraft_test`. These tests reset that database's
application schemas and source tables. For example, create `technocraft_test` in an
isolated PostgreSQL container, then run:

```bash
TEST_DATABASE_URL='postgresql://postgres:password@localhost:5432/technocraft_test?sslmode=disable' uv run pytest -q -m 'not e2e'
```

The opt-in end-to-end test expects the fresh **local Compose profile** above, before
loading data/starting the application. It creates the schema, imports the official
data, starts a worker, and checks snapshot coverage, concurrent inserts, latency,
hard restart, and Kafka replay. It only accepts localhost port 55432:

```bash
E2E_DATABASE_URL='postgresql://postgres:local_development_only@127.0.0.1:55432/postgres?sslmode=disable' uv run pytest -q -s tests/test_e2e.py
```

When running the Python backend on the host, use host-reachable database URLs,
`KAFKA_BOOTSTRAP_SERVERS=localhost:59092` and
`KAFKA_CONNECT_URL=http://localhost:18083`. Load environment configuration with
`uv run --env-file .env technocraft ...`. The Compose defaults use service hostnames
and are intended for commands executed inside its containers.

See [architecture and recovery](docs/architecture.md) and the
[Decision Log](docs/decision-log.md) for processing rules and operational details.

---

# Payment Anomaly Intelligence: Data & Submission Guide

## 1. Files Provided at Kickoff

| File | Rows | Period & Contents |
| --- | --- | --- |
| `X_train_transactions.csv` | 24,582 | Transactions, `1 Sep – 24 Oct 2026` (`35` merchants) |
| `y_train_labels.csv` | 1,890 | Daily training labels: `merchant_id, date, is_anomaly, anomaly_type` |
| `X_test_transactions.csv` | 8,790 | Unlabelled test transactions, `25 Oct – 13 Nov 2026` (`20` days) |
| `y_pred_template.csv` | 711 | Unified test submission template (`merchant_id, date, is_anomaly, anomaly_score`) |

Each label describes a **merchant's activity on a calendar day**, not an individual transaction.

**Important:** `X_test_transactions.csv` is unlabelled and may include anomaly patterns, holiday effects, cross-merchant incidents, and newly onboarded merchants that never appear in `y_train_labels.csv`.

## 2. Unified Submission Format (At Code Freeze)

Your final deliverable combines your working platform with your unified test prediction CSV:

1. **Running Web Platform (`D1`–`D4`):** Frontend + backend + integrated AI model (+ any value-add extensions) with a `README` allowing the technical evaluation team to run everything locally without your assistance.
2. **Filled Prediction File (`y_pred_anomalies.csv`):** Copied from `y_pred_template.csv` and populated programmatically by your backend:
   - `merchant_id`, `date`: keep exact template rows (`711` rows) unchanged.
   - `is_anomaly`: `1` if your model flags that merchant-day, else `0`.
   - `anomaly_score`: continuous numeric score (higher = more anomalous; required for ranking evaluation).
3. **Business Pack (`D5`):** `B1`–`B4` + justification of any value-add extensions.

## 3. Rules

- **No hand-edited predictions or test hardcoding:** The IT evaluation team will re-run your backend pipeline on `X_test_transactions.csv` to verify it deterministically reproduces `y_pred_anomalies.csv` and your dashboard results.
- **Official data only:** Do not substitute self-generated datasets.
- **Operational anomalies, not fraud:** Never use "fraud" labels or wording anywhere in the platform.
