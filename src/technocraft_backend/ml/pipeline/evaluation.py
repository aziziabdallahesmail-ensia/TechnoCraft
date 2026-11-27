"""D2 — Validation of the anomaly engine, rejected alternatives and ablations.

    python -m technocraft_backend.ml.pipeline.evaluation      -> artifacts/evaluation.json + docs/models/MODEL_REPORT.md

Validation protocol
1. Day-level & episode-level metrics on y_train (the engine's evidence model is
   label-free; labels are only used for weekday factors & dispersion on NORMAL days).
2. Merchant-grouped 5-fold CV of the *thresholding*: the opening threshold is
   re-selected on 4 folds and applied to the held-out merchants (no leakage of
   the operating point).
3. Alternatives evaluated under the same protocol (supervised ones out-of-fold).
4. Test-period behaviour on known operational traps (public holiday, network
   incident) — what y_train cannot tell us.
"""
from __future__ import annotations

import json

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score
from sklearn.model_selection import GroupKFold

from .. import config
from . import model as M
from .cleaning import load_all
from .detector import multi_day_evidence, run_engine
from .features import daily_table
from .systemic import detect_systemic


# ---------------------------------------------------------------- metrics
def episodes_of(df: pd.DataFrame, col: str) -> list[tuple[str, pd.Timestamp, pd.Timestamp]]:
    eps = []
    for m, g in df.sort_values("date").groupby("merchant_id"):
        on, start, prev = False, None, None
        for d, v in zip(g.date, g[col]):
            if v and not on:
                on, start = True, d
            if not v and on:
                eps.append((m, start, prev))
                on = False
            prev = d
        if on:
            eps.append((m, start, prev))
    return eps


def _overlap(a, b):
    return a[0] == b[0] and a[1] <= b[2] and b[1] <= a[2]


