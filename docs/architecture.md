# Architecture

The platform separates source ingestion and feature preparation (`backend/pipeline`),
modeling and product intelligence (`backend/ai`), HTTP endpoints
(`backend/app/api`), and the user interface (`frontend/src`). Raw CSV inputs are
read-only and excluded from version control. Derived tables are persisted locally
as Parquet and DuckDB artifacts under `data/processed/`.

The current API exposes only a health check. Routers, model components, evaluation,
and frontend areas are scaffolded but not yet wired to production behavior.
