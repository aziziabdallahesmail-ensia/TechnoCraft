"""Served anomaly results from the integrated AI engine (``technocraft_backend.ml``).

The engine (statistical evidence engine + deep-ensemble consensus, selected in
``notebooks/``) writes its merchant-day scores to ``artifacts/`` and the
submission to ``outputs/y_pred_anomalies.csv``. This module only *reads* those
files: it never queries or changes the PostgreSQL database, Kafka, or Feast.

An anomaly is an *episode*: consecutive flagged days of one merchant
(``EP-0001`` ...). Explanations are rendered by the engine's own grounded
explanation code from the episode's peak day.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .ml import config as ml_config
from .ml.pipeline.explain import build_facts, render

SCORES_FILE = "merchant_day_scores.csv"
INCIDENTS_FILE = "systemic_incidents.json"
SELECTION_FILE = "model_selection.json"
SUBMISSION_FILE = "y_pred_anomalies.csv"


class ResultsUnavailable(Exception):
    """The engine has not produced its artifacts yet."""


@dataclass(frozen=True)
class EngineResults:
    days: pd.DataFrame  # flagged merchant-days, all score columns
    episodes: pd.DataFrame  # one row per episode
    incidents: dict
    selection: dict
    submission: dict


def artifact_dir() -> Path:
    return Path(ml_config.ARTIFACT_DIR)


def output_dir() -> Path:
    return Path(ml_config.OUTPUT_DIR)


def load() -> EngineResults:
    """Cached load; reloads automatically after the pipeline rewrites the scores."""
    scores = artifact_dir() / SCORES_FILE
    if not scores.is_file():
        raise ResultsUnavailable(str(scores))
    return _load(str(artifact_dir()), str(output_dir()), scores.stat().st_mtime_ns)


@lru_cache(maxsize=2)
def _load(artifacts: str, outputs: str, _mtime: int) -> EngineResults:
    root = Path(artifacts)
    scores = pd.read_csv(root / SCORES_FILE, dtype={"merchant_id": str, "date_str": str})
    days = scores[scores["is_anomaly"] == 1].copy()
    days["date_str"] = days["date_str"].astype(str)

    peak = days.sort_values("anomaly_score").drop_duplicates("episode_id", keep="last")
    grouped = days.groupby("episode_id")
    episodes = pd.DataFrame(
        {
            "merchant_id": grouped["merchant_id"].first(),
            "merchant_category": grouped["merchant_category"].first(),
            "split": grouped["split"].first(),
            "start": grouped["date_str"].min(),
            "end": grouped["date_str"].max(),
            "days": grouped.size(),
            "score": grouped["anomaly_score"].max(),
            # dominant signal of the episode, as in the engine's own episode table
            "signal": grouped["signal"].agg(lambda s: s.value_counts().index[0]),
        }
    )
    episodes["criticality"] = peak.set_index("episode_id")["criticality"]
    episodes["peak_date"] = peak.set_index("episode_id")["date_str"]
    episodes = episodes.reset_index().sort_values(
        ["score", "start", "episode_id"], ascending=[False, True, True], ignore_index=True
    )

    incidents_path = root / INCIDENTS_FILE
    incidents = {}
    if incidents_path.is_file():
        incidents = {i["incident_id"]: i for i in json.loads(incidents_path.read_text())}
    selection_path = root / SELECTION_FILE
    selection = json.loads(selection_path.read_text()) if selection_path.is_file() else {}

    submission = {}
    sub_path = Path(outputs) / SUBMISSION_FILE
    if sub_path.is_file():
        sub = pd.read_csv(sub_path)
        submission = {
            "file": f"outputs/{SUBMISSION_FILE}",
            "rows": int(len(sub)),
            "flagged": int(sub["is_anomaly"].sum()),
            "sha256": hashlib.sha256(sub_path.read_bytes()).hexdigest(),
        }
    return EngineResults(days, episodes, incidents, selection, submission)


def criticality(value: str) -> str:
    return str(value).strip().lower()


def to_anomaly(row) -> dict:
    return {
        "id": row["episode_id"],
        "merchant_id": row["merchant_id"],
        "period": {
            "start_date": date.fromisoformat(row["start"]),
            "end_date": date.fromisoformat(row["end"]),
        },
        "anomaly_type": row["signal"],
        "score": round(float(row["score"]), 4),
        "criticality": criticality(row["criticality"]),
        "days": int(row["days"]),
        "merchant_category": row["merchant_category"],
        "source_split": row["split"],
    }


def list_anomalies(filters, anomaly_type=None, level=None, limit=50, offset=0):
    """Episodes matching the shared filters; payment channel/status do not apply to
    merchant-day episodes and are ignored."""
    results = load()
    ep = results.episodes
    if filters.merchant_id:
        ep = ep[ep["merchant_id"] == filters.merchant_id]
    if filters.merchant_category:
        ep = ep[ep["merchant_category"] == filters.merchant_category]
    if filters.source_split:
        ep = ep[ep["split"] == filters.source_split]
    if filters.start_date:
        ep = ep[ep["end"] >= filters.start_date.isoformat()]
    if filters.end_date:
        ep = ep[ep["start"] <= filters.end_date.isoformat()]
    if anomaly_type:
        ep = ep[ep["signal"] == anomaly_type]
    if level:
        ep = ep[ep["criticality"].map(criticality) == level]
    page = ep.iloc[offset : offset + limit]
    return int(len(ep)), [to_anomaly(r) for _, r in page.iterrows()]


def _episode(anomaly_id: str):
    results = load()
    match = results.episodes[results.episodes["episode_id"] == anomaly_id]
    if match.empty:
        return results, None
    return results, match.iloc[0]


def get_anomaly(anomaly_id: str) -> dict | None:
    _, row = _episode(anomaly_id)
    return None if row is None else to_anomaly(row)


def _decimal(value) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def explanation(anomaly_id: str) -> dict | None:
    """Grounded explanation of the episode's peak day, rendered by the engine."""
    results, ep = _episode(anomaly_id)
    if ep is None:
        return None
    day = results.days[
        (results.days["episode_id"] == anomaly_id) & (results.days["date_str"] == ep["peak_date"])
    ].iloc[0]
    span = pd.date_range(ep["start"], ep["end"])
    episode = {
        "episode_id": anomaly_id,
        "start": ep["start"],
        "end": ep["end"],
        "length": int(ep["days"]),
        "day_index": int(list(span.strftime("%Y-%m-%d")).index(ep["peak_date"])) + 1,
    }
    incident = None
    if isinstance(day.get("incident_id"), str) and day["incident_id"] in results.incidents:
        inc = results.incidents[day["incident_id"]]
        keys = ("incident_id", "merchants_impacted", "channel", "hour_start", "hour_end")
        incident = {k: inc[k] for k in keys}
    # transaction-level hour context lives in the database; the explanation uses the
    # merchant-day aggregates the engine scored, so no database access is needed here.
    facts = build_facts(day, pd.DataFrame(), episode, incident)
    en, fr = render(facts, "en"), render(facts, "fr")
    observed, expected = facts["observed"], facts["expected"]
    indicator = facts["indicator_en"]
    if observed is None and facts.get("drift_ratio") is not None:
        observed, expected = facts["drift_ratio"], 1.0
        indicator += " — ratio to usual level"
    return {
        "affected_indicator": indicator,
        "observed_value": _decimal(observed),
        "reference_value": _decimal(expected),
        "contributing_factors": [
            f"{f['label_en']} (weight {f['weight']:.0%})" for f in facts["factors"]
        ],
        "explanation": " ".join([en["headline"], *en["details"]]),
        "explanation_fr": " ".join([fr["headline"], *fr["details"]]),
        "recommended_action": en["action"],
        "estimated_impact_dzd": _decimal(facts["impact_dzd"]) if facts["impact_dzd"] else None,
        "explained_day": date.fromisoformat(ep["peak_date"]),
        "evidence": facts["evidence"],
        "incident_id": incident["incident_id"] if incident else None,
    }


def model_card() -> dict:
    results = load()
    anomaly = results.selection.get("anomaly", {})
    forecast = results.selection.get("forecast", {})
    return {
        "selected_model": anomaly.get("selected", "statistical_engine"),
        "selected_by": anomaly.get("selected_by"),
        "consensus_members": anomaly.get("consensus_members", []),
        "held_out_test_metrics": anomaly.get("official_test_oof", {}),
        "forecast_members": forecast.get("members", []),
        "flagged_days": int(len(results.days)),
        "episodes": int(len(results.episodes)),
        "submission": results.submission or None,
    }