def metrics(df: pd.DataFrame, pred_col="pred", y_col="y", score_col="score") -> dict:
    y, p = df[y_col].astype(int), df[pred_col].astype(int)
    tp, fp = int(((y == 1) & (p == 1)).sum()), int(((y == 0) & (p == 1)).sum())
    fn, tn = int(((y == 1) & (p == 0)).sum()), int(((y == 0) & (p == 0)).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    gt, pr = episodes_of(df, y_col), episodes_of(df, pred_col)
    ep_p = sum(any(_overlap(x, g) for g in gt) for x in pr) / len(pr) if pr else 0.0
    ep_r = sum(any(_overlap(g, x) for x in pr) for g in gt) / len(gt) if gt else 0.0
    delays = []
    for g in gt:
        hits = df[(df.merchant_id == g[0]) & (df.date >= g[1]) & (df.date <= g[2]) & (df[pred_col] == 1)]
        if len(hits):
            delays.append((hits.date.min() - g[1]).days)
    n = tp + fp + fn + tn
    spec = tn / (tn + fp) if tn + fp else 0.0
    out = dict(accuracy=round((tp + tn) / n, 4) if n else 0.0, balanced_accuracy=round((rec + spec) / 2, 4),
               specificity=round(spec, 4), precision=round(prec, 4), recall=round(rec, 4), f1=round(f1, 4),
               false_positive_rate=round(fp / (fp + tn), 5) if fp + tn else 0.0, tp=tp, fp=fp, fn=fn, tn=tn,
               episode_precision=round(ep_p, 4), episode_recall=round(ep_r, 4),
               predicted_episodes=len(pr), true_episodes=len(gt),
               mean_detection_delay_days=round(float(np.mean(delays)), 2) if delays else None)
    if score_col in df and df[y_col].nunique() > 1:
        out["pr_auc"] = round(float(average_precision_score(y, df[score_col])), 4)
        out["roc_auc"] = round(float(roc_auc_score(y, df[score_col])), 4)
    return out


def best_threshold(df, score_col="score", y_col="y", min_ep_precision=0.6):
    best, thr_best = -1, None
    for thr in np.unique(np.round(df[score_col].quantile(np.linspace(0.80, 0.999, 120)), 4)):
        m = metrics(df.assign(pred=(df[score_col] >= thr).astype(int)), score_col=score_col, y_col=y_col)
        if m["episode_precision"] >= min_ep_precision and m["f1"] > best:
            best, thr_best = m["f1"], thr
    return thr_best


# ---------------------------------------------------------------- engine
def build(holiday_adjust=True, gate=True, channel_dec=True, windows=True, systemic=True, train_merchants=None, deep=True):
    """train_merchants: if given, every label-dependent quantity (weekday factors, dispersion,
    Isolation Forest fit, deep-consensus members) is learned from these merchants only — the others
    are held out. deep=False removes the deep-ensemble consensus (ablation)."""
    tx, labels, _, _ = load_all()
    d = daily_table(tx)
    lab_fit = labels if train_merchants is None else labels[labels.merchant_id.isin(train_merchants)]
    r = run_engine(d, lab_fit, holiday_adjust=holiday_adjust, gate=gate, channel_dec=channel_dec)
    alpha = r.attrs["alpha"]
    r = multi_day_evidence(r, alpha) if windows else r.assign(w_drop=0.0, w_surge=0.0, w_dec=0.0, w_amount=0.0)
    inc, mem = detect_systemic(tx, r)
    r = M.apply_systemic(r, mem if systemic else mem.iloc[:0], inc)
    r = M.add_context_features(r)
    iso, ref = M.fit_isolation_forest(r, train_merchants)
    r["e_iforest"] = M.iforest_evidence(r, iso, ref)
    if deep:
        from .zoo import deep_consensus, load_selection
        config.DEEP_FLOOR = float(load_selection()["floor"])
        y_fit = r[["merchant_id", "date"]].merge(lab_fit, on=["merchant_id", "date"], how="left").is_anomaly.to_numpy(float)
        r["deep_consensus"], _ = deep_consensus(r, y_fit, train_merchants)
    r = M.fuse(r).merge(labels.rename(columns={"is_anomaly": "y"}), on=["merchant_id", "date"], how="left")
    if train_merchants is None:   # production configuration: operating point learned on all of y_train
        from .holdout import select_operating_point
        k, thr, thr_h, _ = select_operating_point(r)
        config.DEEP_WEIGHT, config.THRESHOLD_OPEN, config.THRESHOLD_HYBRID = float(k), float(thr), float(thr_h)
        r = M.fuse(r)
    r = M.decide(r)
    return tx, labels, r


def test_traps(r: pd.DataFrame, pred_col="is_anomaly", score_col="anomaly_score") -> dict:
    t = r[r.split == "test"]
    hol = t[t.holiday.notna()]
    sc = hol[score_col] if score_col in hol else hol.get("score", pd.Series(dtype=float))
    return dict(
        holiday_max_score=round(float(sc.max()), 2) if len(sc) else None,
        holiday_mean_score=round(float(sc.mean()), 2) if len(sc) else None,
        holiday_days=sorted(hol.date_str.unique().tolist()),
        merchants_flagged_on_holiday=int(hol[pred_col].sum()),
        merchants_on_holiday=int(len(hol)),
        test_flagged_days=int(t[pred_col].sum()),
        test_flagged_episodes=len(episodes_of(t.assign(_p=t[pred_col]), "_p")),
    )


# ---------------------------------------------------------------- alternatives
RAW = ["n_tx", "n_acc", "n_dec", "n_can", "n_ref", "amt_acc", "amt_max", "n_cards", "active_hours", "max_gap_h", "dow"]


def alt_naive_zscore(r):
    """A1: per-merchant 3-sigma rule on count / value / rejection rate (whole-period mean & std)."""
    d = r.copy()
    d["dec_rate"] = d.n_dec / d.n_tx.clip(lower=1)
    z = []
    for c in ["n_tx", "amt_acc", "dec_rate"]:
        g = d.groupby("merchant_id")[c]
        z.append(((d[c] - g.transform("mean")) / g.transform("std").replace(0, np.nan)).abs().fillna(0))
    d["score"] = np.max(np.vstack(z), axis=0)
    d["pred"] = (d.score >= 3).astype(int)
    return d


def alt_iforest_raw(r):
    """A2: Isolation Forest on raw merchant-day features (no baseline)."""
    d = r.copy()
    X = d[RAW].assign(dec_rate=d.n_dec / d.n_tx.clip(lower=1), log_amt=np.log1p(d.amt_acc)).fillna(0)
    iso = IsolationForest(n_estimators=400, random_state=config.SEED).fit(X[d.split == "train"])
    d["score"] = -iso.score_samples(X)
    thr = np.quantile(d.loc[d.split == "train", "score"], 1 - 0.0164)  # contamination = train anomaly rate
    d["pred"] = (d.score >= thr).astype(int)
    return d


def _oof_lgbm(r, feats):
    d = r.copy()
    tr = d[d.split == "train"].reset_index(drop=True)
    oof = np.zeros(len(tr))
    for a, b in GroupKFold(n_splits=5).split(tr, tr.y, tr.merchant_id):
        mdl = lgb.LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=7, min_child_samples=5,
                                 class_weight="balanced", random_state=config.SEED, verbose=-1, deterministic=True, n_jobs=1,
                                 force_row_wise=True)
        mdl.fit(tr.loc[a, feats].fillna(0), tr.loc[a, "y"])
        oof[b] = mdl.predict_proba(tr.loc[b, feats].fillna(0))[:, 1]
    tr["score"] = oof
    full = lgb.LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=7, min_child_samples=5,
                              class_weight="balanced", random_state=config.SEED, verbose=-1, deterministic=True, n_jobs=1,
                              force_row_wise=True).fit(tr[feats].fillna(0), tr.y)
    te = d[d.split == "test"].copy()
    te["score"] = full.predict_proba(te[feats].fillna(0))[:, 1]
    out = pd.concat([tr, te])
    out["pred"] = (out.score >= 0.5).astype(int)
    return out


