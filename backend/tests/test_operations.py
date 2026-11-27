"""Operator screens computed from the AI engine's stored results (operations.py)."""

from datetime import date

from technocraft_backend import insights, operations


def test_overview_defaults_to_the_test_period_and_counts_flagged_days():
    ov = operations.overview(None, None)
    period = ov["context"]["filters"]
    assert period["start_date"] == ov["context"]["test_period"]["start_date"]
    scores = insights.scores()
    rows = scores[
        (scores.date_str >= period["start_date"]) & (scores.date_str <= period["end_date"])
    ]
    kpis = ov["kpis"]["current"]
    assert kpis["anomalous_days"] == int(rows.is_anomaly.sum())
    assert kpis["transactions"] == int(rows.n_tx.sum())
    assert kpis["merchants_affected"] == rows[rows.is_anomaly == 1].merchant_id.nunique()
    # map: one row per merchant, one cell per day, outlines exactly the flagged days
    flagged = sum(c["flagged"] for r in ov["map"]["rows"] for c in r["days"] if c)
    assert flagged == kpis["anomalous_days"]
    assert all(len(r["days"]) == len(ov["map"]["days"]) for r in ov["map"]["rows"])
    assert sum(t["days"] for t in ov["by_type"]) == kpis["anomalous_days"]
    assert len(ov["priorities"]) <= 5
    for d in ov["daily"]:
        assert d["low"] <= d["expected"] <= d["high"]


def test_overview_compares_with_the_previous_period_of_equal_length():
    ov = operations.overview(date(2026, 10, 25), date(2026, 10, 31))
    prev = operations._kpis(operations._slice("2026-10-18", "2026-10-24"))
    assert ov["kpis"]["previous"] == prev


def test_root_cause_finds_the_worst_rejection_day_and_hours():
    rc = operations.root_cause(None, None)
    assert rc["focus_day"] == rc["worst_day"]
    assert len(rc["channel_hour"]) == len(rc["channel_day"])
    assert all(len(r["hours"]) == 24 for r in rc["channel_hour"])

    # the worst day has the highest network rejection rate among the days shown
    def net(day_index):
        n = sum((r["days"][day_index] or {}).get("payments", 0) for r in rc["channel_day"])
        d = sum((r["days"][day_index] or {}).get("rejected", 0) for r in rc["channel_day"])
        return d / n if n else 0

    worst = rc["days"].index(rc["worst_day"])
    assert net(worst) == max(net(i) for i in range(len(rc["days"])))
    chosen = operations.root_cause(None, None, date.fromisoformat(rc["days"][0]))
    assert chosen["focus_day"] == rc["days"][0]


def test_merchant_directory_and_detail_agree():
    directory = operations.merchants(None, None)
    assert sum(directory["counts"].values()) == len(directory["items"])
    healths = [m["health"] for m in directory["items"]]
    assert healths == sorted(healths)  # least healthy first
    first = directory["items"][0]
    detail = operations.merchant(first["merchant_id"], None, None)
    assert detail["kpis"]["current"]["anomalous_days"] == first["anomaly_days"]
    assert sum(e["days"] for e in detail["episodes"]) == first["anomaly_days"]
    assert len(detail["hour_day"]["hours"]) == 24
    assert operations.merchant("MER-UNKNOWN", None, None) is None


def test_hour_by_hour_matches_the_scored_day():
    scores = insights.scores()
    row = scores[scores.n_tx > 0].iloc[0]
    hours = operations.anomaly_day_hours(row.merchant_id, row.date_str)
    total = sum(h["accepted"] + h["rejected"] + h["other"] for h in hours["hours"])
    assert total == int(row.n_tx)


def test_value_case_uses_measured_detection_quality():
    v = operations.value_case()
    ev = insights._json("evaluation.json")
    assert v["detection"]["engine"]["recall"] == round(ev["train_metrics"]["recall"], 4)
    assert v["detection"]["three_sigma"]["recall"] == round(
        ev["alternatives"]["A1_naive_3sigma"]["train"]["recall"], 4
    )
    assert v["episodes_observed"] > 0 and v["mean_impact_dzd"] > 0
