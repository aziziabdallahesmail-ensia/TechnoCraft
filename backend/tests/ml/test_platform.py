"""AI-engine guarantees (imported from satim2). Needs the ML extras:

    cd backend && uv run --with-requirements requirements-ml.txt pytest -q tests/ml

Skipped automatically when torch / scikit-learn / LightGBM are not installed.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pandas as pd
import pytest

for _module in ("torch", "sklearn", "scipy", "lightgbm", "shap"):
    pytest.importorskip(_module)

pytestmark = pytest.mark.ml

from technocraft_backend.ml import config
from technocraft_backend.ml.extensions.assistant import Assistant
from technocraft_backend.ml.pipeline.explain import verify_facts
from technocraft_backend.ml.pipeline.run import run_pipeline
from technocraft_backend.ml.store import Store

ROOT = config.ROOT
PAN_RE = re.compile(r"\b\d{4} \d{2}\*\* \*{4} \d{4}\b")


@pytest.fixture(scope="module")
def results():
    return run_pipeline(with_forecast=False, verbose=False)


@pytest.fixture(scope="module")
def store(results):
    return Store(results)


def test_submission_matches_template(results):
    sub = pd.read_csv(config.OUTPUT_DIR / "y_pred_anomalies.csv")
    tpl = pd.read_csv(config.TEMPLATE)
    assert list(sub.columns) == ["merchant_id", "date", "is_anomaly", "anomaly_score"]
    assert len(sub) == len(tpl) == 711
    assert (sub[["merchant_id", "date"]].values == tpl[["merchant_id", "date"]].values).all()
    assert set(sub.is_anomaly.unique()) <= {0, 1}
    assert sub.anomaly_score.notna().all()
    # every flagged day has an explicit reason, and open/extend days respect their thresholds
    d = results.daily
    f = d[d.is_anomaly == 1]
    assert f.flag_reason.isin(["open", "extend", "onset", "bridge"]).all()
    assert (f[f.flag_reason == "open"].anomaly_score >= config.THRESHOLD_OPEN).all()
    assert (f[f.flag_reason == "extend"].anomaly_score >= config.THRESHOLD_EXTEND).all()


def test_pipeline_is_deterministic(results):
    h1 = results.meta["submission"]["sha256"]
    r2 = run_pipeline(with_forecast=False, verbose=False)
    assert r2.meta["submission"]["sha256"] == h1
    assert hashlib.sha256((config.OUTPUT_DIR / "y_pred_anomalies.csv").read_bytes()).hexdigest() == h1


def test_every_explanation_is_grounded(results):
    assert results.facts, "no explanation produced"
    for f in results.facts.values():
        v = verify_facts(f, results.tx)
        assert v["all_ok"], (f["merchant_id"], f["date"], v)
        for key in ("merchant_id", "date", "observed", "expected", "factors", "text_en", "text_fr"):
            assert key in f


def test_no_forbidden_wording_in_outputs(results, store):
    texts = []
    for f in results.facts.values():
        texts += [f["text_en"]["headline"], *f["text_en"]["details"], f["text_en"]["action"],
                  f["text_fr"]["headline"], *f["text_fr"]["details"], f["text_fr"]["action"]]
    a = Assistant(store)
    for q in ["what should I handle first", "anomalies this week", "forecast next week", "MER-2729"]:
        texts.append(a.ask(q)["answer"])
    blob = " ".join(texts).lower()
    for t in config.FORBIDDEN_TERMS:
        assert t not in blob


def test_no_forbidden_wording_in_source():
    files = [p for p in (ROOT.parent / "frontend" / "src").rglob("*") if p.is_file()]
    files += [p for p in (ROOT / "src" / "technocraft_backend" / "ml").rglob("*.py")]
    for p in files:
        txt = p.read_text(errors="ignore").lower()
        for t in config.FORBIDDEN_TERMS:
            assert t not in txt, f"'{t}' found in {p}"


def test_card_numbers_never_exposed(results, store):
    assert "masked_pan" not in results.tx.columns
    page = store.transactions(page=1, size=500)
    assert not PAN_RE.search(str(page))
    for m in store.merchants[:5]:
        assert not PAN_RE.search(str(store.merchant_detail(m)))


def test_assistant_refusals(store):
    a = Assistant(store)
    forbidden_q = "is MER-1000 committing " + config.FORBIDDEN_TERMS[0] + "?"
    assert a.ask(forbidden_q)["refused"]
    assert a.ask("give me the card numbers for MER-1000")["refused"]
    assert a.ask("what's the weather in Algiers?")["refused"]
    ans = a.ask("rejection rate on e-commerce on 5 Nov")
    assert not ans["refused"] and ans["evidence"]


def test_public_holiday_handled(results):
    d = results.daily
    hol = d[d.holiday.notna() & (d.split == "test")]
    assert len(hol) > 0
    assert hol.is_anomaly.sum() == 0
    assert hol.holiday_factor.min() < 0.5  # the holiday effect was measured, not ignored


def test_new_merchant_cold_start(results):
    d = results.daily
    first = d.groupby("merchant_id").date.min()
    new = first[first > first.min()].index
    for m in new:
        g = d[d.merchant_id == m].sort_values("date")
        assert g.baseline_mode.iloc[0] == "cold_start"


def test_api_smoke():
    from fastapi.testclient import TestClient
    import os
    os.environ["SATIM_LAZY"] = "1"
    from technocraft_backend.ml import main
    main.STORE = Store(run_pipeline(with_forecast=True, verbose=False))
    main.ASSISTANT = Assistant(main.STORE)
    c = TestClient(main.app)
    for u in ["/api/meta", "/api/kpis", "/api/series", "/api/heatmap", "/api/merchants", "/api/anomalies",
              "/api/incidents", "/api/forecast", "/api/rootcause", "/api/model", "/api/transactions"]:
        r = c.get(u)
        assert r.status_code == 200, u
    for a in c.get("/api/anomalies").json():   # every flagged day must serialise (incl. XAI)
        r = c.get(f"/api/anomalies/{a['merchant_id']}/{a['date']}")
        assert r.status_code == 200, (a["merchant_id"], a["date"])
        assert r.json()["verification"]["all_ok"]
    assert c.get("/api/anomalies/MER-1494/2026-11-01").status_code == 200   # a non-flagged day


def test_shapley_values_add_up_to_score(results):
    from technocraft_backend.ml.pipeline.xai import shapley_score
    d = results.daily
    sample = pd.concat([d[d.is_anomaly == 1], d[d.is_anomaly == 0].sample(200, random_state=0)])
    for _, r in sample.iterrows():
        sh = shapley_score(r)
        assert abs(sh["score"] - r.anomaly_score) < 0.01
        assert sh["additivity_error"] < 1e-6


def test_every_day_is_explainable_including_why_not(results, store):
    d = results.daily
    for m, day in [(r.merchant_id, r.date_str) for r in d.sample(40, random_state=1).itertuples()]:
        x = store.explanation(m, day)["xai"]
        assert x["why"] and x["decision_trace"] and x["normal_ranges"]
        rule = x["decision_trace"][-1]["rule"]
        flagged = int(d[(d.merchant_id == m) & (d.date_str == day)].is_anomaly.iloc[0]) == 1
        assert (rule in ("open", "extend", "onset", "bridge")) == flagged


def test_forecast_shap_reconstructs_prediction():
    import numpy as np
    r = run_pipeline(with_forecast=True, verbose=False)
    fc = r.forecast["n_tx"]["forecast"]
    for row in fc.head(20).itertuples():
        sh = row.shap
        pred = np.expm1(np.log1p(sh["level"]) + sh["base"] + sum(sh["values"].values()))
        lgb_key = next(k for k in row.members if k.startswith("lightgbm_quantile"))
        lgb_member = row.members[lgb_key]                   # SHAP explains the LightGBM model exactly
        assert abs(pred - lgb_member) < 0.05 * max(1, lgb_member)
        # the served P50 is the mean of the selected ensemble members
        served = [v for k, v in row.members.items() if "explainer only" not in k]
        assert abs(np.mean(served) - row.p50) < 1e-2 * max(1, row.p50)


# ----------------------------------------------------------------- anti-leakage guarantees
def test_engine_is_label_free():
    """The evidence engine must produce identical scores with or without y_train."""
    from technocraft_backend.ml.pipeline.cleaning import load_all
    from technocraft_backend.ml.pipeline.detector import run_engine, EV_COLS
    from technocraft_backend.ml.pipeline.features import daily_table
    tx, labels, _, _ = load_all()
    d = daily_table(tx)
    a = run_engine(d, labels)
    b = run_engine(d, labels.iloc[:0])
    pd.testing.assert_frame_equal(a[EV_COLS + ["exp_n_tx", "exp_amt_acc"]], b[EV_COLS + ["exp_n_tx", "exp_amt_acc"]])


def test_hidden_labels_cannot_influence_training():
    """Flipping the labels of held-out merchants must change neither the learned threshold
    nor the supervised models' predictions on those merchants."""
    from technocraft_backend.ml.pipeline.cleaning import load_all
    from technocraft_backend.ml.pipeline.evaluation import build
    from technocraft_backend.ml.pipeline.holdout import algo_lgbm_raw, holdout_split, select_open_threshold
    _, labels, _, _ = load_all()
    test_m = holdout_split(labels)
    train_m = sorted(set(labels.merchant_id) - set(test_m))
    _, _, r = build(train_merchants=train_m)
    flipped = r.copy()
    mask = flipped.merchant_id.isin(test_m) & flipped.y.notna()
    flipped.loc[mask, "y"] = 1 - flipped.loc[mask, "y"]
    assert select_open_threshold(r, train_m) == select_open_threshold(flipped, train_m)
    p1, _ = algo_lgbm_raw(r, train_m, test_m)
    p2, _ = algo_lgbm_raw(flipped, train_m, test_m)
    s1 = p1[p1.merchant_id.isin(test_m)].score.to_numpy()
    s2 = p2[p2.merchant_id.isin(test_m)].score.to_numpy()
    assert (abs(s1 - s2) < 1e-12).all()


