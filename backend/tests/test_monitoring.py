"""Real PostgreSQL tests for operator APIs, independent of Kafka availability."""

from dataclasses import replace
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_pipeline import RecordingFeatures, message

from technocraft_backend import anomaly_results
from technocraft_backend.analytics import Analytics, AnalyticsDatabase
from technocraft_backend.api import create_app
from technocraft_backend.config import Settings
from technocraft_backend.pipeline import Pipeline
from technocraft_backend.schemas import ActivityFilters

pytestmark = pytest.mark.integration


@pytest.fixture
def monitoring(store, artifact, training_rows):
    """Official rows adapted only inside the disposable test database."""
    merchants = sorted({r["merchant_id"] for r in training_rows})[:3]
    first = dict(
        training_rows[0],
        id=1,
        merchant_id=merchants[0],
        source_split="train",
        transaction_date="2026-09-01T00:05:00",
        amount="100",
        transaction_status="Accepted",
    )
    rows = [
        first,
        dict(first, id=2),
        dict(
            first,
            id=3,
            amount="-20",
            transaction_date="2026-09-01T23:59:00",
            transaction_status="Declined",
        ),
        dict(
            first, id=4, merchant_id=merchants[1], amount="", transaction_date="2026-09-03T12:00:00"
        ),
        dict(first, id=5, transaction_date="invalid"),
        dict(first, id=6, amount="50", transaction_date="2026-08-31T12:00:00"),
    ]
    features = RecordingFeatures()
    pipeline = Pipeline(store, artifact, features)
    pipeline.process([message(r, i) for i, r in enumerate(rows)])
    labels = [
        {"merchant_id": merchant, "date": day, "is_anomaly": flag, "anomaly_type": kind}
        for merchant, day, flag, kind in [
            (merchants[0], "2026-09-01", 0, "NORMAL"),
            (merchants[0], "2026-09-02", 1, "INTERRUPTION"),
            (merchants[1], "2026-09-03", 0, "NORMAL"),
            (merchants[2], "2026-09-01", 0, "NORMAL"),
        ]
    ]
    pipeline.process([message(label, i, "training_labels") for i, label in enumerate(labels)])
    # Another preprocessing version must not double monitoring counts.
    second = replace(artifact, version="v2")
    store.save_artifact(second)
    Pipeline(store, second, features).process([message(first)])
    settings = Settings(
        database_url=store.pool.conninfo,
        api_token="private-monitoring-test-token",
        detection_results_source="artifacts",
    )
    app = create_app(settings, store=store, features=features)
    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer {settings.api_token}"
        yield client, merchants, rows, pipeline, settings


def get(client, path, **params):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_summary_uses_canonical_version_and_exact_amounts(monitoring, artifact):
    client, merchants, *_ = monitoring
    data = get(client, "/dashboard/summary", start_date="2026-09-01", end_date="2026-09-01")
    assert data["current"]["transaction_count"] == 2
    assert Decimal(data["current"]["total_amount"]) == 80
    assert Decimal(data["current"]["average_amount"]) == 40
    assert data["current"]["declined_count"] == 1
    assert data["current"]["declined_rate"] == 0.5
    assert data["previous"]["transaction_count"] == 1
    assert data["change_percent"]["transaction_count"] == 100
    assert data["change_percent"]["total_amount"] == 60
    default = get(client, "/dashboard/summary")
    assert default["context"]["filters"]["end_date"] == "2026-09-03"
    assert default["current"]["transaction_count"] == 4
    assert Decimal(default["current"]["total_amount"]) == Decimal(130) + Decimal(
        artifact.median_amount
    )
    filtered = get(
        client, "/dashboard/summary", transaction_status="Declined", merchant_id=merchants[0]
    )
    assert filtered["current"]["transaction_count"] == 1
    assert filtered["current"]["total_amount"] == "-20"


def test_trends_keep_local_boundaries_and_zero_days(monitoring):
    client, *_ = monitoring
    data = get(client, "/dashboard/trends", start_date="2026-09-01", end_date="2026-09-03")
    assert [point["transaction_count"] for point in data["items"]] == [2, 0, 1]
    assert data["items"][0]["timestamp"] == "2026-09-01T00:00:00+01:00"
    assert data["items"][1]["declined_rate"] is None
    hourly = get(
        client,
        "/dashboard/trends",
        start_date="2026-09-01",
        end_date="2026-09-01",
        granularity="hourly",
    )
    assert len(hourly["items"]) == 24
    assert hourly["items"][0]["transaction_count"] == 1
    assert hourly["items"][23]["transaction_count"] == 1


