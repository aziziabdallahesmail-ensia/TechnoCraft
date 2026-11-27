"""Served anomaly results from the integrated AI engine (``technocraft_backend.ml``).

The engine (statistical evidence engine + deep-ensemble consensus, selected in
``backend/notebooks/``) writes its merchant-day scores to ``backend/artifacts/`` and
the submission to ``backend/outputs/y_pred_anomalies.csv``. This module only *reads*
those files: it never queries or changes the PostgreSQL database, Kafka, or Feast.

An anomaly is an *episode*: consecutive flagged days of one merchant (``EP-0001``).
The response follows the published ``Anomaly`` contract used by the web console:
``anomaly_type`` is the official taxonomy and ``score`` is on a 0-1 scale.
Explanations are rendered by the engine's own grounded explanation code.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .ml import config as ml_config
from .ml.pipeline.explain import build_facts, render
from .schemas import filter_values

SCORES_FILE = "merchant_day_scores.csv"
INCIDENTS_FILE = "systemic_incidents.json"
SELECTION_FILE = "model_selection.json"
SUBMISSION_FILE = "y_pred_anomalies.csv"

# Engine signal -> official taxonomy (y_train_labels.csv). Checked on the labelled
# training days: SURGE_VOLUME matches every ATYPICAL_SURGE label; the others are 1:1.
SIGNAL_TO_TYPE = {
    "DROP_VOLUME": "DROP_VOLUME",
    "DRIFT_DOWN": "DROP_VOLUME",
    "INTERRUPTION": "INTERRUPTION",
    "SPIKE_AMOUNT": "SPIKE_AMOUNT",
    "SPIKE_DECLINED": "SPIKE_DECLINED",
    "SURGE_VOLUME": "ATYPICAL_SURGE",
    "ATYPICAL": "ATYPICAL_SURGE",
    "SPIKE_CANCELLED": "ATYPICAL_SURGE",
    "SPIKE_REFUNDED": "ATYPICAL_SURGE",
    "CHANNEL_SHIFT": "ATYPICAL_SURGE",
}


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


def read_scores(path: Path) -> pd.DataFrame:
    """Read the engine's scores, tolerating column-aligned copies of the CSV.

    Editors (e.g. CSV "align columns" commands) pad every field with spaces; the
    values are unchanged, so fields are trimmed before parsing.
    """
    text = path.read_text(encoding="utf-8")
    header = text.split("\n", 1)[0]
    if " ," in header or ", " in header:
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        for row in csv.reader(io.StringIO(text)):
            writer.writerow(field.strip() for field in row)
        text = out.getvalue()
    return pd.read_csv(io.StringIO(text), dtype={"merchant_id": str, "date_str": str})


@lru_cache(maxsize=2)
def _load(artifacts: str, outputs: str, _mtime: int) -> EngineResults:
    root = Path(artifacts)
    scores = read_scores(root / SCORES_FILE)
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
            "engine_score": grouped["anomaly_score"].max(),
            # dominant signal of the episode, as in the engine's own episode table
            "signal": grouped["signal"].agg(lambda s: s.value_counts().index[0]),
        }
    )
    episodes["anomaly_type"] = episodes["signal"].map(SIGNAL_TO_TYPE).fillna("ATYPICAL_SURGE")
    episodes["criticality"] = peak.set_index("episode_id")["criticality"].str.lower()
    episodes["peak_date"] = peak.set_index("episode_id")["date_str"]
    episodes = episodes.reset_index().sort_values(
        ["engine_score", "start", "episode_id"], ascending=[False, True, True], ignore_index=True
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
            "file": f"backend/outputs/{SUBMISSION_FILE}",
            "rows": int(len(sub)),
            "flagged": int(sub["is_anomaly"].sum()),
            "sha256": hashlib.sha256(sub_path.read_bytes()).hexdigest(),
        }
    return EngineResults(days, episodes, incidents, selection, submission)


def _episode_story(row) -> dict:
    """Estimated impact (sum over the episode's days), owner team and headline of the peak day."""
    from . import insights  # lazy: insights imports this module

    facts = insights.facts()
    merchant = row["merchant_id"]
    span = pd.date_range(row["start"], row["end"]).strftime("%Y-%m-%d")
    impact = sum(float(facts.get((merchant, d), {}).get("impact_dzd") or 0) for d in span)
    peak = facts.get((merchant, row.get("peak_date")), {})
    return {
        "impact_dzd": round(impact, 0),
        "owner": peak.get("owner") or ml_config.SIGNALS.get(row["signal"], (None, None, None))[2],
        "headline": (peak.get("text_en") or {}).get("headline"),
    }


def to_anomaly(row) -> dict:
    return {
        **_episode_story(row),
        "id": row["episode_id"],
        "merchant_id": row["merchant_id"],
        "period": {
            "start_date": date.fromisoformat(row["start"]),
            "end_date": date.fromisoformat(row["end"]),
        },
        "anomaly_type": row["anomaly_type"],
        "score": round(float(row["engine_score"]) / 100, 4),
        "criticality": row["criticality"],
        "engine_signal": row["signal"],
        "days": int(row["days"]),
        "merchant_category": row["merchant_category"],
        "source_split": row["split"],
    }


def list_anomalies(filters, anomaly_type=None, level=None, limit=50, offset=0):
    """Episodes matching the shared filters; payment channel/status do not apply to
    merchant-day episodes and are ignored."""
    ep = load().episodes
    for column, value in (
        ("merchant_id", filters.merchant_id),
        ("merchant_category", filters.merchant_category),
        ("split", filters.source_split),
    ):
        if values := filter_values(value):
            ep = ep[ep[column].isin(values)]
    if filters.start_date:
        ep = ep[ep["end"] >= filters.start_date.isoformat()]
    if filters.end_date:
        ep = ep[ep["start"] <= filters.end_date.isoformat()]
    if anomaly_type:
        ep = ep[ep["anomaly_type"] == anomaly_type]
    if level:
        ep = ep[ep["criticality"] == level]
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


def explanation(anomaly_id: str) -> dict | None:
    """Grounded explanation of the episode's peak day, rendered by the engine."""
    results, ep = _episode(anomaly_id)
    if ep is None:
        return None
    day = results.days[
        (results.days["episode_id"] == anomaly_id) & (results.days["date_str"] == ep["peak_date"])
    ].iloc[0]
    span = list(pd.date_range(ep["start"], ep["end"]).strftime("%Y-%m-%d"))
    episode = {
        "episode_id": anomaly_id,
        "start": ep["start"],
        "end": ep["end"],
        "length": int(ep["days"]),
        "day_index": span.index(ep["peak_date"]) + 1,
    }
    incident = None
    if isinstance(day.get("incident_id"), str) and day["incident_id"] in results.incidents:
        inc = results.incidents[day["incident_id"]]
        keys = ("incident_id", "merchants_impacted", "channel", "hour_start", "hour_end")
        incident = {k: inc[k] for k in keys}
    # Hour-level context lives in the database; the explanation uses the merchant-day
    # aggregates the engine scored, so no database access is needed here.
    facts = build_facts(day, pd.DataFrame(), episode, incident)
    return explanation_from_facts(facts, day, ep["peak_date"])


def explanation_from_facts(facts, day, peak_date):
    """Shared presentation mapping; live runs supply the actual scored transaction context."""
    en, fr = render(facts, "en"), render(facts, "fr")
    observed, expected = facts["observed"], facts["expected"]
    indicator = facts["indicator_en"]
    if observed is None:  # gradual decline: compare the 7-day level with the usual level
        if facts.get("drift_ratio") is not None:
            observed, expected = facts["drift_ratio"], 1.0
            indicator += " — ratio to usual level"
        else:
            observed, expected = float(day["n_tx"]), float(day["exp_n_tx"])
            indicator = "Number of transactions"
    return {
        "affected_indicator": indicator,
        "observed_value": Decimal(str(observed)),
        "reference_value": Decimal(str(round(float(expected), 4))),
        "contributing_factors": [
            f"{f['label_en']} (weight {f['weight']:.0%})" for f in facts["factors"]
        ],
        "explanation": " ".join([en["headline"], *en["details"]]),
        "explanation_fr": " ".join([fr["headline"], *fr["details"]]),
        "recommended_action": en["action"],
        "estimated_impact_dzd": Decimal(str(facts["impact_dzd"])) if facts["impact_dzd"] else None,
        "explained_day": date.fromisoformat(peak_date),
        "evidence": facts["evidence"],
        "incident_id": facts.get("incident", {}).get("incident_id")
        if facts.get("incident")
        else None,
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
