"""Operator insights served from the AI engine's stored results (read-only, no database).

Everything here reads ``artifacts/`` written by ``technocraft_backend.ml`` (see
``ml/pipeline/export_insights.py``); nothing queries or changes PostgreSQL, Kafka or Feast.

* ``anomaly_xai``  full explainability of an anomaly episode, day by day: exact Shapley values
                   of the score, normal ranges, expected-value breakdown, decision trace.
* ``triage``       "what first": incidents grouped (network vs merchant) and strictly ranked,
                   replayable at any ``as_of`` date with data up to that date only.
* ``network``      network-wide incidents (same channel, same hours, many merchants).
* ``brief``        grounded one-page health brief of a merchant.
* ``forecast``     7-day look-ahead with uncertainty, drivers and backtest.
* ``model_lab``    model card: benchmark, validation, ablations, cleaning, detector importance.
"""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

from . import anomaly_results
from .ml import config as ml_config

TARGETS = {"n_tx": "transactions", "amt_acc": "accepted value (DZD)"}


class InsightUnavailable(Exception):
    """A stored insight has not been produced yet (message says how to produce it)."""


def _artifacts() -> Path:
    return Path(ml_config.ARTIFACT_DIR)


def _mtime(path: Path) -> int:
    return path.stat().st_mtime_ns if path.is_file() else 0


@lru_cache(maxsize=16)
def _read_json(path: str, _mtime: int):
    return json.loads(Path(path).read_text()) if _mtime else None


def _json(name: str):
    path = _artifacts() / name
    return _read_json(str(path), _mtime(path))


def _insight(name: str):
    return _json(f"insights/{name}")


@lru_cache(maxsize=2)
def _read_scores(path: str, _mtime: int) -> pd.DataFrame:
    scores = pd.read_csv(path, dtype={"merchant_id": str, "date_str": str})
    scores["date"] = pd.to_datetime(scores["date"])
    return scores


def scores() -> pd.DataFrame:
    path = _artifacts() / anomaly_results.SCORES_FILE
    if not path.is_file():
        raise anomaly_results.ResultsUnavailable(str(path))
    return _read_scores(str(path), _mtime(path))


def _num(value, digits: int = 2):
    if value is None or pd.isna(value):
        return None
    return round(float(value), digits)


@lru_cache(maxsize=2)
def _facts_for(_mtime: int) -> dict:
    """Grounded facts (impact, headline) of every flagged merchant-day, rendered by the engine."""
    from .ml.pipeline.explain import build_facts, render

    out = {}
    for _, row in scores()[lambda d: d.is_anomaly == 1].iterrows():
        facts = build_facts(row, pd.DataFrame(), None, None)
        facts["text_en"] = render(facts, "en")
        out[(row["merchant_id"], row["date_str"])] = facts
    return out


def facts() -> dict:
    return _facts_for(_mtime(_artifacts() / anomaly_results.SCORES_FILE))


def meta() -> dict:
    data = _insight("meta.json") or {}
    return {
        "built_at": data.get("built_at"),
        "source": data.get("source"),
        "shap_available": bool(data.get("shap_available")),
        "forecast_targets": data.get("forecast_targets", []),
        "xai_available": _insight("xai.json") is not None,
    }