def test_breakdowns_facets_and_transaction_pages_agree(monitoring):
    client, merchants, *_ = monitoring
    filters = {"start_date": "2026-09-01", "end_date": "2026-09-03", "merchant_id": merchants[0]}
    summary = get(client, "/dashboard/summary", **filters)
    transactions = get(client, "/transactions", **filters)
    for dimension in ("merchant_id", "merchant_category", "payment_channel", "transaction_status"):
        data = get(client, "/dashboard/breakdown", group_by=dimension, **filters)
        assert (
            sum(item["transaction_count"] for item in data["items"])
            == summary["current"]["transaction_count"]
        )
        assert sum(Decimal(item["total_amount"]) for item in data["items"]) == Decimal(
            summary["current"]["total_amount"]
        )
    assert transactions["total"] == 2
    facets = get(client, "/filters", **filters)
    assert facets["merchant_ids"] == [merchants[0]]
    assert facets["transaction_statuses"] == ["Accepted", "Declined"]
    assert (
        get(client, "/transactions", **filters, limit=1, offset=1)["items"][0]["transaction_id"]
        == 1
    )
    assert get(client, "/transactions", **filters, payment_channel="absent")["total"] == 0
    assert get(client, "/transactions", source_split="live")["total"] == 0


def test_merchant_directory_includes_inactive_and_label_only_merchants(monitoring):
    client, merchants, *_ = monitoring
    data = get(client, "/merchants", start_date="2026-09-02", end_date="2026-09-02")
    assert data["total"] == 3
    assert all(item["transaction_count"] == 0 for item in data["items"])
    detail = get(client, f"/merchants/{merchants[2]}")
    assert detail["merchant"]["transaction_count"] == 0
    assert detail["merchant"]["last_transaction_at"] is None
    assert get(client, "/merchants", q=merchants[0])["total"] == 1
    assert get(client, "/merchants", q="%")["total"] == 0
    assert get(client, "/merchants", q="' OR 1=1 --")["total"] == 0
    assert client.get("/merchants/not-a-merchant").status_code == 404
    assert (
        client.get(f"/merchants/{merchants[0]}", params={"merchant_id": merchants[1]}).status_code
        == 422
    )


def test_transaction_alias_quarantine_privacy_and_live_updates(monitoring):
    client, merchants, rows, pipeline, _ = monitoring
    alias = get(client, "/transactions/2")
    assert alias["canonical_id"] == 1
    assert alias["is_duplicate"]
    assert alias["transaction"]["transaction_id"] == 1
    quarantined = get(client, "/transactions/5")
    assert quarantined["transaction"] is None
    assert quarantined["processing_state"] == "quarantined"
    assert client.get("/transactions/999999").status_code == 404
    pipeline.process(
        [
            message(
                dict(rows[0], id=7, source_split="live", transaction_date="2026-09-04T12:00:00"),
                offset=7,
            )
        ]
    )
    assert get(client, "/transactions", source_split="live")["total"] == 1
    assert (
        get(client, "/data/status")["freshness"]["latest_transaction_at"] == "2026-09-04T11:00:00Z"
    )
    for path in (
        "/dashboard/summary",
        "/dashboard/trends",
        "/filters",
        "/merchants",
        "/transactions",
        "/transactions/2",
        "/anomalies",
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert "masked_pan" not in response.text
        assert rows[0]["masked_pan"] not in response.text
        assert "fraud" not in response.text.lower()


def test_transaction_context_compares_with_the_merchants_previous_28_days(monitoring):
    client, merchants, *_ = monitoring
    # Merchant 0: one accepted 50 on 31 Aug (baseline); on 1 Sep 100 accepted + -20 declined.
    context = get(client, "/transactions/1/context")
    assert context["merchant_id"] == merchants[0]
    assert context["day"] == "2026-09-01"
    assert (context["baseline_start"], context["baseline_end"]) == ("2026-08-04", "2026-08-31")
    assert context["usual"]["transaction_count"] == 1
    assert context["same_day"]["transaction_count"] == 2
    assert context["amount_ratio"] == 2.0
    assert context["amount_level"] == "higher"
    assert context["volume_level"] == "higher"
    assert context["rejection_rate_change"] == 0.5
    assert context["rejection_level"] is None  # fewer than five payments that day
    # A duplicate source ID resolves to its canonical payment.
    assert get(client, "/transactions/2/context")["same_day"] == context["same_day"]
    # A merchant without history has no usual level to compare with.
    new = get(client, "/transactions/4/context")
    assert new["usual"]["transaction_count"] == 0
    assert new["amount_ratio"] is None and new["volume_level"] is None
    assert client.get("/transactions/5/context").status_code == 404  # quarantined
    assert client.get("/transactions/999999/context").status_code == 404


def test_anomalies_come_from_the_ai_engine_not_training_labels(monitoring):
    client, *_ = monitoring
    data = get(client, "/anomalies")
    assert data["availability"] == "available"
    assert data["total"] == len(anomaly_results.load().episodes)
    first = data["items"][0]
    assert get(client, f"/anomalies/{first['id']}")["merchant_id"] == first["merchant_id"]
    explanation = get(client, f"/anomalies/{first['id']}/explanation")
    assert explanation["explanation"] and explanation["contributing_factors"]
    filtered = get(client, "/anomalies", anomaly_type="INTERRUPTION", criticality="high")
    assert all(i["anomaly_type"] == "INTERRUPTION" for i in filtered["items"])
    for path in ("/anomalies/123", "/anomalies/123/explanation"):
        assert client.get(path).status_code == 404
    assert get(client, "/model")["submission"]["rows"] == 711


def test_dashboard_report_is_a_filtered_pdf_download(monitoring):
    client, merchants, *_ = monitoring
    params = {
        "start_date": "2026-09-01",
        "end_date": "2026-09-03",
        "merchant_id": merchants[0],
        "sections": ["summary", "channels", "anomalies"],
    }
    response = client.get("/reports/dashboard.pdf", params=params)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"] == (
        'attachment; filename="satim-network-report_2026-09-01_2026-09-03.pdf"'
    )
    assert response.content.startswith(b"%PDF")
    # Filters accept several values; any of them matches.
    several = client.get(
        "/reports/dashboard.pdf",
        params={"merchant_id": merchants[:2], "transaction_status": ["Accepted", "Declined"]},
    )
    assert several.status_code == 200, several.text
    assert several.content.startswith(b"%PDF")
    # Default period and every section when no parameters are given.
    assert client.get("/reports/dashboard.pdf").status_code == 200
    assert client.get("/reports/dashboard.pdf", headers={"Authorization": ""}).status_code == 401


