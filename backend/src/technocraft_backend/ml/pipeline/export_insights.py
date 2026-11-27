"""Exports the explainability and look-ahead insights served by the TechnoCraft API.

The containers serve stored results only (no torch / scipy in the image), so the engine
writes everything the web console needs to ``artifacts/insights/``:

* ``xai.json``          per flagged merchant-day: exact Shapley values of the score, normal
                        ranges, expected-value breakdown, decision trace, holiday
                        counterfactual, detector evidence and (when ``shap`` is installed)
                        TreeSHAP of the Isolation Forest.
* ``model_lab.json``    global detector importance, Isolation-Forest importance, operating
                        thresholds, signal catalogue, dispersion parameter.
* ``forecast_n_tx.json`` / ``forecast_amt_acc.json``  7-day P10/P50/P90 per merchant and for
                        the network, look-ahead alerts, TreeSHAP drivers, backtest, metrics.
                        Written only by a full pipeline run (needs the ML extras).
* ``meta.json``         when and how the insights were produced.

Called at the end of ``pipeline.run`` and runnable on its own from the stored scores
(no torch, no forecast)::

    cd backend
    uv run --with-requirements requirements-ml.txt python -m technocraft_backend.ml.pipeline.export_insights
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config
from . import xai

EVIDENCE_COLS = ["e_drop", "e_surge", "e_amount", "e_dec", "e_can", "e_ref", "e_channel", "e_drift",
                 "w_drop", "w_surge", "w_dec", "w_amount", "e_sys", "e_iforest", "e_deep", "deep_consensus"]


def insights_dir() -> Path:
    return Path(config.ARTIFACT_DIR) / "insights"


def _clean(value):
    """JSON-safe copy: numpy scalars -> python, NaN/inf -> None, timestamps -> ISO dates."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        f = float(value)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(value, np.bool_):
        return bool(value)
    if value is pd.NaT:
        return None
    return value


def _write(name: str, payload) -> Path:
    path = insights_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_clean(payload), ensure_ascii=False, separators=(",", ":")))
    return path


def build_xai(res: pd.DataFrame, alpha: float, if_explainer=None) -> dict:
    out = {}
    for merchant, rows in res.groupby("merchant_id"):
        for _, row in rows[rows.is_anomaly == 1].iterrows():
            detail = xai.explain_day(row, rows, alpha, if_explainer)
            detail["evidence"] = {c: round(float(row[c]), 3) for c in EVIDENCE_COLS
                                  if c in row and not pd.isna(row[c])}
            out[f"{merchant}|{row['date_str']}"] = detail
    return out


def build_model_lab(res: pd.DataFrame, alpha: float, if_explainer=None) -> dict:
    return dict(
        detector_importance=xai.global_detector_importance(res),
        iforest_importance=getattr(if_explainer, "global_importance", None) if if_explainer else None,
        shap_available=bool(if_explainer is not None and getattr(if_explainer, "ok", False)),
        dispersion_alpha=round(float(alpha), 4),
        thresholds=dict(open=config.THRESHOLD_OPEN, extend=config.THRESHOLD_EXTEND, hybrid=config.THRESHOLD_HYBRID,
                        cold_start_extra=config.COLD_START_EXTRA,
                        open_evidence=round(float(xai.evidence_from_score(config.THRESHOLD_OPEN)), 2)),
        signals={code: dict(label=v[0], family=v[1], owner=v[2]) for code, v in config.SIGNALS.items()},
        holidays=dict(config.HOLIDAYS),
        merchant_days=int(len(res)), flagged_days=int((res.is_anomaly == 1).sum()),
        first_date=str(res.date_str.min()), last_date=str(res.date_str.max()),
    )


def _dates(df: pd.DataFrame, cols=("date", "origin")) -> pd.DataFrame:
    df = df.copy()
    for c in cols:
        if c in df:
            df[c] = pd.to_datetime(df[c]).dt.strftime("%Y-%m-%d")
    return df


def build_forecast(fr: dict) -> dict:
    """Serialises one ``run_forecast`` result (pandas frames) to plain JSON."""
    fc = _dates(fr["forecast"])
    keep = [c for c in ["merchant_id", "date", "h", "p10", "p50", "p90", "level", "alert", "members", "shap"] if c in fc]
    bt = fr.get("backtest")
    bt = _dates(bt) if isinstance(bt, pd.DataFrame) and len(bt) else pd.DataFrame()
    network_bt = []
    if len(bt):
        num = [c for c in ["p10", "p50", "p90", "actual", "naive"] if c in bt] + [c for c in bt if c.startswith("m__")]
        keys = ["origin", "date"] + (["fold"] if "fold" in bt else [])
        agg = bt.groupby(keys)[num].sum().reset_index()
        network_bt = agg.to_dict("records")
    return dict(
        target=fr["target"], origin=fr.get("origin"), members=fr.get("members"), metrics=fr.get("metrics", {}),
        importance=[dict(feature=k, label=xai.FC_LABEL.get(k, k), mean_abs=v)
                    for k, v in sorted(fr.get("importance", {}).items(), key=lambda kv: -kv[1])],
        network=_dates(fr["network"]).to_dict("records"),
        merchants=fc[keep].to_dict("records"),
        backtest_network=network_bt,
        backtest_merchants=bt.to_dict("records") if len(bt) else [],
        feature_labels=dict(xai.FC_LABEL),
    )


def write_all(res: pd.DataFrame, alpha: float, if_explainer=None, forecast: dict | None = None, source: str = "pipeline") -> list[Path]:
    res = res.copy()
    res["date"] = pd.to_datetime(res["date"])
    paths = [_write("xai.json", build_xai(res, alpha, if_explainer)),
             _write("model_lab.json", build_model_lab(res, alpha, if_explainer))]
    targets = []
    for target, fr in (forecast or {}).items():
        if fr:
            paths.append(_write(f"forecast_{target}.json", build_forecast(fr)))
            targets.append(target)
    meta = dict(built_at=datetime.now().isoformat(timespec="seconds"), source=source,
                shap_available=bool(if_explainer is not None and getattr(if_explainer, "ok", False)),
                forecast_targets=targets)
    previous = insights_dir() / "meta.json"
    if not targets and previous.is_file():  # standalone re-export keeps forecasts from the last full run
        old = json.loads(previous.read_text())
        meta["forecast_targets"] = [t for t in old.get("forecast_targets", [])
                                    if (insights_dir() / f"forecast_{t}.json").is_file()]
    paths.append(_write("meta.json", meta))
    return paths


def main() -> None:
    from .detector import estimate_dispersion

    # the pipeline learns the operating point from y_train (pipeline.run); reuse it, not the defaults
    evaluation = Path(config.ARTIFACT_DIR) / "evaluation.json"
    if evaluation.is_file():
        ev = json.loads(evaluation.read_text())
        config.DEEP_WEIGHT = float(ev.get("deep_weight", config.DEEP_WEIGHT))
        config.THRESHOLD_OPEN = float(ev.get("open_threshold", config.THRESHOLD_OPEN))
        config.THRESHOLD_HYBRID = float(ev.get("hybrid_threshold", config.THRESHOLD_HYBRID))
    scores = pd.read_csv(Path(config.ARTIFACT_DIR) / "merchant_day_scores.csv", dtype={"merchant_id": str, "date_str": str})
    scores["date"] = pd.to_datetime(scores["date"])
    alpha = estimate_dispersion(scores)
    for path in write_all(scores, alpha, source="stored-artifacts"):
        print(f"wrote {path} ({path.stat().st_size / 1024:.0f} kB)")


if __name__ == "__main__":
    main()
