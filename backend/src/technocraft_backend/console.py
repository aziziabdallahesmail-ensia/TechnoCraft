"""Operator console API: the satim web console's endpoints, served by TechnoCraft.

Mounted under ``/console`` inside the authenticated monitoring router, so every call needs
the TechnoCraft ``API_TOKEN``. Data comes from the AI engine's stored results through
``ml.stored.StoredStore`` (cleaned official CSVs + artifacts); PostgreSQL, Kafka and Feast
are not touched. The only write is the operators' incident actions (acknowledge, assign,
note), kept in the engine's own SQLite file (``SATIM_DB``), never in the monitoring database.
"""

from __future__ import annotations

import math
import threading
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from .ml.extensions.assistant import Assistant
from .ml.extensions.brief import merchant_brief
from .ml.stored import StoredStore, get_store

router = APIRouter(prefix="/console", tags=["console"])

_assistant: Assistant | None = None
_lock = threading.Lock()

DIMENSIONS = ("channel", "category", "status", "merchant", "hour")
ACTIONS = ("ack", "assign", "note", "resolve", "reopen")


def store() -> StoredStore:
    try:
        return get_store()
    except FileNotFoundError as exc:
        raise HTTPException(
            503, {"code": "detection_unavailable", "message": f"Engine results missing: {exc}"}
        ) from None


def assistant() -> Assistant:
    global _assistant
    if _assistant is None:
        with _lock:
            if _assistant is None:
                _assistant = Assistant(store())
    return _assistant


def clean(value):
    """Plain JSON: numpy scalars -> python, NaN/inf -> null, timestamps -> ISO strings."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (float, np.floating)):
        f = float(value)
        return None if math.isnan(f) or math.isinf(f) else f
    if value is pd.NaT:
        return None
    return value


def found(value, what: str):
    if value is None:
        raise HTTPException(404, f"{what} not found")
    return clean(value)


@router.get("/health", response_model=dict[str, Any])
def health():
    return {"status": "ok", "ready": True}


@router.get("/meta", response_model=dict[str, Any])
def meta():
    return clean(store().meta())


@router.get("/kpis", response_model=dict[str, Any])
def kpis(
    start: str | None = None,
    end: str | None = None,
    channel: str | None = None,
    category: str | None = None,
    merchant: str | None = None,
):
    return clean(store().kpis(start, end, channel, category, merchant))


@router.get("/series", response_model=list[dict[str, Any]])
def series(
    start: str | None = None,
    end: str | None = None,
    channel: str | None = None,
    category: str | None = None,
    merchant: str | None = None,
):
    return clean(store().series(start, end, channel, category, merchant))


@router.get("/breakdown/{dim}", response_model=list[dict[str, Any]])
def breakdown(
    dim: str,
    start: str | None = None,
    end: str | None = None,
    channel: str | None = None,
    category: str | None = None,
    merchant: str | None = None,
):
    if dim not in DIMENSIONS:
        raise HTTPException(400, "unknown dimension")
    return clean(store().breakdown(dim, start, end, channel, category, merchant))


@router.get("/heatmap", response_model=list[dict[str, Any]])
def heatmap(start: str | None = None, end: str | None = None, category: str | None = None):
    return clean(store().heatmap(start, end, category))


@router.get("/merchants", response_model=list[dict[str, Any]])
def merchants(as_of: str | None = None):
    return clean(store().merchant_list(as_of))


@router.get("/merchants/{m}", response_model=dict[str, Any])
def merchant(m: str):
    return found(store().merchant_detail(m), "merchant")


@router.get("/merchants/{m}/brief", response_model=dict[str, Any])
def brief(m: str, start: str | None = None, end: str | None = None, lang: str = "en"):
    return found(merchant_brief(store(), m, start, end, lang), "merchant")


@router.get("/anomalies", response_model=list[dict[str, Any]])
def anomalies(
    start: str | None = None,
    end: str | None = None,
    merchant: str | None = None,
    category: str | None = None,
    signal: str | None = None,
    criticality: str | None = None,
    min_score: float | None = None,
    split: str | None = None,
    include_watch: bool = False,
):
    return clean(
        store().anomalies(
            start, end, merchant, category, signal, criticality, min_score, split, include_watch
        )
    )


@router.get("/anomalies/{m}/{date}", response_model=dict[str, Any])
def anomaly(m: str, date: str):
    return found(store().explanation(m, date), "merchant-day")


@router.get("/episodes", response_model=list[dict[str, Any]])
def episodes():
    return clean(store().r.episodes.to_dict("records"))


@router.get("/transactions", response_model=dict[str, Any])
def transactions(
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=500),
    start: str | None = None,
    end: str | None = None,
    merchant: str | None = None,
    channel: str | None = None,
    category: str | None = None,
    status: str | None = None,
    sort: str = "ts",
    desc: bool = True,
):
    if sort not in ("ts", "amount", "merchant_id"):
        sort = "ts"
    rows = store().transactions(
        page,
        size,
        sort,
        desc,
        start=start,
        end=end,
        merchant=merchant,
        channel=channel,
        category=category,
        status=status,
    )
    return clean(rows)


@router.get("/incidents", response_model=list[dict[str, Any]])
def incidents(as_of: str | None = None):
    return clean(store().incidents(as_of))


class ActionIn(BaseModel):
    action: str
    assignee: str | None = None
    note: str | None = None


@router.post("/incidents/{incident_id}/actions", response_model=list[dict[str, Any]])
def add_action(incident_id: str, body: ActionIn):
    if body.action not in ACTIONS:
        raise HTTPException(400, "unknown action")
    return clean(store().add_action(incident_id, body.action, body.assignee, body.note))


@router.get("/forecast", response_model=dict[str, Any])
def forecast(merchant: str | None = None, target: str = "n_tx"):
    return found(store().forecast(merchant, target), "forecast")


@router.get("/forecast/alerts", response_model=list[dict[str, Any]])
def forecast_alerts():
    return clean(store().forecast_alerts())


@router.get("/rootcause", response_model=dict[str, Any])
def rootcause(start: str | None = None, end: str | None = None):
    return clean(store().rootcause(start, end))


@router.get("/model", response_model=dict[str, Any])
def model_card():
    return clean(store().model_card())


class AskIn(BaseModel):
    question: str


@router.post("/ask", response_model=dict[str, Any])
def ask(body: AskIn):
    return clean(assistant().ask(body.question))


@router.post("/pipeline/rerun", response_model=dict[str, Any])
def rerun():
    raise HTTPException(
        501,
        "Re-running the AI engine needs its ML packages and runs on the host: "
        "cd backend && uv run --with-requirements requirements-ml.txt "
        "python -m technocraft_backend.ml.pipeline.run, then rebuild the backend.",
    )