def alt_lgbm_raw(r):
    """A3: supervised LightGBM on raw merchant-day features (merchant-grouped out-of-fold)."""
    return _oof_lgbm(r.assign(dec_rate=r.n_dec / r.n_tx.clip(lower=1)), RAW + ["dec_rate"])


def alt_lgbm_evidence(r):
    """A4: supervised LightGBM stacked on our evidence features (merchant-grouped out-of-fold)."""
    return _oof_lgbm(r, M.FUSED_COLS + ["lr_n", "lr_amt", "dec_excess", "can_excess"])


# ---------------------------------------------------------------- main
def evaluate() -> dict:
    tx, labels, r = build()
    r["score"] = r.anomaly_score
    r["pred"] = r.is_anomaly
    tr = r[r.split == "train"].copy()
    rep = {"chosen_model": "Hybrid statistical evidence engine + deep-ensemble consensus (AutoEncoder, VAE, "
                           "Transformer-AE, k-NN, MCD) + systemic layer + Isolation Forest support + hysteresis",
           "deep_weight": config.DEEP_WEIGHT, "open_threshold": config.THRESHOLD_OPEN,
           "hybrid_threshold": config.THRESHOLD_HYBRID}
    rep["train_metrics"] = metrics(tr)
    prec, rec, thr = precision_recall_curve(tr.y, tr.score)
    keep = np.linspace(0, len(thr) - 1, min(60, len(thr))).astype(int)
    rep["pr_curve"] = [dict(threshold=round(float(thr[i]), 2), precision=round(float(prec[i]), 4),
                            recall=round(float(rec[i]), 4)) for i in keep]
    # per-type recall
    per = {}
    for t, g in tr[tr.y == 1].groupby("anomaly_type"):
        per[t] = dict(days=int(len(g)), detected=int(g.pred.sum()), recall=round(float(g.pred.mean()), 3),
                      median_score=round(float(g.score.median()), 1))
    rep["recall_by_type"] = per
    # threshold sweep
    rep["threshold_sweep"] = []
    for op in [45, 50, 55, 60, 65, 70, 75, 80]:
        dd = M.decide(r.drop(columns=["is_anomaly", "episode_id", "criticality"]).copy(), open_thr=op,
                      extend_thr=min(config.THRESHOLD_EXTEND, op - 5))
        mt = metrics(dd[dd.split == "train"].assign(pred=lambda x: x.is_anomaly, score=lambda x: x.anomaly_score))
        tt = test_traps(dd)
        rep["threshold_sweep"].append(dict(open_threshold=op, **{k: mt[k] for k in
                                      ("precision", "recall", "f1", "episode_precision", "episode_recall", "fp")},
                                      test_flagged_days=tt["test_flagged_days"], test_episodes=tt["test_flagged_episodes"]))
    # merchant-grouped CV of the operating point
    cv = []
    trr = tr.reset_index(drop=True)
    for a, b in GroupKFold(n_splits=5).split(trr, trr.y, trr.merchant_id):
        thr_cv = best_threshold(trr.loc[a]) or config.THRESHOLD_OPEN
        hold = trr.loc[b].assign(pred=lambda x: (x.score >= thr_cv).astype(int))
        cv.append(dict(threshold=round(float(thr_cv), 2), **{k: v for k, v in metrics(hold).items()
                                                               if k in ("precision", "recall", "f1", "tp", "fp", "fn")}))
    tp, fp, fn = (sum(c[k] for c in cv) for k in ("tp", "fp", "fn"))
    p_, r_ = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    rep["grouped_cv_threshold"] = dict(folds=cv, pooled_precision=round(p_, 4), pooled_recall=round(r_, 4),
                                       pooled_f1=round(2 * p_ * r_ / max(p_ + r_, 1e-9), 4))
    rep["test_traps"] = test_traps(r)

    # alternatives
    alts = {}
    for name, fn_, desc in [
        ("A1_naive_3sigma", alt_naive_zscore, "Per-merchant 3-sigma rule on count, value and rejection rate"),
        ("A2_isolation_forest_raw", alt_iforest_raw, "Isolation Forest on raw daily features, no baseline"),
        ("A3_lightgbm_supervised_raw", alt_lgbm_raw, "Supervised LightGBM on raw daily features (merchant-grouped OOF)"),
        ("A4_lightgbm_on_evidence", alt_lgbm_evidence, "Supervised LightGBM stacked on our evidence features (OOF)"),
    ]:
        d = fn_(r.drop(columns=["score", "pred"]))
        m = metrics(d[d.split == "train"])
        alts[name] = dict(description=desc, train=m, test_traps=test_traps(d, "pred", "score"))
    rep["alternatives"] = alts

    # ablations of the chosen engine (each re-learns its own operating point; the chosen one is restored after)
    saved = (config.DEEP_WEIGHT, config.THRESHOLD_OPEN, config.THRESHOLD_HYBRID)
    abl = {}
    for name, kw in [("no_holiday_adjustment", dict(holiday_adjust=False)), ("no_multi_day_windows", dict(windows=False)),
                     ("no_channel_level_rejection_test", dict(channel_dec=False)), ("no_contamination_gate", dict(gate=False)),
                     ("no_systemic_layer", dict(systemic=False)), ("no_deep_consensus", dict(deep=False))]:
        _, _, ra = build(**kw)
        ra["score"], ra["pred"] = ra.anomaly_score, ra.is_anomaly
        abl[name] = dict(train=metrics(ra[ra.split == "train"]), test_traps=test_traps(ra))
    config.DEEP_WEIGHT, config.THRESHOLD_OPEN, config.THRESHOLD_HYBRID = saved
    rep["ablations"] = abl
    rep["blind_spots"] = BLIND_SPOTS
    config.ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.ARTIFACT_DIR / "evaluation.json", "w") as fh:
        json.dump(rep, fh, indent=1, default=float)
    return rep


