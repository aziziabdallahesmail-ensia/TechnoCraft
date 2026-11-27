# SATIM Payment Anomaly Intelligence Platform

A full-stack platform for monitoring merchants' electronic payment activity:

- **`frontend/`**: SATIM Pulse operator console (React + Vite + Tailwind), served by nginx and linked to the backend's `/console` API.
- **`backend/`**: FastAPI + SQLModel API, plus a Debezium/Kafka → Python worker → Feast data pipeline.
- **PostgreSQL** (local Docker): source records, cleaned data, Feast offline/online stores and registry.
- **`data/`**: the official kickoff CSVs, imported automatically on first start.
- **AI engine** (`backend/src/technocraft_backend/ml/`): statistical evidence engine + deep-ensemble consensus that detects and explains anomalies; its results are served by the anomaly endpoints.

Everything runs locally with one command. No cloud account, external identity service or remote database is used.

```
TechnoCraft/
├── compose.yaml          # whole stack: postgres, kafka, connect, initialize, backend, worker, frontend
├── .env.example          # copy to .env (private; never committed)
├── data/                 # official CSVs (shared, read-only)
├── backend/              # Python project (uv): src/technocraft_backend, tests, db/bootstrap.sql, Dockerfile
│   ├── src/technocraft_backend/ml/   # AI engine (models, explanations, forecasting)
│   ├── notebooks/        # executed model benchmarks + figures
│   ├── artifacts/        # results of the last engine run (scores, incidents, model selection)
│   └── outputs/          # y_pred_anomalies.csv (prediction file)
├── frontend/             # SATIM Pulse console: src/, Dockerfile, nginx.conf
└── docs/                 # architecture, API guide, validation, Decision Log; docs/models/ = model reports
```

## 1. Run it

**Requirements:** Docker Engine with Docker Compose v2+. Nothing else is needed for the containers (Node and Python are only needed for local development).

```bash
cp .env.example .env        # first time only, then edit the two secrets (see below)
docker compose up -d --build --wait
```

Then open **http://127.0.0.1:8080**: the dashboard opens directly (nginx attaches the `API_TOKEN` from `.env` to every API call).