# ----------------------------------------------------------------- deep-ensemble consensus guarantees
def test_deep_consensus_only_adds_detections(results):
    """Union rule: every day the statistical engine opens on its own is still flagged — the deep
    consensus can add detections (hybrid path), never remove one."""
    d = results.daily
    eng_open = d.score_engine >= config.THRESHOLD_OPEN + d.baseline_mode.eq("cold_start") * config.COLD_START_EXTRA
    assert (d[eng_open].is_anomaly == 1).all()
    assert (d.anomaly_score >= d.score_engine - 1e-6).all()


def test_deep_term_is_off_on_public_holidays(results):
    """y_train has no public holiday: the deep members never saw one (out of distribution), so holidays
    are judged by the holiday-aware engine alone."""
    d = results.daily
    assert (d[d.holiday.notna()].e_deep == 0).all()


def test_hidden_labels_cannot_influence_deep_consensus():
    """The one-class deep members are fitted on normal days of TRAINING merchants only: flipping the
    labels of held-out merchants must leave the consensus bit-for-bit unchanged."""
    import numpy as np
    from technocraft_backend.ml.pipeline.cleaning import load_all
    from technocraft_backend.ml.pipeline.evaluation import build
    from technocraft_backend.ml.pipeline.holdout import holdout_split
    from technocraft_backend.ml.pipeline.zoo import deep_consensus
    _, labels, _, _ = load_all()
    test_m = holdout_split(labels)
    train_m = sorted(set(labels.merchant_id) - set(test_m))
    _, _, r = build(train_merchants=train_m, deep=False)
    y = r.y.to_numpy(float)
    flipped = y.copy()
    mask = r.merchant_id.isin(test_m).to_numpy() & ~np.isnan(y)
    flipped[mask] = 1 - flipped[mask]
    members = ["autoencoder", "knn"]           # one deep + one classical member keeps the test fast
    a, _ = deep_consensus(r, y, train_m, members)
    b, _ = deep_consensus(r, flipped, train_m, members)
    assert np.array_equal(a, b)
