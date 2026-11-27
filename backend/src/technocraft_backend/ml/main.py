"""FastAPI application — serves the API and (in production mode) the built frontend.

    uv run --with-requirements requirements-ml.txt uvicorn technocraft_backend.ml.main:app --port 8010   (optional standalone analytics API, from backend/)
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config
from .extensions.assistant import Assistant
from .extensions.brief import merchant_brief
from .store import Store

app = FastAPI(title="SATIM Payment Anomaly Intelligence", version="1.0.0",
              description="Operational monitoring, anomaly detection & explanation for merchant payment activity.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

STORE: Store | None = None
ASSISTANT: Assistant | None = None


def store() -> Store:
    global STORE, ASSISTANT
    if STORE is None:
        STORE = Store()
        ASSISTANT = Assistant(STORE)
    return STORE


@app.on_event("startup")
def _startup():
    if os.environ.get("SATIM_LAZY") != "1":
        store()


def _404(x, what="resource"):
    if x is None:
        raise HTTPException(404, f"{what} not found")
    return x


@app.get("/api/health")
def health():
    return {"status": "ok", "ready": STORE is not None}


@app.get("/api/meta")
def meta():
    return store().meta()


@app.get("/api/kpis")
def kpis(start: str | None = None, end: str | None = None, channel: str | None = None,
         category: str | None = None, merchant: str | None = None):
    return store().kpis(start, end, channel, category, merchant)


@app.get("/api/series")
def series(start: str | None = None, end: str | None = None, channel: str | None = None,
           category: str | None = None, merchant: str | None = None):
    return store().series(start, end, channel, category, merchant)


@app.get("/api/breakdown/{dim}")
def breakdown(dim: str, start: str | None = None, end: str | None = None, channel: str | None = None,
              category: str | None = None, merchant: str | None = None):
    if dim not in ("channel", "category", "status", "merchant", "hour"):
        raise HTTPException(400, "unknown dimension")
    return store().breakdown(dim, start, end, channel, category, merchant)


@app.get("/api/heatmap")
def heatmap(start: str | None = None, end: str | None = None, category: str | None = None):
    return store().heatmap(start, end, category)


@app.get("/api/merchants")
def merchants(as_of: str | None = None):
    return store().merchant_list(as_of)


@app.get("/api/merchants/{m}")
def merchant(m: str):
    return _404(store().merchant_detail(m), "merchant")


@app.get("/api/merchants/{m}/brief")
def brief(m: str, start: str | None = None, end: str | None = None, lang: str = "en"):
    return _404(merchant_brief(store(), m, start, end, lang), "merchant")


@app.get("/api/anomalies")
def anomalies(start: str | None = None, end: str | None = None, merchant: str | None = None,
              category: str | None = None, signal: str | None = None, criticality: str | None = None,
              min_score: float | None = None, split: str | None = None, include_watch: bool = False):
    return store().anomalies(start, end, merchant, category, signal, criticality, min_score, split, include_watch)


@app.get("/api/anomalies/{m}/{date}")
def anomaly(m: str, date: str):
    return _404(store().explanation(m, date), "merchant-day")


@app.get("/api/episodes")
def episodes():
    return store().r.episodes.to_dict("records")


@app.get("/api/transactions")
def transactions(page: int = 1, size: int = Query(50, le=500), start: str | None = None, end: str | None = None,
                 merchant: str | None = None, channel: str | None = None, category: str | None = None,
                 status: str | None = None, sort: str = "ts", desc: bool = True):
    if sort not in ("ts", "amount", "merchant_id"):
        sort = "ts"
    return store().transactions(page, size, sort, desc, start=start, end=end, merchant=merchant, channel=channel,
                                category=category, status=status)


@app.get("/api/incidents")
def incidents(as_of: str | None = None):
    return store().incidents(as_of)


class ActionIn(BaseModel):
    action: str
    assignee: str | None = None
    note: str | None = None


@app.post("/api/incidents/{incident_id}/actions")
def add_action(incident_id: str, body: ActionIn):
    if body.action not in ("ack", "assign", "note", "resolve", "reopen"):
        raise HTTPException(400, "unknown action")
    return store().add_action(incident_id, body.action, body.assignee, body.note)


@app.get("/api/forecast")
def forecast(merchant: str | None = None, target: str = "n_tx"):
    return _404(store().forecast(merchant, target), "forecast")


@app.get("/api/forecast/alerts")
def forecast_alerts():
    return store().forecast_alerts()


@app.get("/api/rootcause")
def rootcause(start: str | None = None, end: str | None = None):
    return store().rootcause(start, end)


@app.get("/api/model")
def model_card():
    return store().model_card()


class AskIn(BaseModel):
    question: str


@app.post("/api/ask")
def ask(body: AskIn):
    store()
    return ASSISTANT.ask(body.question)


@app.post("/api/pipeline/rerun")
def rerun():
    store().load()
    return {"status": "ok", "submission": store().r.meta.get("submission")}


# ---------------------------------------------------------------- frontend (built)
DIST = config.ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = DIST / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