First-time `.env` setup: set `API_TOKEN` (at least 16 characters) and `POSTGRES_PASSWORD`, then put the same password in the five `*_DATABASE_URL` lines (URL-encoded if it has special characters). Generate values with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # API_TOKEN
python3 -c "import secrets; print(secrets.token_hex(16))"       # POSTGRES_PASSWORD
```

> The password is applied only when the PostgreSQL volume is **first created**. Changing it later in `.env` does not change the existing database. To start over, run `docker compose down -v`, which **deletes all local data**.

> On Ubuntu with the **snap** Docker package, the Compose command may be `docker-compose` or `snap run docker.compose` instead of `docker compose`.

What happens on start: PostgreSQL, Kafka and Kafka Connect start first. Then the one-shot `initialize` service creates the schema, imports the official training CSVs (only into an empty database), fits the preprocessing artifact, sets up Feast and registers the Debezium connector. It exits with code 0, which is expected. After that the API, the worker and the web console start. The worker then cleans and publishes the snapshot in the background. The header badge shows **Catching up** until this finishes (a few minutes), then **Live**. Expected totals once caught up: **24,582** source transactions, **24,429** clean transactions, **153** duplicates and **1,890** labels.

| Service | Address (localhost only) |
| --- | --- |
| **Web console** | **http://127.0.0.1:8080** |
| Backend API | http://127.0.0.1:8000 (also reachable as `/api/*` through the console) |
| PostgreSQL | `127.0.0.1:55432`, database `technocraft`, user `postgres` |
| Kafka / Kafka Connect | `127.0.0.1:59092` / `http://127.0.0.1:18083` |

Everyday commands:

```bash
docker compose ps -a                                  # service states
docker compose logs --tail=50 -f worker backend       # follow processing / API logs
docker compose stop                                   # stop, keep data
docker compose up -d --wait                           # resume
docker compose up -d --build --wait frontend          # rebuild only the web console
docker compose exec backend uv run --frozen --no-dev technocraft status   # pipeline counts
```

Data is kept in the Docker volumes `technocraft_postgres-data` and `technocraft_kafka-data` between runs.

## 2. Web console (SATIM Pulse): features

The web console is the **SATIM Pulse** operator interface (React + Vite + Tailwind + Recharts), served by nginx and linked to the TechnoCraft backend: every request goes to `/api/console/*`, authenticated with the same `API_TOKEN` as the rest of the API, which the nginx proxy attaches itself (no sign-in screen). The console endpoints (`backend/src/technocraft_backend/console.py`) serve the AI engine's **stored results**: the official CSVs cleaned by the engine, `backend/artifacts/` and `backend/artifacts/insights/`. They never write to PostgreSQL; the only write is operators' incident actions, kept in the engine's own SQLite file.

| Screen | What it shows | Console endpoints |
| --- | --- | --- |
| **Overview** | KPIs vs previous period, activity vs expected, **merchant × day anomaly heatmap** (click a cell to open that day's explanation), breakdowns | `/meta`, `/kpis`, `/series`, `/breakdown/{dim}`, `/heatmap` |
| **Triage queue** | Incidents (network or merchant) strictly ranked by priority, owner and first steps, replay at any past date, acknowledge / assign / note | `/incidents`, `/incidents/{id}/actions` |
| **Anomalies → day explanation** | Grounded EN/FR explanation, verification of every number against raw records, hourly activity vs a typical day, exact Shapley waterfall of the score, normal ranges, decision trace, expected-level formula, context chart; works for **any** merchant-day, flagged or not | `/anomalies`, `/anomalies/{merchant}/{date}` |
| **Merchants** | Health, status, sparkline, anomaly days; detail with KPIs, series, episodes, channels, hourly profile and **weekday × hour heatmap**, outlook | `/merchants`, `/merchants/{id}` |
| **Merchant brief** | Printable one-page health brief (EN/FR) | `/merchants/{id}/brief` |
| **Transactions** | Paginated, filterable explorer of cleaned records (no card numbers) | `/transactions` |
| **Root cause** | Network incidents, **channel × day rejection map**, **category × day volume map**, **channel × hour map** of the worst day, simultaneous anomalies | `/rootcause` |
| **Look ahead** | 7-day forecast with 80 % range, TreeSHAP drivers, alerts (after a full engine run) | `/forecast`, `/forecast/alerts` |
| **Model lab** | Pipeline, validation, PR curve, threshold sweep, ablations, alternatives, holdout, cleaning, detector importance, prediction-file hash | `/model` |
| **Ask the dashboard** | On-premise assistant in English, French and Darija, answering only from computed metrics with deep links | `/ask` |

Filters (period presets, dates, channel, category) and the light/dark theme are in the header. The token is kept in the browser tab only; sign out with the header button.

The detailed explanations and model-lab data in `backend/artifacts/insights/` are regenerated from the stored scores (no PyTorch needed) with:

```bash
cd backend
uv run --with-requirements requirements-ml.txt python -m technocraft_backend.ml.pipeline.export_insights
```

A full engine run (section below) rewrites the scores and also produces the forecasts for **Look ahead**.

### Anomaly screens and the AI engine

The anomaly screens show the results of the integrated **AI engine**: 32 anomaly episodes (82 flagged merchant-days), each with a criticality, an official anomaly type, a 0–1 score and a grounded explanation (observed vs usual level, contributing factors, recommended action). The engine is a statistical evidence engine with a deep-ensemble consensus (AutoEncoder, VAE, Transformer-AE, k-NN, MCD), selected in `backend/notebooks/` (held-out cross-validation F1 0.968 on 7 labelled training episodes). Details: [docs/models/MODEL_REPORT.md](docs/models/MODEL_REPORT.md) and [docs/models/TEST_METRICS.md](docs/models/TEST_METRICS.md).

The prediction file is **`backend/outputs/y_pred_anomalies.csv`** (711 rows, template order, 50 flagged). `GET /model` shows its SHA-256.

The containers serve the engine's stored results and do not need the ML packages. To re-run the engine (about 3 minutes, deterministic) and then serve the new results:

```bash
cd backend
uv run --with-requirements requirements-ml.txt python -m technocraft_backend.ml.pipeline.run
cd .. && docker compose up -d --build --wait backend
```

Other engine commands (from `backend/`, same `uv run --with-requirements requirements-ml.txt` prefix): `python -m technocraft_backend.ml.pipeline.evaluation` (model report), `python -m technocraft_backend.ml.pipeline.holdout` (held-out metrics), `pytest -q tests/ml` (engine guarantees, ~8 min). Re-execute the notebooks (~1.5 h) with `uv run --with-requirements notebooks/requirements.txt jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=3600 notebooks/0*.ipynb`.

## 3. Development

**Frontend** (hot reload, proxies `/api` to the backend on port 8000):

```bash
docker compose up -d --wait backend worker   # backend stack running
cd frontend && npm install && npm run dev     # http://localhost:5173 (VITE_PROXY_TARGET=http://127.0.0.1:8001 if API_PORT=8001)
npm run build                                 # type check + production build
```

**Backend** (Python 3.12 + uv; run from `backend/`):

```bash
cd backend
uv sync --frozen
uv run pytest -q -m 'not e2e'
uv run ruff check src tests && uv run ruff format --check src tests
```

To run the API on the host instead of in Docker: `docker compose stop backend`, then from `backend/` run `uv run --env-file ../.env technocraft serve`. The CSVs are found in the root `data/` folder automatically; override with `TECHNOCRAFT_DATA_DIR`.

Database integration tests need `TEST_DATABASE_URL` pointing to a disposable PostgreSQL database named `technocraft_test*`. The opt-in end-to-end test needs `E2E_DATABASE_URL` pointing to a disposable `technocraft_e2e*` database. Both refuse other database names. See [validation](docs/validation.md) for details.

## 4. Configuration (`.env`)

| Variable | Purpose |
| --- | --- |
| `API_TOKEN` | Operator/API credential (≥ 16 chars). The console's proxy sends it on the operator's behalf. |
| `POSTGRES_PASSWORD`, `POSTGRES_DB` | Local PostgreSQL credentials (applied when the volume is created) |
| `DOCKER_DATABASE_URL` | Connection used by all containers (`postgres:5432`) |
| `DATABASE_URL`, `SETUP_DATABASE_URL`, `CDC_DATABASE_URL`, `API_DATABASE_URL` | Host-side connections (`127.0.0.1:55432`) for running the backend outside Docker |
| `WEB_PORT`, `API_PORT`, `POSTGRES_PORT`, `KAFKA_PORT`, `CONNECT_PORT` | Host port overrides (defaults 8080, 8000, 55432, 59092, 18083) |
| `CORS_ORIGINS` | Only needed if a browser calls the API directly. The bundled console uses its `/api` proxy instead. |
| `PREPROCESSING_VERSION`, `KAFKA_*`, `DEBEZIUM_*` | Pipeline versioning and stream names (defaults are fine) |

## 5. Backend API

`GET /healthz` is public. Every other endpoint needs `Authorization: Bearer <API_TOKEN>`.

| Endpoint | Result |
| --- | --- |
| `GET /auth/me` | Authenticated operator identity |
| `GET /dashboard/summary` · `/dashboard/trends` · `/dashboard/breakdown` | KPIs with period comparison · zero-filled daily/hourly series · grouped metrics |
| `GET /merchants`, `GET /merchants/{id}` | Merchant directory and detail |
| `GET /transactions`, `GET /transactions/{id}` | Clean transaction browsing, and source-ID resolution (duplicates and quarantine) |
| `GET /transactions/{id}/features` | Processing state, quality flags and Feast features |
| `GET /filters`, `GET /data/status` | Filter values, coverage, freshness |
| `GET /anomalies`, `/anomalies/{id}`, `/anomalies/{id}/explanation` | AI-engine anomaly episodes and their grounded explanations |
| `GET /model` | Selected model, held-out test metrics, prediction-file SHA-256 |
| `GET /model/lab`, `GET /insights/status` | Model card, benchmark, validation, cleaning; what insights are available |
| `GET /anomalies/{id}/xai` | Engine explainability per day: Shapley breakdown, decision trace, normal ranges |
| `GET /triage?as_of=` | Ranked incident queue (replayable) |
| `GET /network/incidents` | Network-wide incidents and simultaneous anomalies per day |
| `GET /forecast?target=&merchant_id=` | 7-day forecast with 80 % range, drivers, backtest (503 until a full engine run) |
| `GET /merchants/{id}/brief` | One-page merchant health brief |
| `GET /pipeline/status`, `GET /features/schema` | Pipeline health, feature schema |

Filters, metric definitions and conventions are in [the API guide](docs/backend-api.md). Architecture, recovery and the Decision Log are in [docs/](docs/).

## 6. Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Set POSTGRES_PASSWORD in .env` (or similar) on `up` | `.env` is missing or incomplete. Copy `.env.example` and fill it in. |
| Console says "Monitoring service unreachable" | Check `docker compose ps -a` and `docker compose logs backend`. |
| Badge stays **Catching up** / totals still growing | Normal during the first import. Watch `docker compose logs -f worker` or the Pipeline status page. |
| Console shows `401 The backend rejected the API token` | The frontend and backend got different `API_TOKEN` values. Rebuild/restart both: `docker compose up -d --wait`. |
| Database password errors after editing `.env` | The volume keeps its original password. Restore it, or reset with `docker compose down -v` (**deletes all data**). |
| Port already in use | Set `WEB_PORT` / `API_PORT` / … in `.env`. |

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