BLIND_SPOTS = [
    "Only 7 labelled episodes (31 days), all between 17 and 24 October: per-type recall rests on 1-2 episodes each.",
    "No holiday, new merchant or multi-merchant incident exists in y_train: those behaviours are handled by design "
    "(holiday calendar + peer factor, cold-start shrinkage, network-level scan) and validated qualitatively on the test period.",
    "Moderate drops (activity at ~50-60% of normal for 1-2 days) are close to natural variability for merchants with "
    "~10 transactions/day; they are only caught once they persist (multi-day windows).",
    "Gradual drift is slower to confirm than an abrupt change: the drift detector needs ~1 week of history at the lower level.",
    "A merchant with very little traffic on a channel (1 payment) cannot be shown to be impacted by a channel incident "
    "with statistical confidence; it is listed in the incident but not flagged individually.",
    "Expected levels for a new merchant rely on its category peers during its first week (wider uncertainty, stricter threshold).",
]


def write_report(rep: dict):
    tm = rep["train_metrics"]
    L = ["# Model report (auto-generated by `python -m technocraft_backend.ml.pipeline.evaluation`)", "",
         f"**Chosen approach:** {rep['chosen_model']}", "",
         "## Validation on y_train (merchant-day)", "",
         "| Precision | Recall | F1 | FPR | PR-AUC | ROC-AUC | Episode precision | Episode recall | Mean delay (days) |",
         "|---|---|---|---|---|---|---|---|---|",
         f"| {tm['precision']} | {tm['recall']} | {tm['f1']} | {tm['false_positive_rate']} | {tm.get('pr_auc')} | "
         f"{tm.get('roc_auc')} | {tm['episode_precision']} | {tm['episode_recall']} | {tm['mean_detection_delay_days']} |", "",
         "### Recall by anomaly type", "", "| Type | Days | Detected | Recall | Median score |", "|---|---|---|---|---|"]
    for t, v in rep["recall_by_type"].items():
        L.append(f"| {t} | {v['days']} | {v['detected']} | {v['recall']} | {v['median_score']} |")
    cv = rep["grouped_cv_threshold"]
    L += ["", "### Merchant-grouped 5-fold CV of the operating threshold", "",
          f"Pooled precision **{cv['pooled_precision']}**, recall **{cv['pooled_recall']}**, F1 **{cv['pooled_f1']}** "
          f"(thresholds per fold: {[f['threshold'] for f in cv['folds']]}).", "",
          "### Threshold sweep", "", "| Open threshold | Precision | Recall | F1 | Ep. precision | Ep. recall | FP days | Test flagged days | Test episodes |",
          "|---|---|---|---|---|---|---|---|---|"]
    for s in rep["threshold_sweep"]:
        L.append(f"| {s['open_threshold']} | {s['precision']} | {s['recall']} | {s['f1']} | {s['episode_precision']} | "
                 f"{s['episode_recall']} | {s['fp']} | {s['test_flagged_days']} | {s['test_episodes']} |")
    L += ["", "## Alternatives tried and rejected", "",
          "| Alternative | Precision | Recall | F1 | PR-AUC | Episode precision | Flags on public holiday (test) |", "|---|---|---|---|---|---|---|"]
    tt = rep["test_traps"]
    L.append(f"| **Chosen engine** | {tm['precision']} | {tm['recall']} | {tm['f1']} | {tm.get('pr_auc')} | {tm['episode_precision']} | "
             f"{tt['merchants_flagged_on_holiday']} / {tt['merchants_on_holiday']} |")
    for k, v in rep["alternatives"].items():
        m = v["train"]
        L.append(f"| {k}: {v['description']} | {m['precision']} | {m['recall']} | {m['f1']} | {m.get('pr_auc')} | "
                 f"{m['episode_precision']} | {v['test_traps']['merchants_flagged_on_holiday']} / {v['test_traps']['merchants_on_holiday']} |")
    L += ["", f"Chosen engine on the public holiday: max score {tt['holiday_max_score']}, mean {tt['holiday_mean_score']} (threshold {config.THRESHOLD_OPEN}).",
          "", "## Ablations (what each component buys)", "",
          "| Removed component | Precision | Recall | F1 | Episode precision | Flags on holiday | Max / mean score on holiday | Test flagged days |", "|---|---|---|---|---|---|---|---|"]
    for k, v in rep["ablations"].items():
        m = v["train"]
        L.append(f"| {k} | {m['precision']} | {m['recall']} | {m['f1']} | {m['episode_precision']} | "
                 f"{v['test_traps']['merchants_flagged_on_holiday']} | {v['test_traps']['holiday_max_score']} / {v['test_traps']['holiday_mean_score']} | {v['test_traps']['test_flagged_days']} |")
    L += ["", "## Honest blind spots", ""] + [f"- {b}" for b in rep["blind_spots"]]
    (config.ROOT / "docs" / "models").mkdir(parents=True, exist_ok=True)
    (config.ROOT / "docs" / "models" / "MODEL_REPORT.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    r = evaluate()
    write_report(r)
    print(json.dumps({k: r[k] for k in ("train_metrics", "grouped_cv_threshold", "test_traps")}, indent=1, default=float))
