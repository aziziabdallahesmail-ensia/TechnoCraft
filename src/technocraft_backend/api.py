"""Backend-only authenticated status and feature retrieval endpoints."""

import secrets
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings
from .db import Store
from .feature_store import Features


def create_app(settings: Settings | None = None, *, store=None, features=None) -> FastAPI:
    settings = settings or Settings.from_env()
    own_store = store is None
    database = store or Store(settings.database_url)
    feature_client = features

    @asynccontextmanager
    async def lifespan(app):
        nonlocal feature_client
        if own_store:
            database.open()
        if feature_client is None:
            artifact = database.artifact(settings.version)
            feature_client = Features(settings.database_url, artifact)
        yield
        if own_store:
            database.close()

    app = FastAPI(
        title="SATIM Feature Backend",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    bearer = HTTPBearer(auto_error=False)

    def authenticate(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ):
        if credentials is None or not secrets.compare_digest(
            credentials.credentials.encode(), settings.api_token.encode()
        ):
            raise HTTPException(status_code=401, detail="Invalid backend credentials")

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/pipeline/status", dependencies=[Depends(authenticate)])
    def status():
        try:
            result = database.status(settings.version)
            from .monitoring import kafka_lag, replication_slot

            result["consumer_lag"] = kafka_lag(settings)
            result["replication_slot"] = replication_slot(database, settings.slot_name)
            import httpx

            try:
                response = httpx.get(
                    f"{settings.connect_url}/connectors/{settings.connector_name}/status", timeout=2
                )
                response.raise_for_status()
                payload = response.json()
                result["connector"] = {
                    "state": payload.get("connector", {}).get("state"),
                    "tasks": [
                        {"id": task["id"], "state": task["state"]}
                        for task in payload.get("tasks", [])
                    ],
                }
            except Exception:
                result["connector"] = {"state": "unavailable"}
            accounted = sum(result["records"].values())
            result["unprocessed_source_transactions"] = max(
                0, result["source_transactions"] - accounted
            )
            result["backfill_state"] = (
                "caught_up"
                if accounted == result["source_transactions"]
                and result["ingested_labels"] == result["source_labels"]
                and not result["pending_publications"]
                else "catching_up"
            )
            return result
        except Exception:
            raise HTTPException(status_code=503, detail="Pipeline status unavailable") from None

    @app.get("/features/schema", dependencies=[Depends(authenticate)])
    def schema():
        return database.artifact(settings.version).schema()

    @app.get("/transactions/{transaction_id}/features", dependencies=[Depends(authenticate)])
    def transaction(transaction_id: int):
        try:
            result = database.transaction_result(settings.version, transaction_id)
            if result is None:
                raise HTTPException(status_code=404, detail="Transaction not processed")
            result["version"] = settings.version
            result["features"] = None
            if result["published_at"]:
                result["features"] = feature_client.online(result["canonical_id"])
            return result
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=503, detail="Feature retrieval unavailable") from None

    return app