@pytest.mark.parametrize(
    "path,params",
    [
        ("/dashboard/summary", {"start_date": "2026-09-03", "end_date": "2026-09-01"}),
        ("/dashboard/summary", {"start_date": "invalid"}),
        ("/dashboard/summary", {"start_date": "2025-01-01", "end_date": "2026-09-01"}),
        (
            "/dashboard/trends",
            {"granularity": "hourly", "start_date": "2026-08-01", "end_date": "2026-09-01"},
        ),
        ("/transactions", {"limit": 1000}),
        ("/transactions", {"offset": -1}),
        ("/transactions", {"sort_by": "amount;drop table pipeline.labels"}),
        ("/dashboard/breakdown", {"group_by": "masked_pan"}),
        ("/reports/dashboard.pdf", {"sections": "card_numbers"}),
        ("/reports/dashboard.pdf", {"source_split": ["train", "archive"]}),
        ("/reports/dashboard.pdf", {"start_date": "2025-01-01", "end_date": "2026-09-01"}),
    ],
)
def test_invalid_inputs_are_rejected(monitoring, path, params):
    client, *_ = monitoring
    assert client.get(path, params=params).status_code == 422


def test_runtime_role_can_read_metrics_without_public_table_grants(store):
    database = AnalyticsDatabase(store.pool.conninfo)
    try:
        with database.session() as session:
            session.execute(text("SET LOCAL ROLE technocraft_runtime"))
            assert session.execute(text("SHOW transaction_read_only")).scalar_one() == "on"
            analytics = Analytics(
                session,
                Settings(database_url=store.pool.conninfo, api_token="private-runtime-token"),
            )
            context = analytics.context(ActivityFilters())
            assert analytics.summary(context).current.transaction_count == 0
            assert analytics.merchants(context, None, "merchant_id", "asc", 10, 0).total == 0
    finally:
        database.close()


def test_freshness_distinguishes_running_stopped_and_unprocessed_source(monitoring, store):
    client, _, rows, _, settings = monitoring
    assert get(client, "/data/status")["freshness"]["state"] == "stale"
    store.heartbeat(settings.consumer_group, "v1", "running")
    assert get(client, "/data/status")["freshness"]["state"] == "current"
    store.heartbeat(settings.consumer_group, "v1", "stopped")
    assert get(client, "/data/status")["freshness"]["state"] == "stale"
    store.heartbeat(settings.consumer_group, "v1", "running")
    # Source records have arrived but have not yet been captured/processed.
    row = rows[0]
    with store.connection() as conn:
        for _ in range(8):
            conn.execute(
                "insert into public.training_transactions(merchant_id,masked_pan,"
                "transaction_date,amount,payment_channel,transaction_status,merchant_category) "
                "values (%s,%s,%s,%s,%s,%s,%s)",
                tuple(
                    row[k]
                    for k in (
                        "merchant_id",
                        "masked_pan",
                        "transaction_date",
                        "amount",
                        "payment_channel",
                        "transaction_status",
                        "merchant_category",
                    )
                ),
            )
    assert get(client, "/data/status")["freshness"]["state"] == "catching_up"
