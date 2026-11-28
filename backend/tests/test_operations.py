"""Operator screens computed from the AI engine's stored results (operations.py)."""

from datetime import date

from technocraft_backend import insights, operations


def test_overview_defaults_to_the_whole_dataset_and_counts_flagged_days():
    ov = operations.overview(None, None)
    period = ov["context"]["filters"]
    coverage = ov["context"]["coverage"]
    assert (period["start_date"], period["end_date"]) == (
        coverage["start_date"],
        coverage["end_date"],
    )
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


def test_overview_applies_merchant_and_data_split_filters():
    scores = insights.scores()
    merchant = scores.merchant_id.iloc[0]
    ov = operations.overview(None, None, merchant=merchant)
    assert [r["merchant_id"] for r in ov["map"]["rows"]] == [merchant]
    assert ov["context"]["filters"]["merchant_id"] == merchant
    period = ov["context"]["filters"]
    mine = scores[
        (scores.merchant_id == merchant)
        & (scores.date_str >= period["start_date"])
        & (scores.date_str <= period["end_date"])
    ]
    assert ov["kpis"]["current"]["transactions"] == int(mine.n_tx.sum())

    start, end = date(2026, 9, 1), date(2026, 10, 31)
    both = operations.overview(start, end)
    for split in scores.split.unique():
        only = operations.overview(start, end, split=split)
        rows = operations._slice(start.isoformat(), end.isoformat(), split=split)
        assert only["kpis"]["current"]["transactions"] == int(rows.n_tx.sum())
        assert only["context"]["filters"]["source_split"] == split
        assert only["kpis"]["current"]["transactions"] <= both["kpis"]["current"]["transactions"]


def test_overview_split_without_dates_shows_that_splits_own_period():
    scores = insights.scores()
    for split, key in (("train", "train_period"), ("test", "test_period")):
        ov = operations.overview(None, None, split=split)
        days = scores[scores.split == split].date_str
        period = ov["context"]["filters"]
        assert (period["start_date"], period["end_date"]) == (days.min(), days.max())
        assert ov["context"][key] == {"start_date": days.min(), "end_date": days.max()}
        assert ov["kpis"]["current"]["transactions"] == int(
            scores[scores.split == split].n_tx.sum()
        )
    # the evaluation period is compared with the historical days just before it
    test = operations.overview(None, None, split="test")
    assert test["kpis"]["comparison"]["available"]
    assert test["kpis"]["previous"]["transactions"] > 0


def test_a_period_starting_with_the_data_has_no_comparison_instead_of_a_drop():
    for split in ("train", None):
        kpis = operations.overview(None, None, split=split)["kpis"]
        assert kpis["comparison"]["available"] is False
        assert kpis["previous"] is None
        assert all(v is None for v in kpis["change"].values())
    later = operations.overview(date(2026, 9, 15), date(2026, 9, 21))["kpis"]
    assert later["comparison"]["available"] and later["previous"]["transactions"] > 0


def test_overview_can_be_narrowed_to_merchants_matching_a_channel_or_status():
    everyone = operations.overview(None, None)
    chosen = {r["merchant_id"] for r in everyone["map"]["rows"][:3]}
    ov = operations.overview(None, None, channel="Mobile App", merchant_scope=chosen)
    assert {r["merchant_id"] for r in ov["map"]["rows"]} == chosen
    assert ov["transaction_scope"] == {
        "payment_channel": "Mobile App",
        "transaction_status": None,
        "merchants": 3,
    }
    assert ov["context"]["filters"]["payment_channel"] == "Mobile App"
    assert everyone["transaction_scope"] is None
    none = operations.overview(None, None, status="Refunded", merchant_scope=set())
    assert none["map"]["rows"] == [] and none["kpis"]["current"]["transactions"] == 0


def test_channel_and_status_filters_use_the_official_transactions():
    import csv

    from technocraft_backend.ml import config as ml_config

    ov = operations.overview(None, None, channel="Mobile App", status="Declined")
    start, end = ov["context"]["filters"]["start_date"], ov["context"]["filters"]["end_date"]
    expected = set()
    for name in operations.TRANSACTION_FILES:
        with open(ml_config.DATA_DIR / name, newline="") as file:
            for row in csv.DictReader(file):
                day = row["transaction_date"][:10]
                if (
                    start <= day <= end
                    and row["payment_channel"] == "Mobile App"
                    and row["transaction_status"] == "Declined"
                ):
                    expected.add(row["merchant_id"])
    assert expected, "the evaluation period has declined Mobile App payments"
    assert {r["merchant_id"] for r in ov["map"]["rows"]} <= expected
    assert ov["transaction_scope"]["merchants"] == len(expected)
    # Unrecorded channels use the console's __MISSING__ value.
    assert operations.merchants_with("2026-01-01", "2026-12-31", channel="__MISSING__")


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