# ---------------------------------------------------------------- explainability
def anomaly_xai(
    anomaly_id: str,
    merchant_id: str | None = None,
    start: date | None = None,
    end: date | None = None,
) -> dict | None:
    """Engine explainability per day of an anomaly.

    Live detection (``detection_results``) numbers its episodes independently of the stored
    engine run, so when the caller passes the anomaly's merchant and period the days are
    looked up by merchant and date; otherwise by the stored run's episode id (EP-....).
    """
    xai = _insight("xai.json")
    if xai is None:
        raise InsightUnavailable(
            "Explainability details have not been exported yet: run "
            "`python -m technocraft_backend.ml.pipeline.export_insights` in backend/."
        )
    lab = _insight("model_lab.json") or {}
    if merchant_id and start and end:
        s = scores()
        days = s[
            (s.merchant_id == merchant_id)
            & (s.date_str >= start.isoformat())
            & (s.date_str <= end.isoformat())
        ].sort_values("date_str")
        if days.empty:
            return None
        flagged = days[days.is_anomaly == 1]
        episodes = anomaly_results.load().episodes.set_index("episode_id")
        stored = flagged.episode_id.dropna()
        if len(stored) and stored.mode().iloc[0] in episodes.index:
            peak_date = episodes.loc[
                stored.mode().iloc[0], "peak_date"
            ]  # same peak as the stored run
        else:
            pool = flagged if len(flagged) else days
            peak_date = pool.sort_values(
                ["anomaly_score", "date_str"], ascending=[False, True]
            ).iloc[0]["date_str"]
    else:
        results = anomaly_results.load()
        match = results.episodes[results.episodes["episode_id"] == anomaly_id]
        if match.empty:
            return None
        ep = match.iloc[0]
        merchant_id, peak_date = ep["merchant_id"], ep["peak_date"]
        days = results.days[results.days["episode_id"] == anomaly_id].sort_values("date_str")
    return {
        "anomaly_id": anomaly_id,
        "merchant_id": merchant_id,
        "peak_date": peak_date,
        "thresholds": lab.get("thresholds"),
        "shap_available": bool(lab.get("shap_available")),
        "days": [
            {
                "date": row["date_str"],
                "engine_score": _num(row["anomaly_score"], 1),
                "engine_signal": row["signal"],
                "official_type": anomaly_results.SIGNAL_TO_TYPE.get(
                    row["signal"], "ATYPICAL_SURGE"
                ),
                "criticality": str(row["criticality"]).lower(),
                "flag_reason": row.get("flag_reason")
                if isinstance(row.get("flag_reason"), str)
                else None,
                "xai": xai.get(f"{row['merchant_id']}|{row['date_str']}"),
            }
            for _, row in days.iterrows()
        ],
    }


# ---------------------------------------------------------------- triage ("what first")
def _bounds() -> tuple[str, str]:
    s = scores()
    return s["date_str"].min(), s["date_str"].max()


def triage(as_of: date | None = None) -> dict:
    from .ml.extensions.triage import PRIORITY_WEIGHTS, build_incidents

    first, last = _bounds()
    day = min(max(as_of.isoformat(), first), last) if as_of else last
    systemic = _json(anomaly_results.INCIDENTS_FILE) or []
    incidents = build_incidents(scores(), facts(), systemic, pd.Timestamp(day))
    for inc in incidents:
        inc["official_type"] = anomaly_results.SIGNAL_TO_TYPE.get(inc["signal"], "ATYPICAL_SURGE")
        inc["anomaly_ids"] = inc.get("episodes", [])
        for key in ("peak_score", "mean_evidence", "impact_dzd"):
            inc[key] = _num(inc.get(key))
    counts: dict[str, int] = {}
    for inc in incidents:
        counts[inc["status"]] = counts.get(inc["status"], 0) + 1
    return {
        "as_of": day,
        "first_date": first,
        "last_date": last,
        "weights": PRIORITY_WEIGHTS,
        "formula": (
            "priority = 100 × (0.35·impact + 0.25·urgency + 0.20·confidence"
            " + 0.10·breadth + 0.10·actionability)"
        ),
        "status_counts": counts,
        "incidents": incidents,
    }


# ---------------------------------------------------------------- network incidents
def network() -> dict:
    s = scores()
    flagged = s[s.is_anomaly == 1]
    incidents = []
    for inc in _json(anomaly_results.INCIDENTS_FILE) or []:
        rows = flagged[flagged.incident_id == inc["incident_id"]]
        incidents.append(
            {
                **inc,
                "flagged_merchants": sorted(rows.merchant_id.unique().tolist()),
                "anomaly_ids": sorted(rows.episode_id.dropna().unique().tolist()),
            }
        )
    per_day = flagged.groupby("date_str").agg(merchants=("merchant_id", "nunique"))
    days = pd.DataFrame(index=sorted(s.date_str.unique())).join(per_day).fillna(0)
    lab = _insight("model_lab.json") or {}
    return {
        "incidents": incidents,
        "simultaneous": [{"date": d, "merchants": int(r.merchants)} for d, r in days.iterrows()],
        "holidays": lab.get("holidays") or dict(ml_config.HOLIDAYS),
        "merchants_total": int(s.merchant_id.nunique()),
    }


