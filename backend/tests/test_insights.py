"""Operator insights served from the AI engine's stored results (no database or ML extras)."""

from datetime import date

import pytest

from technocraft_backend import anomaly_results, insights
from technocraft_backend.ml import config as ml_config
from technocraft_backend.schemas import ActivityFilters


def test_anomaly_xai_reproduces_the_stored_score():
    scores = insights.scores()
    for item in anomaly_results.list_anomalies(ActivityFilters(), limit=200)[1]:
        detail = insights.anomaly_xai(item["id"])
        assert detail["merchant_id"] == item["merchant_id"]
        for day in detail["days"]:
            row = scores[
                (scores.merchant_id == detail["merchant_id"]) & (scores.date_str == day["date"])
            ]
            shapley = day["xai"]["shapley"]
            assert shapley["additivity_error"] < 1e-3
            assert abs(shapley["score"] - float(row.anomaly_score.iloc[0])) < 0.6
            assert day["xai"]["decision_trace"]
    assert insights.anomaly_xai("EP-9999") is None


def test_decision_trace_uses_the_learned_operating_point():
    lab = insights.model_lab()["lab"]
    assert lab["thresholds"]["open"] == insights._json("evaluation.json")["open_threshold"]


def test_triage_ranks_strictly_and_replays_history():
    queue = insights.triage()
    ranks = [i["rank"] for i in queue["incidents"]]
    assert ranks == list(range(1, len(ranks) + 1))
    scores = [i["priority_score"] for i in queue["incidents"]]
    assert scores == sorted(scores, reverse=True)
    assert sum(queue["status_counts"].values()) == len(queue["incidents"])
    early = insights.triage(date(2026, 10, 20))
    assert early["as_of"] == "2026-10-20"
    assert all(i["start"] <= "2026-10-20" for i in early["incidents"])
    clamped = insights.triage(date(2030, 1, 1))
    assert clamped["as_of"] == queue["last_date"]


def test_network_incident_groups_merchants():
    data = insights.network()
    assert data["incidents"]
    incident = data["incidents"][0]
    assert incident["flagged_merchants"] and incident["anomaly_ids"]
    assert max(d["merchants"] for d in data["simultaneous"]) >= len(incident["flagged_merchants"])


def test_brief_is_grounded_in_the_scored_days():
    brief = insights.brief("MER-5940")
    rows = insights.scores()[
        lambda d: (d.merchant_id == "MER-5940") & (d.date_str >= brief["start"])
    ]
    assert brief["current"]["transactions"] == int(rows.n_tx.sum())
    assert brief["rating"] in {"Stable", "Under watch", "Action needed"}
    assert all(e["anomaly_id"].startswith("EP-") for e in brief["episodes"])
    assert insights.brief("MER-UNKNOWN") is None


def test_forecast_reports_how_to_produce_it(monkeypatch, tmp_path):
    monkeypatch.setattr(ml_config, "ARTIFACT_DIR", tmp_path)
    with pytest.raises(insights.InsightUnavailable):
        insights.forecast("n_tx")
    assert insights.forecast_status()["available"] is False


def test_model_lab_bundles_the_model_card():
    lab = insights.model_lab()
    assert lab["card"]["selected_model"] == "hybrid_engine_deep_consensus"
    assert lab["lab"]["detector_importance"]
    assert lab["evaluation"]["train_metrics"]["tp"] >= 1


def test_xai_matches_live_anomalies_by_merchant_and_period():
    """Live detection numbers episodes itself: match the stored run by merchant and dates."""
    by_id = insights.anomaly_xai("EP-0016")
    start, end = by_id["days"][0]["date"], by_id["days"][-1]["date"]
    by_period = insights.anomaly_xai(
        "live-123", by_id["merchant_id"], date.fromisoformat(start), date.fromisoformat(end)
    )
    assert by_period["anomaly_id"] == "live-123"
    assert by_period["peak_date"] == by_id["peak_date"]
    assert [d["date"] for d in by_period["days"]] == [d["date"] for d in by_id["days"]]
    outside = insights.anomaly_xai("live-1", "MER-5940", date(1999, 1, 1), date(1999, 1, 2))
    assert outside is None
