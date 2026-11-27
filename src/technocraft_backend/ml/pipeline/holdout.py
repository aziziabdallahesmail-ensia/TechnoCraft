"""Held-out TEST evaluation on y_train (labels of the test merchants are hidden).

    python -m technocraft_backend.ml.pipeline.holdout     -> artifacts/holdout_evaluation.json + docs/models/TEST_METRICS.md

Why split by MERCHANT (not by date): all 7 labelled episodes lie in 17-24 Oct; a
date split would put every anomaly in the test part and leave nothing to tune on.

Protocol (identical for every algorithm)
* Held-out merchants' labels are never seen: weekday factors, NB dispersion,
  Isolation Forest fit, decision thresholds and supervised models are all learned
  on TRAIN merchants only, then frozen and applied to TEST merchants.
* A) fixed stratified 70/30 split (3 of the 7 episode merchants + 30% of the others)
* B) 5-fold stratified merchant cross-validation: every merchant is in the test part
     exactly once -> out-of-fold predictions for all 1,890 labelled merchant-days.
"""
from __future__ import annotations

import json
import math

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from .. import config
from . import model as M
from .evaluation import RAW, build, metrics

OPEN_GRID = [45, 50, 55, 60, 65, 70, 75, 80]
MIN_EP_PREC = 0.6


def stratified_merchant_folds(labels: pd.DataFrame, n_folds: int, seed: int) -> list[list[str]]:
    rng = np.random.RandomState(seed)
    ep = sorted(labels[labels.is_anomaly == 1].merchant_id.unique())
    norm = sorted(set(labels.merchant_id) - set(ep))
    rng.shuffle(ep)
    rng.shuffle(norm)
    folds = [[] for _ in range(n_folds)]
    for i, m in enumerate(ep):
        folds[i % n_folds].append(m)
    for i, m in enumerate(norm):
        folds[(i + len(ep)) % n_folds].append(m)
    return folds


def holdout_split(labels, frac=0.3, seed=config.SEED):
    rng = np.random.RandomState(seed)
    ep = sorted(labels[labels.is_anomaly == 1].merchant_id.unique())
    norm = sorted(set(labels.merchant_id) - set(ep))
    test = list(rng.choice(ep, math.ceil(len(ep) * frac), replace=False)) + \
        list(rng.choice(norm, round(len(norm) * frac), replace=False))
    return sorted(test)


def _lab(r):
    return r[(r.split == "train") & r.y.notna()].copy()


F1_TOLERANCE = 0.01


