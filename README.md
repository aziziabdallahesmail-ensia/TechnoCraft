# SATIM Backend

Local **FastAPI + SQLModel + Pydantic** backend using **uv**, Docker PostgreSQL,
**Debezium + Kafka**, and **Feast**. Source records, processing state, historical
features, online features, and the feature registry all live in Docker PostgreSQL.
No Supabase account, API keys, external identity service, or IPv6 connection is
required.

The connector takes an initial database snapshot and captures new committed
transactions. The worker validates, cleans, deduplicates, produces 28 features,
and publishes them to Feast. Labels remain independent merchant-day records.
The API serves metrics, trends, breakdowns, merchants, transactions, and pipeline
status. Anomaly endpoints serve the results of the integrated **AI engine**
(statistical evidence engine + deep-ensemble consensus, imported from the satim2
work): 32 anomaly episodes with grounded EN/FR explanations, plus the prediction
file `outputs/y_pred_anomalies.csv`. See [AI engine and notebooks](#ai-engine-and-notebooks).

## Start the complete local stack

Requirements: Docker Engine and Docker Compose v2 or newer. Python development
uses uv and Python 3.12. The configured `.env` is private and ignored by Git.
When starting from a new checkout, copy `.env.example` to `.env` and replace
`POSTGRES_PASSWORD` and `API_TOKEN`; use the same URL-encoded database password in
the connection strings. Keep your existing configured `.env` when restarting.

```bash
docker compose up -d --build --wait
```

PostgreSQL starts with logical replication enabled. After PostgreSQL and Connect
are healthy, the one-shot `initialize` service creates the schema/publication,
imports the official training files only if the source table is empty, fits or
reuses the frozen preprocessing artifact, initializes Feast, and registers the
connector. The HTTP API and worker start only after initialization succeeds.
Repeating the command reuses source data, the artifact, connector offsets, and
persistent volumes. `initialize` exiting with code 0 is expected.

The initial snapshot continues in the background after the API becomes healthy.
Once caught up, the expected training counts are **24,582 source transactions**,
**24,429 canonical cleaned transactions**, **153 duplicates**, and **1,890 labels**.
The provided CSVs are the source for the local database; no remote database is
contacted or changed. The unlabelled test CSV is not automatically imported.

| Service | Host address |
| --- | --- |
| Backend | `http://127.0.0.1:8000` |
| PostgreSQL | `127.0.0.1:55432`, database `technocraft`, user `postgres` |
| Kafka | `127.0.0.1:59092` |
| Kafka Connect | `http://127.0.0.1:18083` |

All exposed ports bind to localhost. Container-to-container connections use
`postgres:5432`, `kafka:9092`, and `connect:8083` on the private Compose network.

```bash
docker compose ps -a
docker compose logs --tail=40 initialize worker
docker compose exec backend uv run --frozen --no-dev technocraft status
```

`GET /healthz` is unauthenticated process liveness. Other endpoints require
`Authorization: Bearer <API_TOKEN>`. For a credential-safe status check on the host:

```bash
uv run --env-file .env python - <<'PYTHON'
import os
import httpx
response = httpx.get(
    "http://127.0.0.1:8000/pipeline/status",
    headers={"Authorization": "Bearer " + os.environ["API_TOKEN"]},
    timeout=15,
)
response.raise_for_status()
print(response.json())
PYTHON
```

## Configuration

| Variable | Purpose |
| --- | --- |
| `POSTGRES_PASSWORD` | Password used when creating the local PostgreSQL volume |
| `POSTGRES_DB` | Local database name, default `technocraft` |
| `DATABASE_URL` | Host-side runtime connection at `127.0.0.1:55432` |
| `SETUP_DATABASE_URL` | Host-side schema owner connection |
| `CDC_DATABASE_URL` | Host-side direct replication preflight connection |
| `API_DATABASE_URL` | Host-side HTTP database connection |
| `DOCKER_DATABASE_URL` | Internal `postgres:5432` connection used by all Compose application services |
| `API_TOKEN` | Private API credential; preserved during this migration |
| `CORS_ORIGINS` | Optional comma-separated exact browser origins |
| `POSTGRES_PORT`, `API_PORT`, `KAFKA_PORT`, `CONNECT_PORT` | Optional host-port overrides |

The actual `.env` contains generated local database credentials and no Supabase
credentials. Host URLs and `DOCKER_DATABASE_URL` refer to the same database with
different hostnames/ports. Local development uses `sslmode=disable` on loopback
and the private Docker network. PostgreSQL passwords are initialized when the
volume is first created; changing only `.env` does not change an existing role's
password. Keep the database password and all URL passwords consistent.

Docker volumes `technocraft_postgres-data` and `technocraft_kafka-data` preserve
records, features, source offsets, and connector state. Stop and resume with:

```bash
docker compose stop
docker compose up -d --wait
```

For schema/data recovery and explicit reprocessing, see
[architecture and recovery](docs/architecture.md). For a connector preflight:

```bash
docker compose exec backend uv run --frozen --no-dev technocraft preflight
```

## API

| Endpoint | Result |
| --- | --- |
| `GET /healthz` | Process liveness |
| `GET /auth/me` | Authenticated local backend identity |
| `GET /pipeline/status` | Processing totals, backfill state, lag, worker, connector, and replication slot |
| `GET /features/schema` | Ordered features, category mappings, and artifact checksum |
| `GET /transactions/{id}/features` | Processing state, canonical ID, quality flags, and Feast features |
| `GET /dashboard/summary` | Current/previous metrics and percentage changes |
| `GET /dashboard/trends` | Zero-filled daily/hourly activity |
| `GET /dashboard/breakdown` | Metrics grouped by merchant, category, channel, or status |
| `GET /merchants`, `GET /merchants/{id}` | Merchant directory and detail |
| `GET /transactions`, `GET /transactions/{id}` | Canonical transaction browsing and source-ID resolution |
| `GET /filters`, `GET /data/status` | Filter values, coverage, and freshness |
| `GET /anomalies` | AI-engine anomaly episodes (score, type, criticality, period) |
| `GET /anomalies/{id}`, `GET /anomalies/{id}/explanation` | One episode and its grounded EN/FR explanation |
| `GET /model` | Selected model, held-out test metrics, submission hash |

Card identifiers and credentials are excluded from product responses. An unknown
or unprocessed transaction ID returns 404; duplicate IDs resolve to the canonical
record. See [the API guide](docs/backend-api.md) for filters and metric definitions.

## AI engine and notebooks

| Path | Contents |
| --- | --- |
| `src/technocraft_backend/ml/` | AI engine: cleaning, features, evidence engine, deep-ensemble consensus (AutoEncoder, VAE, Transformer-AE, k-NN, MCD), fusion/decision, explanations, forecasting and other extensions |
| `notebooks/` | The four benchmark/generalisation notebooks, already executed, with `figures/` |
| `artifacts/` | Results of the last run: merchant-day scores, incidents, model selection, evaluations |
| `outputs/y_pred_anomalies.csv` | Prediction file (711 rows, same order as the template) |
| `docs/models/` | Model report, test metrics, engine architecture, decision log, PDF reports |
| `requirements-ml.txt` | Extra packages needed to re-run the engine (torch, scikit-learn, LightGBM, …) |

The Docker stack serves the stored results and does not need the ML packages.
To re-run the engine on the host (about 3 minutes; deterministic), then rebuild
so the containers serve the new results:

```bash
uv run --with-requirements requirements-ml.txt python -m technocraft_backend.ml.pipeline.run
docker compose up -d --build --wait
```

Other engine commands, all from the repository root with the same `uv run --with-requirements requirements-ml.txt` prefix:

```bash
python -m technocraft_backend.ml.pipeline.evaluation   # artifacts/evaluation.json + docs/models/MODEL_REPORT.md
python -m technocraft_backend.ml.pipeline.holdout      # held-out TEST metrics -> docs/models/TEST_METRICS.md
pytest -q tests/ml                                     # engine guarantees (~8 min)
```

To re-execute the notebooks (about 1.5 hours):

```bash
uv run --with-requirements notebooks/requirements.txt jupyter nbconvert --to notebook --execute --inplace \
  --ExecutePreprocessor.timeout=3600 notebooks/0*.ipynb
```

## Python development and verification

```bash
uv sync --frozen
uv run pytest -q -m 'not e2e'
uv run ruff check src tests
uv run ruff format --check src tests
```

This workspace uses `.venv-backend` for backend development; prefix uv commands
with `UV_PROJECT_ENVIRONMENT=.venv-backend` to preserve the existing data environment.
To run the API directly on the host, stop its container and keep the other services
running:

```bash
docker compose stop backend
uv run --env-file .env technocraft serve
```

Database integration tests require `TEST_DATABASE_URL` pointing to a disposable
PostgreSQL database named `technocraft_test*`. They reset only that test database's
application schemas and source tables; never use the main `technocraft` database.
For example, the isolated test container in this workspace exposes port 55439.

The opt-in end-to-end test requires a **disposable** local database named
`technocraft_e2e*`, with no worker already running against that test database.
It can share the local PostgreSQL server, Kafka broker, and Connect service:
the test derives unique topic/group/connector/slot/publication names from its
own database name, so it cannot consume or overwrite the main pipeline's state.
Create the disposable database with `createdb` or use a separate Compose project.

Set `E2E_DATABASE_URL` to that database's localhost connection, then run:

```bash
uv run pytest -q -s tests/test_e2e.py
```

Kafka and Connect default to localhost ports 59092 and 18083. Override
`E2E_KAFKA_BOOTSTRAP_SERVERS` and `E2E_KAFKA_CONNECT_URL` when using a separate
Compose project. The test checks the official snapshot, concurrent inserts,
live latency, hard restart, and Kafka replay. It rejects non-local databases
and names outside `technocraft_e2e*`; all arrival fixtures remain in that
separate database. Remove its test connector/slot before deleting its database.

See [verification results](docs/validation.md) and the
[Decision Log](docs/decision-log.md) for recorded checks and design choices.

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
