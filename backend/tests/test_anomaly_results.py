"""AI-engine results served by the anomaly API (no database, Kafka, or ML extras needed)."""

from typing import get_args

import pandas as pd

from technocraft_backend import anomaly_results
from technocraft_backend.ml import config as ml_config
from technocraft_backend.schemas import (
    ActivityFilters,
    Anomaly,
    AnomalyExplanation,
    AnomalyType,
    ModelCard,
)


def test_episodes_match_the_scored_merchant_days():
    scores = pd.read_csv(ml_config.ARTIFACT_DIR / anomaly_results.SCORES_FILE)
    flagged = scores[scores.is_anomaly == 1]
    total, items = anomaly_results.list_anomalies(ActivityFilters(), limit=200)
    assert total == flagged.episode_id.nunique()
    assert sum(item["days"] for item in items) == len(flagged)
    ordered = [item["score"] for item in items]
    assert ordered == sorted(ordered, reverse=True)


def test_contract_matches_the_web_console():
    """Official taxonomy only, and scores on the 0-1 scale the console's meter expects."""
    _, items = anomaly_results.list_anomalies(ActivityFilters(), limit=200)
    assert {item["anomaly_type"] for item in items} <= set(get_args(AnomalyType))
    assert all(0 <= item["score"] <= 1 for item in items)
    assert {item["criticality"] for item in items} <= {"low", "medium", "high", "critical"}


def test_signal_mapping_agrees_with_training_labels():
    scores = pd.read_csv(ml_config.ARTIFACT_DIR / anomaly_results.SCORES_FILE)
    labels = pd.read_csv(ml_config.TRAIN_Y)
    both = scores.merge(labels, on=["merchant_id", "date"], suffixes=("", "_label"))
    hits = both[(both.is_anomaly == 1) & (both.is_anomaly_label == 1)]
    mapped = hits.signal.map(anomaly_results.SIGNAL_TO_TYPE)
    assert (mapped == hits.anomaly_type).mean() >= 0.9


def test_submission_agrees_with_served_scores():
    scores = pd.read_csv(ml_config.ARTIFACT_DIR / anomaly_results.SCORES_FILE)
    submission = pd.read_csv(ml_config.OUTPUT_DIR / anomaly_results.SUBMISSION_FILE)
    template = pd.read_csv(ml_config.TEMPLATE)
    assert len(submission) == len(template) == 711
    assert (submission[["merchant_id", "date"]].values == template.values[:, :2]).all()
    merged = submission.merge(scores, on=["merchant_id", "date"], suffixes=("", "_engine"))
    assert len(merged) == len(submission)
    assert (merged.is_anomaly == merged.is_anomaly_engine).all()


def test_every_episode_has_a_valid_grounded_explanation():
    _, items = anomaly_results.list_anomalies(ActivityFilters(), limit=200)
    for item in items:
        Anomaly.model_validate(anomaly_results.get_anomaly(item["id"]))
        explanation = AnomalyExplanation.model_validate(anomaly_results.explanation(item["id"]))
        assert explanation.contributing_factors
        assert item["merchant_id"] in explanation.explanation
        assert "fraud" not in (explanation.explanation + explanation.explanation_fr).lower()


def test_filters_and_unknown_ids():
    everything, _ = anomaly_results.list_anomalies(ActivityFilters(), limit=200)
    train, _ = anomaly_results.list_anomalies(ActivityFilters(source_split="train"), limit=200)
    test, _ = anomaly_results.list_anomalies(ActivityFilters(source_split="test"), limit=200)
    assert train + test == everything
    _, declined = anomaly_results.list_anomalies(ActivityFilters(), "SPIKE_DECLINED", limit=200)
    assert declined and all(item["anomaly_type"] == "SPIKE_DECLINED" for item in declined)
    _, critical = anomaly_results.list_anomalies(ActivityFilters(), level="critical", limit=200)
    assert critical and all(item["criticality"] == "critical" for item in critical)
    assert anomaly_results.get_anomaly("EP-9999") is None
    assert anomaly_results.explanation("EP-9999") is None


def test_model_card_reports_the_selected_model():
    card = ModelCard.model_validate(anomaly_results.model_card())
    assert card.selected_model == "hybrid_engine_deep_consensus"
    assert card.submission is not None and card.submission.rows == 711


def test_missing_artifacts_report_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(ml_config, "ARTIFACT_DIR", tmp_path)
    try:
        anomaly_results.load()
    except anomaly_results.ResultsUnavailable:
        return
    raise AssertionError("expected ResultsUnavailable")