def _pick(df_train, score_col, grid, decide_fn):
    """Select the operating point on TRAIN merchants only: among thresholds with episode precision
    >= 0.6, keep those within F1_TOLERANCE of the best F1 (the plateau) and take the CENTRE of the
    plateau (median) — the threshold with the largest margin on both sides. (Taking the plateau's
    upper edge was tried and rejected: on a flat plateau it jumped to 80 and missed an episode.)"""
    scores = []
    for thr in grid:
        d = decide_fn(df_train, thr)
        m = metrics(d.assign(score=d[score_col]))
        if m["episode_precision"] >= MIN_EP_PREC:
            scores.append((thr, m["f1"]))
    if not scores:
        return grid[len(grid) // 2]
    best = max(f for _, f in scores)
    plateau = sorted(t for t, f in scores if f >= best - F1_TOLERANCE)
    return plateau[(len(plateau) - 1) // 2]


def select_open_threshold(r: pd.DataFrame, merchants=None) -> int:
    """The engine's only supervised parameter: the opening threshold, learned from labelled
    merchant-days (optionally restricted to training merchants) with the plateau-centre rule."""
    base = r.drop(columns=[c for c in ("is_anomaly", "episode_id", "criticality", "flag_reason") if c in r])
    lab = _lab(r)
    if merchants is not None:
        lab = lab[lab.merchant_id.isin(merchants)]

    def dec(df, thr):
        out = M.decide(base.copy(), open_thr=thr, extend_thr=min(config.THRESHOLD_EXTEND, thr - 5))
        out = out.merge(df[["merchant_id", "date"]], on=["merchant_id", "date"])
        return out.assign(pred=out.is_anomaly)
    return _pick(lab, "anomaly_score", OPEN_GRID, dec)


def select_operating_point(r: pd.DataFrame, merchants=None, grid=None):
    """Learn the operating point from labelled merchant-days of `merchants` (all of y_train when None):
      1. engine threshold  T0  — plateau-centre rule on the statistical score alone (deep weight 0);
      2. for each deep weight k: hybrid threshold Tk >= T0 by the plateau-centre rule, the decision
         being the UNION engine-path | hybrid-path (model.decide);
      3. k itself by the same plateau-centre rule over k. (Taking the argmax over k was tried and
         rejected: the F1-vs-k curve is flat and the argmax drifts to the edge of the grid — see
         notebooks/01, 'selection-rule sensitivity'.)
    Returns (k, T0, Tk, table)."""
    from .zoo import load_selection
    drop = [c for c in ("is_anomaly", "episode_id", "criticality", "flag_reason") if c in r]
    r0 = M.fuse(r.drop(columns=drop), deep_weight=0.0)
    t0 = select_open_threshold(r0, merchants)
    if "deep_consensus" not in r:
        return 0.0, t0, 101.0, []
    grid = list(grid if grid is not None else load_selection()["weight_grid"])
    lab = _lab(r)
    if merchants is not None:
        lab = lab[lab.merchant_id.isin(merchants)]
    table = []
    for k in grid:
        rk = M.fuse(r.drop(columns=drop), deep_weight=k)

        def dec(df, th, rk=rk):
            out = M.decide(rk.copy(), open_thr=t0, extend_thr=min(config.THRESHOLD_EXTEND, t0 - 5), hybrid_thr=th)
            out = out.merge(df[["merchant_id", "date"]], on=["merchant_id", "date"])
            return out.assign(pred=out.is_anomaly)
        if k == 0:
            th = 101.0
        else:
            th = _pick(lab, "anomaly_score", [g for g in OPEN_GRID if g >= t0], dec)
        d = dec(lab, th)
        table.append(dict(weight=float(k), engine_threshold=int(t0), hybrid_threshold=float(th),
                          train_f1=metrics(d.assign(score=d.anomaly_score))["f1"]))
    best = max(t["train_f1"] for t in table)
    plateau = [t for t in table if t["train_f1"] >= best - F1_TOLERANCE]
    c = plateau[(len(plateau) - 1) // 2]
    return c["weight"], t0, c["hybrid_threshold"], table


# ------------------------------------------------------------------ algorithms
def algo_engine(train_m, test_m, deep=True, r=None):
    if r is None:
        _, _, r = build(train_merchants=train_m)
    r = r.copy()
    if deep:
        k, thr, thr_h, _ = select_operating_point(r, train_m)
    else:
        k, thr_h = 0.0, 101.0
    r = M.fuse(r, deep_weight=k)
    if not deep:
        thr = select_open_threshold(r, train_m)
    base = r.drop(columns=[c for c in ("is_anomaly", "episode_id", "criticality", "flag_reason") if c in r])

    def dec(df, thr):
        out = M.decide(base.copy(), open_thr=thr, extend_thr=min(config.THRESHOLD_EXTEND, thr - 5), hybrid_thr=thr_h)
        out = out.merge(df[["merchant_id", "date"]], on=["merchant_id", "date"])
        return out.assign(pred=out.is_anomaly)

    lab = _lab(r)
    full = dec(lab, thr)
    return full.assign(score=full.anomaly_score), dict(open_threshold=thr, deep_weight=k, hybrid_threshold=thr_h), r


def algo_3sigma(r, train_m, test_m):
    d = _lab(r)
    d["dec_rate"] = d.n_dec / d.n_tx.clip(lower=1)
    z = []
    for c in ["n_tx", "amt_acc", "dec_rate"]:
        g = d.groupby("merchant_id")[c]
        z.append(((d[c] - g.transform("mean")) / g.transform("std").replace(0, np.nan)).abs().fillna(0))
    d["score"] = np.max(np.vstack(z), axis=0)
    dec = lambda df, k: df.assign(pred=(df.score >= k).astype(int))
    k = _pick(d[d.merchant_id.isin(train_m)], "score", [2.0, 2.5, 3.0, 3.5, 4.0, 5.0], dec)
    return dec(d, k), dict(k_sigma=k)


def algo_iforest_raw(r, train_m, test_m):
    d = _lab(r)
    X = d[RAW].assign(dec_rate=d.n_dec / d.n_tx.clip(lower=1), log_amt=np.log1p(d.amt_acc)).fillna(0)
    tr = d.merchant_id.isin(train_m).to_numpy()
    iso = IsolationForest(n_estimators=400, random_state=config.SEED).fit(X[tr])
    d["score"] = -iso.score_samples(X)
    grid = list(np.quantile(d.score[tr], [0.90, 0.95, 0.97, 0.98, 0.985, 0.99, 0.995]))
    dec = lambda df, t: df.assign(pred=(df.score >= t).astype(int))
    t = _pick(d[tr], "score", grid, dec)
    return dec(d, t), dict(threshold=round(float(t), 4))


def _lgbm(r, feats, train_m):
    d = _lab(r)
    tr = d.merchant_id.isin(train_m).to_numpy()
    mdl = lgb.LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=7, min_child_samples=5,
                             class_weight="balanced", random_state=config.SEED, verbose=-1, deterministic=True,
                             force_row_wise=True, n_jobs=1)
    mdl.fit(d.loc[tr, feats].fillna(0), d.loc[tr, "y"].astype(int))
    d["score"] = mdl.predict_proba(d[feats].fillna(0))[:, 1]
    return d.assign(pred=(d.score >= 0.5).astype(int)), dict(threshold=0.5)


def algo_lgbm_raw(r, train_m, test_m):
    return _lgbm(r.assign(dec_rate=r.n_dec / r.n_tx.clip(lower=1)), RAW + ["dec_rate"], train_m)


def algo_lgbm_evidence(r, train_m, test_m):
    return _lgbm(r, M.FUSED_COLS + ["lr_n", "lr_amt", "dec_excess", "can_excess"], train_m)


ALGOS = [
    ("engine", "Chosen: statistical evidence engine + deep-ensemble consensus (AE, VAE, Transformer-AE, k-NN, MCD) + network layer + hysteresis"),
    ("engine_statistical_only", "Same engine without the deep-ensemble consensus (previous version)"),
    ("naive_3sigma", "A1 — per-merchant k-sigma rule (k tuned on train merchants)"),
    ("iforest_raw", "A2 — Isolation Forest on raw daily features (threshold tuned on train merchants)"),
    ("lgbm_raw", "A3 — supervised LightGBM on raw daily features"),
    ("lgbm_evidence", "A4 — supervised LightGBM on our evidence features"),
]


def run_split(train_m, test_m):
    preds, params = {}, {}
    eng, params["engine"], r = algo_engine(train_m, test_m)
    preds["engine"] = eng
    preds["engine_statistical_only"], params["engine_statistical_only"], _ = algo_engine(train_m, test_m, deep=False, r=r)
    for key, fn in [("naive_3sigma", algo_3sigma), ("iforest_raw", algo_iforest_raw),
                    ("lgbm_raw", algo_lgbm_raw), ("lgbm_evidence", algo_lgbm_evidence)]:
        preds[key], params[key] = fn(r, train_m, test_m)
    return preds, params


KEEP = ["merchant_id", "date", "y", "pred", "score", "anomaly_type"]


def evaluate_holdout() -> dict:
    from .cleaning import load_all
    _, labels, _, _ = load_all()
    merchants = sorted(labels.merchant_id.unique())
    rep = dict(protocol=__doc__.strip(), algorithms=dict(ALGOS))

    # ---------------- A) fixed 70/30 split
    test_m = holdout_split(labels)
    train_m = [m for m in merchants if m not in test_m]
    preds, params = run_split(train_m, test_m)
    lab_test = labels[labels.merchant_id.isin(test_m)]
    A = dict(test_merchants=test_m, n_test_merchants=len(test_m), n_train_merchants=len(train_m),
             test_rows=int(len(lab_test)), test_anomalous_days=int(lab_test.is_anomaly.sum()),
             test_episodes=int(lab_test[lab_test.is_anomaly == 1].merchant_id.nunique()), results={})
    for key, _ in ALGOS:
        p = preds[key]
        A["results"][key] = dict(params=params[key],
                                 train=metrics(p[p.merchant_id.isin(train_m)]),
                                 test=metrics(p[p.merchant_id.isin(test_m)]))
    rep["holdout_70_30"] = A

    # ---------------- B) 5-fold stratified merchant CV (out-of-fold)
    folds = stratified_merchant_folds(labels, 5, config.SEED)
    oof = {k: [] for k, _ in ALGOS}
    per_fold = {k: [] for k, _ in ALGOS}
    fold_params = []
    for fi, test_f in enumerate(folds):
        train_f = [m for m in merchants if m not in test_f]
        preds, params = run_split(train_f, test_f)
        fold_params.append(params)
        for key, _ in ALGOS:
            p = preds[key]
            t = p[p.merchant_id.isin(test_f)][[c for c in KEEP if c in p.columns]]
            oof[key].append(t)
            per_fold[key].append(metrics(t)["f1"])
    B = dict(folds=folds, fold_params=fold_params, results={})
    for key, _ in ALGOS:
        o = pd.concat(oof[key])
        m = metrics(o)
        by_type = {}
        for t, g in o[o.y == 1].groupby("anomaly_type"):
            by_type[t] = dict(days=int(len(g)), detected=int(g.pred.sum()), recall=round(float(g.pred.mean()), 3))
        B["results"][key] = dict(test_oof=m, f1_per_fold=per_fold[key],
                                 f1_mean=round(float(np.mean(per_fold[key])), 4),
                                 f1_std=round(float(np.std(per_fold[key])), 4), recall_by_type=by_type)
    rep["cv5_out_of_fold"] = B
    config.ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    (config.ARTIFACT_DIR / "holdout_evaluation.json").write_text(json.dumps(rep, indent=1, default=float))
    write_md(rep)
    return rep


def _row(name, m):
    return (f"| {name} | {m['accuracy']} | {m['balanced_accuracy']} | {m['precision']} | {m['recall']} | {m['f1']} | "
            f"{m['false_positive_rate']} | {m.get('pr_auc', '—')} | {m.get('roc_auc', '—')} | {m['episode_precision']} | "
            f"{m['episode_recall']} |")


HDR = ["| Algorithm | Accuracy | Balanced acc. | Precision | Recall | F1 | FPR | PR-AUC | ROC-AUC | Ep. precision | Ep. recall |",
       "|---|---|---|---|---|---|---|---|---|---|---|"]


def write_md(rep):
    A, B = rep["holdout_70_30"], rep["cv5_out_of_fold"]
    L = ["# Test metrics on held-out labels (auto-generated by `python -m technocraft_backend.ml.pipeline.holdout`)", "",
         "Labels of the test merchants are hidden: thresholds, weekday factors, dispersion, Isolation Forest and "
         "supervised models are learned on the training merchants only, then applied to the test merchants.", "",
         f"## A) Fixed stratified 70/30 split — {A['n_train_merchants']} train / {A['n_test_merchants']} test merchants",
         f"Test set: {A['test_rows']} merchant-days, {A['test_anomalous_days']} anomalous days, {A['test_episodes']} episodes. "
         f"Test merchants: {', '.join(A['test_merchants'])}.", "", "### TEST metrics", ""] + HDR
    for k, name in rep["algorithms"].items():
        L.append(_row(name, A["results"][k]["test"]))
    L += ["", "### TRAIN metrics (same split — compare with test to see over-fitting)", ""] + HDR
    for k, name in rep["algorithms"].items():
        L.append(_row(name, A["results"][k]["train"]))
    L += ["", "## B) 5-fold stratified merchant cross-validation — out-of-fold TEST metrics (all 1,890 labelled days)", ""] + HDR
    for k, name in rep["algorithms"].items():
        L.append(_row(name, B["results"][k]["test_oof"]))
    L += ["", "| Algorithm | F1 per fold | Mean ± std |", "|---|---|---|"]
    for k, name in rep["algorithms"].items():
        r = B["results"][k]
        L.append(f"| {name} | {r['f1_per_fold']} | {r['f1_mean']} ± {r['f1_std']} |")
    L += ["", "### Out-of-fold recall by anomaly type (chosen engine)", "", "| Type | Days | Detected | Recall |", "|---|---|---|---|"]
    for t, v in B["results"]["engine"]["recall_by_type"].items():
        L.append(f"| {t} | {v['days']} | {v['detected']} | {v['recall']} |")
    L += ["", "Note: accuracy is dominated by the 98% normal days (always predicting 'normal' scores ~0.98); "
          "F1, PR-AUC, balanced accuracy and episode metrics are the meaningful ones."]
    (config.ROOT / "docs" / "models" / "TEST_METRICS.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    rep = evaluate_holdout()
    for part in ("holdout_70_30", "cv5_out_of_fold"):
        print("==", part)
        for k in rep["algorithms"]:
            res = rep[part]["results"][k]
            m = res.get("test") or res.get("test_oof")
            print(f"  {k:15s} acc={m['accuracy']:.3f} bal={m['balanced_accuracy']:.3f} P={m['precision']:.3f} "
                  f"R={m['recall']:.3f} F1={m['f1']:.3f} PR-AUC={m.get('pr_auc', 0):.3f} epP={m['episode_precision']:.2f} epR={m['episode_recall']:.2f}")