# ---------------------------------------------------------------- merchant brief
def _period(rows: pd.DataFrame) -> dict:
    n_tx = int(rows.n_tx.sum())
    accepted = int(rows.n_acc.sum())
    value = float(rows.amt_acc.fillna(0).sum())
    return {
        "transactions": n_tx,
        "accepted": accepted,
        "value": round(value, 2),
        "avg_ticket": round(value / accepted, 2) if accepted else None,
        "rejection_rate": round(float(rows.n_dec.sum()) / n_tx, 4) if n_tx else None,
        "days": int(len(rows)),
    }


def brief(merchant_id: str, days: int = 28) -> dict | None:
    s = scores()
    mine = s[s.merchant_id == merchant_id].sort_values("date")
    if mine.empty:
        return None
    end = mine.date.max()
    start = end - pd.Timedelta(days=days - 1)
    cur = mine[mine.date >= start]
    prev = mine[(mine.date < start) & (mine.date >= start - pd.Timedelta(days=days))]
    k_cur, k_prev = _period(cur), (_period(prev) if len(prev) else None)

    def delta(key):
        if not k_prev or not k_prev.get(key) or k_cur.get(key) is None:
            return None
        return round(k_cur[key] / k_prev[key] - 1, 4)

    all_facts = facts()
    episodes = []
    for ep_id, g in cur[cur.is_anomaly == 1].groupby("episode_id"):
        worst = g.loc[g.anomaly_score.idxmax()]
        f = all_facts.get((merchant_id, worst.date_str), {})
        episodes.append(
            {
                "anomaly_id": ep_id,
                "start": g.date_str.min(),
                "end": g.date_str.max(),
                "days": int(len(g)),
                "official_type": anomaly_results.SIGNAL_TO_TYPE.get(worst.signal, "ATYPICAL_SURGE"),
                "engine_signal": worst.signal,
                "criticality": str(worst.criticality).lower(),
                "score": round(float(g.anomaly_score.max()) / 100, 4),
                "impact_dzd": round(
                    sum(
                        all_facts.get((merchant_id, d), {}).get("impact_dzd", 0) or 0
                        for d in g.date_str
                    ),
                    0,
                ),
                "summary": (f.get("text_en") or {}).get("headline"),
                "network_incident": worst.incident_id
                if isinstance(worst.incident_id, str)
                else None,
            }
        )
    episodes.sort(key=lambda e: e["start"])
    health_now = _num(cur.health.iloc[-1], 1) if "health" in cur and len(cur) else None
    health_start = _num(cur.health.iloc[0], 1) if "health" in cur and len(cur) else None
    own = [e for e in episodes if not e["network_incident"]]
    network_eps = [e for e in episodes if e["network_incident"]]
    if health_now is not None and health_now >= 80 and not own:
        rating = "Stable"
    elif health_now is not None and health_now >= 50:
        rating = "Under watch"
    else:
        rating = "Action needed"
    outlook = None
    fc = _insight("forecast_n_tx.json")
    if fc:
        pts = [p for p in fc.get("merchants", []) if p.get("merchant_id") == merchant_id]
        if pts:
            outlook = {
                "start": pts[0]["date"],
                "end": pts[-1]["date"],
                "p50": round(sum(p["p50"] for p in pts)),
                "p10": round(sum(p["p10"] for p in pts)),
                "p90": round(sum(p["p90"] for p in pts)),
                "alerts": [{"date": p["date"], "alert": p["alert"]} for p in pts if p.get("alert")],
            }
    follow_up = []
    if own:
        follow_up.append(f"Review the {len(own)} merchant-specific episode(s) with the merchant.")
    if network_eps:
        follow_up.append(
            f"{len(network_eps)} episode(s) came from a network incident: "
            "no merchant-side action needed."
        )
    if not episodes:
        follow_up.append("None: routine monitoring.")
    return {
        "merchant_id": merchant_id,
        "category": mine.merchant_category.iloc[0],
        "start": start.strftime("%Y-%m-%d"),
        "end": end.strftime("%Y-%m-%d"),
        "rating": rating,
        "health": health_now,
        "health_start": health_start,
        "current": k_cur,
        "previous": k_prev,
        "delta": {
            k: delta(k)
            for k in ("transactions", "accepted", "value", "avg_ticket", "rejection_rate")
        },
        "episodes": episodes,
        "outlook": outlook,
        "follow_up": follow_up,
        "daily": [
            {
                "date": r.date_str,
                "transactions": int(r.n_tx),
                "expected": _num(r.exp_n_tx, 1),
                "health": _num(r.health, 1),
                "flagged": int(r.is_anomaly),
            }
            for r in cur.itertuples()
        ],
    }


