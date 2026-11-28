"""End-to-end pipeline:  raw CSV -> clean -> merchant-day features -> evidence engine
-> systemic incidents -> fused score -> episodes -> explanations -> extensions
-> y_pred_anomalies.csv + artifacts.

    uv run --with-requirements requirements-ml.txt python -m technocraft_backend.ml.pipeline.run   (from backend/)
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .. import config
from . import model as M
from .cleaning import load_all
from .detector import multi_day_evidence, run_engine
from .explain import build_facts, render
from .features import daily_table
from .inputs import ModelInputs
from .systemic import detect_systemic


@dataclass
class Results:
    tx: pd.DataFrame
    daily: pd.DataFrame
    labels: pd.DataFrame
    systemic: list
    members: pd.DataFrame
    facts: dict
    episodes: pd.DataFrame
    cleaning: list
    forecast: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    models: dict = field(default_factory=dict)


def _health(daily: pd.DataFrame) -> pd.Series:
    """Merchant health 0..100: exponentially-weighted recent evidence (half-life 3 days)."""
    out = pd.Series(index=daily.index, dtype=float)
    for _, g in daily.groupby("merchant_id"):
        ew = g.evidence.clip(upper=12).ewm(halflife=3, adjust=False).mean()
        out.loc[g.index] = (100 * np.exp(-0.22 * np.clip(ew - 0.8, 0, None))).round(1)
    return out


def run_pipeline(with_forecast: bool = True, verbose: bool = True, *,
                 inputs: ModelInputs | None = None, persist: bool = True) -> Results:
    t0 = time.time()
    log = (lambda *a: print(f"[{time.time() - t0:5.1f}s]", *a)) if verbose else (lambda *a: None)
    if inputs is None:
        tx, labels, template, cleaning = load_all()
    else:
        tx, labels, template, cleaning = inputs.transactions, inputs.labels, inputs.template, inputs.cleaning
    log(f"loaded & cleaned {len(tx):,} transactions")
    daily = daily_table(tx) if inputs is None else inputs.merchant_days.copy()
    res = run_engine(daily, labels)
    alpha = res.attrs["alpha"]
    res = multi_day_evidence(res, alpha)
    log(f"evidence engine on {len(res):,} merchant-days (NB alpha={alpha:.3f})")
    systemic, members = detect_systemic(tx, res)
    res = M.apply_systemic(res, members, systemic)
    res = M.add_context_features(res)
    iso, ref = M.fit_isolation_forest(res)
    res["e_iforest"] = M.iforest_evidence(res, iso, ref)
    # deep-ensemble consensus: one-class AutoEncoder / VAE / Transformer-AE / k-NN / MCD fitted on the
    # normal training days (model selected in notebooks/01_anomaly_detection_benchmark.ipynb)
    from .zoo import deep_consensus, load_selection
    sel = load_selection()
    y_lab = res[["merchant_id", "date"]].merge(labels, on=["merchant_id", "date"], how="left").is_anomaly.to_numpy(float)
    config.DEEP_FLOOR = float(sel["floor"])
    res["deep_consensus"], deep_members = deep_consensus(res, y_lab, members=sel["members"])
    for name, e in deep_members.items():        # per-member evidence, kept for transparency (artifacts + API)
        res[f"deep_{name}"] = np.round(e, 4)
    log(f"deep-ensemble consensus fitted ({', '.join(sel['members'])}; selection: {sel['source']})")
    res = M.fuse(res)
    # supervised parameters (operating point only): deep-consensus weight + opening threshold, learned from y_train
    from .holdout import select_operating_point
    lab_view = res.merge(labels.rename(columns={"is_anomaly": "y"}), on=["merchant_id", "date"], how="left")
    k, thr, thr_h, op_table = select_operating_point(lab_view, grid=sel["weight_grid"])
    config.DEEP_WEIGHT, config.THRESHOLD_OPEN, config.THRESHOLD_HYBRID = float(k), float(thr), float(thr_h)
    res = M.decide(M.fuse(res))
    log(f"operating point learned from y_train (plateau-centre rule): engine threshold {thr:.0f}, "
        f"deep weight {k:g}, hybrid threshold {thr_h:.0f}")
    res["health"] = _health(res)
    log(f"flagged {int(res.is_anomaly.sum())} merchant-days, {res.episode_id.nunique()} episodes, "
        f"{len(systemic)} systemic incidents")

    # ---- episodes & explanations
    ep = (res[res.is_anomaly == 1].groupby("episode_id")
          .agg(merchant_id=("merchant_id", "first"), start=("date_str", "min"), end=("date_str", "max"),
               days=("date", "size"), peak_score=("anomaly_score", "max"),
               signal=("signal", lambda s: s.value_counts().index[0]), split=("split", "first")).reset_index())
    # an episode's criticality is the level of its worst day
    peak_rows = res[res.is_anomaly == 1].sort_values("anomaly_score").drop_duplicates("episode_id", keep="last")
    ep["criticality"] = ep.episode_id.map(peak_rows.set_index("episode_id").criticality)
    ep_map = ep.set_index("episode_id").to_dict("index")
    sys_map = {s["incident_id"]: s for s in systemic}
    tx_by = {k: g for k, g in tx.groupby(["merchant_id", "date"])}
    facts = {}
    for r in res[res.is_anomaly == 1].itertuples(index=False):
        row = pd.Series(r._asdict())
        e = ep_map[r.episode_id]
        days = pd.date_range(e["start"], e["end"])
        episode = dict(episode_id=r.episode_id, start=e["start"], end=e["end"], length=int(e["days"]),
                       day_index=int(np.where(days == r.date)[0][0]) + 1)
        inc = sys_map.get(r.incident_id) if isinstance(r.incident_id, str) else None
        inc_s = None if inc is None else {k: inc[k] for k in ("incident_id", "merchants_impacted", "channel", "hour_start", "hour_end")}
        f = build_facts(row, tx_by.get((r.merchant_id, r.date), tx.iloc[:0]), episode, inc_s)
        f["text_en"] = render(f, "en")
        f["text_fr"] = render(f, "fr")
        facts[(r.merchant_id, r.date_str)] = f
    # worst-day criticality per episode -> explanation of episode
    log(f"built {len(facts)} grounded explanations")

    out = Results(tx=tx, daily=res, labels=labels, systemic=systemic, members=members, facts=facts,
                  episodes=ep, cleaning=cleaning)
    # ---- explainability models (SHAP for the Isolation Forest, exact Shapley for the fusion)
    from .xai import IFExplainer, global_detector_importance
    train_rows = res[(res.split == "train") & (res.baseline_mode != "cold_start")]
    ife = IFExplainer(iso, train_rows)
    out.models = dict(iso=iso, if_explainer=ife, alpha=alpha,
                      xai_global=dict(detector_importance=global_detector_importance(res),
                                      iforest_importance=ife.global_importance, shap_available=ife.ok))
    log("explainability ready (Shapley fusion + TreeSHAP Isolation Forest)" if ife.ok else "SHAP unavailable: IF section omitted")
    out.meta = dict(alpha=alpha, dow_factors=res.attrs.get("dow_factors", pd.DataFrame()).round(4).to_dict(),
                    thresholds=dict(open=config.THRESHOLD_OPEN, extend=config.THRESHOLD_EXTEND, hybrid=config.THRESHOLD_HYBRID,
                                    open_evidence=round(M.evidence_from_score(config.THRESHOLD_OPEN), 2)),
                    deep_consensus=dict(members=sel["members"], floor=sel["floor"], weight=config.DEEP_WEIGHT,
                                        hybrid_threshold=config.THRESHOLD_HYBRID,
                                        selection_source=sel["source"], operating_point_search=op_table,
                                        days_boosted=int((res.e_deep > 0).sum())),
                    built_at=pd.Timestamp.now().isoformat(timespec="seconds"))

    if inputs is not None:
        out.meta["lineage"] = inputs.lineage
    # Runtime returns results without touching official submission/artifact files.
    if not persist:
        if with_forecast:
            raise ValueError("Runtime detection must disable forecasting")
        return out
    if template is None:
        raise ValueError("A submission template is required when persisting files")
    # ---- submission file
    sub = template[["merchant_id", "date"]].merge(
        res[["merchant_id", "date", "is_anomaly", "anomaly_score"]], on=["merchant_id", "date"], how="left")
    missing = int(sub.is_anomaly.isna().sum())
    sub["is_anomaly"] = sub.is_anomaly.fillna(0).astype(int)
    sub["anomaly_score"] = sub.anomaly_score.fillna(0.0).round(4)
    sub["date"] = sub.date.dt.strftime("%Y-%m-%d")
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = config.OUTPUT_DIR / "y_pred_anomalies.csv"
    sub.to_csv(path, index=False)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    out.meta["submission"] = dict(path=str(path), rows=len(sub), flagged=int(sub.is_anomaly.sum()),
                                  missing_in_pipeline=missing, sha256=digest)
    log(f"wrote {path.name}: {len(sub)} rows, {int(sub.is_anomaly.sum())} flagged, sha256={digest[:12]}")

    if with_forecast:
        from ..extensions.forecast import run_forecast
        out.forecast = {"n_tx": run_forecast(res, "n_tx"), "amt_acc": run_forecast(res, "amt_acc")}
        log("forecast models trained & backtested: " + json.dumps(out.forecast["n_tx"]["metrics"]))

    config.ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    cols = [c for c in res.columns if not c.startswith(("ch_", "chdec_"))]
    res[cols].to_csv(config.ARTIFACT_DIR / "merchant_day_scores.csv", index=False)
    with open(config.ARTIFACT_DIR / "systemic_incidents.json", "w") as fh:
        json.dump(systemic, fh, indent=1, default=str)
    with open(config.ARTIFACT_DIR / "cleaning_report.json", "w") as fh:
        json.dump(cleaning, fh, indent=1)
    try:  # explainability + forecasts for the TechnoCraft API (served without the ML stack)
        from .export_insights import write_all
        write_all(res, alpha, out.models.get("if_explainer"), getattr(out, "forecast", None) or None)
        log("insights exported to artifacts/insights/")
    except Exception as exc:  # the export must never break a scoring run
        log(f"insights export skipped: {exc}")
    log("done")
    return out


if __name__ == "__main__":
    run_pipeline()
