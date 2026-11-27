"""Generalisation study of every anomaly detector (notebooks/03_generalisation_anomaly.ipynb).

One function, `evaluate_fold(train_merchants, test_merchants)`, runs the complete protocol for one
split and every model: the statistical engine is rebuilt with every label-dependent quantity learned
on the training merchants only, every detector is fitted on them, every threshold / operating point is
chosen on them, and predictions are returned for the held-out merchants only. The labels of the
held-out merchants are never read (they are only attached to the returned rows for scoring).

Split schemes used by the notebook:
* repeated stratified 5-fold merchant CV (3 different random partitions = 15 folds);
* leave-one-merchant-out (35 folds): each merchant is predicted by models that never saw any of its labels.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import config
from . import model as M
from . import zoo
from .evaluation import build, metrics
from .holdout import _pick, select_open_threshold, select_operating_point

KEEP = ["merchant_id", "date", "y", "anomaly_type", "pred", "score"]


def _thr_on_train(lab_tr, col="score"):
    grid = list(np.unique(np.quantile(lab_tr[col], np.linspace(0.90, 0.995, 40))))
    return _pick(lab_tr, col, grid, lambda df, t: df.assign(pred=(df[col] >= t).astype(int)))


def _decide(rr, t0, th):
    d = M.decide(rr.drop(columns=[c for c in ("is_anomaly", "episode_id", "criticality", "flag_reason") if c in rr]),
                 open_thr=t0, extend_thr=min(config.THRESHOLD_EXTEND, t0 - 5), hybrid_thr=th)
    return d[(d.split == "train") & d.y.notna()].assign(pred=lambda x: x.is_anomaly, score=lambda x: x.anomaly_score)


def evaluate_fold(train_m, test_m, models=None, members=None) -> dict:
    """Returns {model: dict(test=rows of held-out merchants, train_f1=in-sample F1 on training merchants)}."""
    zoo.seed_all()
    models = list(models or zoo.REGISTRY)
    members = list(members or zoo.load_selection()["members"])
    _, _, r = build(train_merchants=train_m, deep=False)
    r = zoo.prepare(r)
    lab_mask = ((r.split == "train") & r.y.notna()).to_numpy()
    out, ev = {}, {}
    for name in sorted(set(models) | set(members), key=lambda n: list(zoo.REGISTRY).index(n)):
        s, e, _ = zoo.model_evidence(name, r, train_m)
        ev[name] = e
        if name not in models:
            continue
        lab = r.loc[lab_mask, ["merchant_id", "date", "y", "anomaly_type"]].assign(score=s[lab_mask])
        thr = _thr_on_train(lab[lab.merchant_id.isin(train_m)])
        p = lab.assign(pred=(lab.score >= thr).astype(int))
        out[name] = dict(test=p[p.merchant_id.isin(test_m)][KEEP], train_f1=metrics(p[p.merchant_id.isin(train_m)])["f1"])
    # statistical engine alone (its own hysteresis decision layer)
    rr = M.fuse(r.copy(), deep_weight=0.0)
    t0 = select_open_threshold(rr, train_m)
    d = _decide(rr, t0, 101.0)
    out["statistical_engine"] = dict(test=d[d.merchant_id.isin(test_m)][KEEP], train_f1=metrics(d[d.merchant_id.isin(train_m)])["f1"],
                                     params=dict(engine_threshold=t0))
    # hybrid = engine + deep-ensemble consensus, operating point learned on training merchants
    rr = r.copy()
    rr["deep_consensus"] = np.median(np.vstack([ev[n] for n in members]), axis=0)
    k, t0, th, _ = select_operating_point(rr, train_m)
    d = _decide(M.fuse(rr, deep_weight=k), t0, th)
    out["hybrid_engine_deep_consensus"] = dict(test=d[d.merchant_id.isin(test_m)][KEEP],
                                               train_f1=metrics(d[d.merchant_id.isin(train_m)])["f1"],
                                               params=dict(deep_weight=k, engine_threshold=t0, hybrid_threshold=th))
    return out


def cluster_bootstrap(oof: pd.DataFrame, n: int = 2000, seed: int = config.SEED, others: dict | None = None):
    """Merchant-level (cluster) bootstrap of day-level F1: resample merchants with replacement.
    others: {name: oof} evaluated on the SAME resamples (paired comparison)."""
    rng = np.random.RandomState(seed)
    mers = oof.merchant_id.unique()
    groups = {m: g for m, g in oof.groupby("merchant_id")}
    og = {k: {m: g for m, g in v.groupby("merchant_id")} for k, v in (others or {}).items()}

    def f1(gs, pick):
        tp = sum(int(((g.y == 1) & (g.pred == 1)).sum()) for g in (gs[m] for m in pick))
        fp = sum(int(((g.y == 0) & (g.pred == 1)).sum()) for g in (gs[m] for m in pick))
        fn = sum(int(((g.y == 1) & (g.pred == 0)).sum()) for g in (gs[m] for m in pick))
        return 2 * tp / max(2 * tp + fp + fn, 1)
    base, oth = [], {k: [] for k in og}
    for _ in range(n):
        pick = rng.choice(mers, len(mers), replace=True)
        base.append(f1(groups, pick))
        for k, g in og.items():
            oth[k].append(f1(g, pick))
    return np.array(base), {k: np.array(v) for k, v in oth.items()}