# ---------------------------------------------------------------- forecast
def _shap_items(shap: dict | None, labels: dict) -> list[dict] | None:
    if not shap:
        return None
    import math

    items = [
        {
            "feature": k,
            "label": labels.get(k, k),
            "value": (shap.get("features") or {}).get(k),
            "phi": v,
            "effect_pct": round((math.exp(v) - 1) * 100, 1),
        }
        for k, v in (shap.get("values") or {}).items()
    ]
    return sorted(items, key=lambda x: -abs(x["phi"]))


def forecast(target: str = "n_tx", merchant_id: str | None = None) -> dict:
    fc = _insight(f"forecast_{target}.json")
    if fc is None:
        raise InsightUnavailable(
            "Forecasts are produced by a full engine run (needs the ML extras): "
            "`cd backend && uv run --with-requirements requirements-ml.txt "
            "python -m technocraft_backend.ml.pipeline.run`, "
            "then rebuild the backend."
        )
    s = scores()
    last = s.date.max()
    hist = s[s.date > last - pd.Timedelta(days=28)]
    labels = fc.get("feature_labels", {})
    if merchant_id:
        hist = hist[hist.merchant_id == merchant_id]
        history = [
            {
                "date": r.date_str,
                "actual": _num(getattr(r, target), 1),
                "flagged": int(r.is_anomaly),
            }
            for r in hist.sort_values("date").itertuples()
        ]
        points = [
            {
                **{k: p.get(k) for k in ("date", "p10", "p50", "p90", "alert", "level")},
                "drivers": _shap_items(p.get("shap"), labels),
            }
            for p in fc["merchants"]
            if p["merchant_id"] == merchant_id
        ]
        backtest = [
            b for b in fc.get("backtest_merchants", []) if b.get("merchant_id") == merchant_id
        ]
    else:
        g = (
            hist.groupby("date_str")
            .agg(actual=(target, "sum"), flagged=("is_anomaly", "sum"))
            .reset_index()
        )
        history = [
            {"date": r.date_str, "actual": _num(r.actual, 1), "flagged": int(r.flagged)}
            for r in g.itertuples()
        ]
        points = [{k: p.get(k) for k in ("date", "p10", "p50", "p90")} for p in fc["network"]]
        backtest = fc.get("backtest_network", [])
    alerts = (
        [
            {
                "merchant_id": p["merchant_id"],
                "date": p["date"],
                "alert": p["alert"],
                "p50": p.get("p50"),
                "level": p.get("level"),
            }
            for p in fc["merchants"]
            if p.get("alert")
        ]
        if target == "n_tx"
        else []
    )
    return {
        "target": target,
        "target_label": TARGETS.get(target, target),
        "merchant_id": merchant_id,
        "origin": fc.get("origin"),
        "members": fc.get("members"),
        "metrics": fc.get("metrics"),
        "importance": fc.get("importance"),
        "history": history,
        "forecast": points,
        "backtest": backtest,
        "alerts": alerts,
    }


def forecast_status() -> dict:
    m = meta()
    return {
        "available": bool(m["forecast_targets"]),
        "targets": m["forecast_targets"],
        "built_at": m["built_at"],
    }


# ---------------------------------------------------------------- model lab
def model_lab() -> dict:
    return {
        "lab": _insight("model_lab.json"),
        "evaluation": _json("evaluation.json"),
        "holdout": _json("holdout_evaluation.json"),
        "selection": _json(anomaly_results.SELECTION_FILE),
        "cleaning": _json("cleaning_report.json"),
        "insights": meta(),
        "card": anomaly_results.model_card(),
    }
