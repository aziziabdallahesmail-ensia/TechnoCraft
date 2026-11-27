"""satim's analytics Store, rebuilt from the engine's STORED results (no retraining).

The Docker image has no scipy / scikit-learn / torch, so instead of ``run_pipeline()`` this
module rebuilds ``Results`` from:

* ``data/*.csv`` cleaned with the engine's own cleaning step (pandas only),
* ``artifacts/merchant_day_scores.csv`` (scores, signals, episodes, health),
* ``artifacts/systemic_incidents.json``, ``cleaning_report.json``, ``evaluation.json``,
* ``artifacts/insights/*`` (explainability for every merchant-day, model-lab data,
  forecasts when a full run produced them) written by ``pipeline/export_insights.py``.

Every number served is the one the engine computed; nothing is re-estimated here.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .pipeline.cleaning import load_all
from .pipeline.explain import build_facts, render, verify_facts
from .pipeline.results import Results
from .store import Store, _f


def _read(path: Path):
    return json.loads(path.read_text()) if path.is_file() else None


def _apply_operating_point() -> dict | None:
    """The pipeline learns the thresholds from y_train; reuse them, not the config defaults."""
    ev = _read(Path(config.ARTIFACT_DIR) / "evaluation.json")
    if ev:
        config.DEEP_WEIGHT = float(ev.get("deep_weight", config.DEEP_WEIGHT))
        config.THRESHOLD_OPEN = float(ev.get("open_threshold", config.THRESHOLD_OPEN))
        config.THRESHOLD_HYBRID = float(ev.get("hybrid_threshold", config.THRESHOLD_HYBRID))
    return ev


def _forecast_frames(fc: dict) -> dict:
    def frame(records, dates=("date", "origin")):
        df = pd.DataFrame(records)
        for c in dates:
            if c in df:
                df[c] = pd.to_datetime(df[c])
        return df

    forecast = frame(fc.get("merchants", []))
    if "alert" in forecast:
        forecast["alert"] = forecast["alert"].where(forecast["alert"].notna(), None)
    return dict(
        target=fc["target"], forecast=forecast, network=frame(fc.get("network", [])),
        metrics=fc.get("metrics", {}), backtest=frame(fc.get("backtest_merchants", [])),
        importance={i["feature"]: i["mean_abs"] for i in fc.get("importance", [])},
        origin=fc.get("origin"), members=fc.get("members"), feature_labels=fc.get("feature_labels", {}),
    )


def load_stored_results() -> Results:
    art = Path(config.ARTIFACT_DIR)
    _apply_operating_point()
    tx, labels, _template, cleaning = load_all()
    tx["date"] = pd.to_datetime(tx["date"])

    daily = pd.read_csv(art / "merchant_day_scores.csv", dtype={"merchant_id": str, "date_str": str})
    daily["date"] = pd.to_datetime(daily["date"])
    systemic = _read(art / "systemic_incidents.json") or []
    lab = _read(art / "insights" / "model_lab.json") or {}

    flagged = daily[daily.is_anomaly == 1]
    ep = (flagged.groupby("episode_id")
          .agg(merchant_id=("merchant_id", "first"), start=("date_str", "min"), end=("date_str", "max"),
               days=("date", "size"), peak_score=("anomaly_score", "max"),
               signal=("signal", lambda s: s.value_counts().index[0]), split=("split", "first")).reset_index())
    peak_rows = flagged.sort_values("anomaly_score").drop_duplicates("episode_id", keep="last")
    ep["criticality"] = ep.episode_id.map(peak_rows.set_index("episode_id").criticality)

    ep_map = ep.set_index("episode_id").to_dict("index")
    sys_map = {s["incident_id"]: s for s in systemic}
    tx_by = {k: g for k, g in tx.groupby(["merchant_id", "date"])}
    facts = {}
    for _, row in flagged.iterrows():
        e = ep_map[row.episode_id]
        days = pd.date_range(e["start"], e["end"])
        episode = dict(episode_id=row.episode_id, start=e["start"], end=e["end"], length=int(e["days"]),
                       day_index=int(np.where(days == row.date)[0][0]) + 1)
        inc = sys_map.get(row.incident_id) if isinstance(row.incident_id, str) else None
        inc_s = None if inc is None else {k: inc[k] for k in ("incident_id", "merchants_impacted", "channel",
                                                              "hour_start", "hour_end")}
        f = build_facts(row, tx_by.get((row.merchant_id, row.date), tx.iloc[:0]), episode, inc_s)
        f["text_en"], f["text_fr"] = render(f, "en"), render(f, "fr")
        facts[(row.merchant_id, row.date_str)] = f

    sub_path = Path(config.OUTPUT_DIR) / "y_pred_anomalies.csv"
    submission = None
    if sub_path.is_file():
        sub = pd.read_csv(sub_path)
        submission = dict(path=str(sub_path), rows=int(len(sub)), flagged=int(sub.is_anomaly.sum()),
                          sha256=hashlib.sha256(sub_path.read_bytes()).hexdigest())
    insights_meta = _read(art / "insights" / "meta.json") or {}
    meta = dict(alpha=lab.get("dispersion_alpha"), thresholds=lab.get("thresholds"), submission=submission,
                built_at=insights_meta.get("built_at"), served_from="stored engine results")
    models = dict(alpha=lab.get("dispersion_alpha"), if_explainer=None,
                  xai_global=dict(detector_importance=lab.get("detector_importance", []),
                                  iforest_importance=lab.get("iforest_importance"),
                                  shap_available=bool(lab.get("shap_available"))))
    forecast = {}
    for target in ("n_tx", "amt_acc"):
        fc = _read(art / "insights" / f"forecast_{target}.json")
        if fc:
            forecast[target] = _forecast_frames(fc)
    return Results(tx=tx, daily=daily, labels=labels, systemic=systemic, members=pd.DataFrame(), facts=facts,
                   episodes=ep, cleaning=cleaning, forecast=forecast, meta=meta, models=models)


class StoredStore(Store):
    """satim's Store over stored results; explainability comes from the exported insights."""

    def load(self, results: Results | None = None):
        super().load(results or load_stored_results())
        self._xai = _read(Path(config.ARTIFACT_DIR) / "insights" / "xai.json") or {}
        fc = self.r.forecast.get("n_tx") or self.r.forecast.get("amt_acc") or {}
        self._fc_labels = fc.get("feature_labels", {})

    def explanation(self, m, date):
        f = self.r.facts.get((m, date))
        rows = self.daily[(self.daily.merchant_id == m) & (self.daily.date_str == date)]
        if rows.empty:
            return None
        row = rows.iloc[0]
        if f is None:
            day_tx = self.tx[(self.tx.merchant_id == m) & (self.tx.date == pd.Timestamp(date))]
            f = build_facts(row, day_tx, None, None)
            f["text_en"], f["text_fr"] = render(f, "en"), render(f, "fr")
            f["flagged"] = False
            # neutral wording: a day that was not flagged must not read like an alert
            f["text_en"]["headline"] = (f"{m} on {f['weekday_en']} {date}: {f['n_tx']} transactions (about {row.exp_n_tx:.0f} expected), "
                                        f"rejection rate {row.n_dec / max(row.n_tx, 1):.0%} — not flagged, within its normal range.")
            f["text_fr"]["headline"] = (f"{m} le {f['weekday_fr']} {date} : {f['n_tx']} transactions (environ {row.exp_n_tx:.0f} attendues), "
                                        f"taux de rejet {row.n_dec / max(row.n_tx, 1):.0%} — non signalé, dans sa plage normale.")
        else:
            f = dict(f, flagged=True)
        hours = self.tx[(self.tx.merchant_id == m) & (self.tx.date == pd.Timestamp(date))]
        hp = hours.groupby(["hour", "transaction_status"]).size().unstack(fill_value=0).reindex(range(24), fill_value=0)
        normal = self.daily[(self.daily.merchant_id == m) & (self.daily.is_anomaly == 0) & (self.daily.date < pd.Timestamp(date))].date
        th = self.tx[(self.tx.merchant_id == m) & (self.tx.date.isin(normal))]
        typical = (th.groupby("hour").size().reindex(range(24), fill_value=0) / max(len(normal), 1)).round(2).tolist()
        window = self.daily[(self.daily.merchant_id == m) & (self.daily.date >= pd.Timestamp(date) - pd.Timedelta(days=21))
                            & (self.daily.date <= pd.Timestamp(date) + pd.Timedelta(days=7))]
        evid = {c: _f(getattr(row, c), 2) for c in ["e_drop", "e_surge", "e_amount", "e_dec", "e_can", "e_ref", "e_channel",
                                                     "e_drift", "w_drop", "w_surge", "w_dec", "w_amount", "e_sys", "e_iforest", "e_deep",
                                                     "deep_consensus"]}
        xai = self._xai.get(f"{m}|{date}")
        return dict(facts=f, verification=verify_facts(f, self.tx), evidence=evid, xai=xai,
                    hourly=dict(hours=list(range(24)), by_status={c: hp[c].astype(int).tolist() for c in hp.columns}, typical=typical),
                    context_series=[dict(date=r.date_str, n_tx=int(r.n_tx), expected=_f(r.exp_n_tx, 1), score=_f(r.anomaly_score, 1),
                                         flag=int(r.is_anomaly), value=_f(r.amt_acc, 0), expected_value=_f(r.exp_amt_acc, 0),
                                         rejection_rate=_f(r.n_dec / max(r.n_tx, 1), 3)) for r in window.itertuples()])

    def _fc_shap(self, sh):  # instance method: labels come from the stored forecast, not the xai module
        items = [dict(feature=k, label=self._fc_labels.get(k, k), value=sh["features"].get(k), phi=v,
                      effect_pct=round((np.exp(v) - 1) * 100, 1)) for k, v in sh["values"].items()]
        items.sort(key=lambda x: -abs(x["phi"]))
        return dict(base=sh["base"], level=sh["level"], items=items,
                    formula="LightGBM explainer = expm1( log1p(level) + base + Σ contributions ); "
                            "served forecast = mean of the selected model(s) in artifacts/model_selection.json")

    def model_card(self):
        xg = dict(self.r.models.get("xai_global", {}))
        fi = self.r.forecast.get("n_tx", {}).get("importance", {})
        xg["forecast_importance"] = sorted([dict(feature=k, label=self._fc_labels.get(k, k), mean_abs=v) for k, v in fi.items()],
                                           key=lambda x: -x["mean_abs"])
        return dict(evaluation=self.evaluation, holdout=self.holdout, cleaning=self.r.cleaning, meta=self.r.meta, xai=xg,
                    forecast_metrics={k: v["metrics"] for k, v in self.r.forecast.items()})


_STORE: StoredStore | None = None
_LOCK = threading.Lock()


def get_store() -> StoredStore:
    global _STORE
    if _STORE is None:
        with _LOCK:
            if _STORE is None:
                _STORE = StoredStore()
    return _STORE
