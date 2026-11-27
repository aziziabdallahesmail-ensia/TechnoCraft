import json
from datetime import UTC, datetime

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from technocraft_backend.api import create_app
from technocraft_backend.cli import initialize
from technocraft_backend.config import Settings
from technocraft_backend.feature_store import Features
from technocraft_backend.pipeline import Pipeline

pytestmark = pytest.mark.integration


def message(row, offset=0, table="training_transactions", op="c"):
    envelope = {
        "source": {
            "schema": "public",
            "table": table,
            "ts_ms": int(datetime.now(UTC).timestamp() * 1000),
        },
        "op": op,
        "after": row,
    }
    return (f"satim.public.{table}", 0, offset, json.dumps(envelope).encode())


class RecordingFeatures:
    def __init__(self):
        self.rows = {}
        self.fail = False

    def publish(self, rows):
        if self.fail:
            raise ConnectionError("test infrastructure failure")
        self.rows.update({row["transaction_id"]: row for row in rows})

    def online(self, transaction_id):
        return self.rows[transaction_id]


def test_duplicates_and_replays_have_one_effect(store, artifact, row):
    features = RecordingFeatures()
    pipeline = Pipeline(store, artifact, features)
    batch = [message(row), message(dict(row, id=2), offset=1)]
    pipeline.process(batch)
    pipeline.process(batch)
    assert len(features.rows) == 1
    assert store.transaction_result("v1", 1)["state"] == "published"
    assert store.transaction_result("v1", 2)["canonical_id"] == 1
    assert store.transaction_result("v1", 2)["state"] == "duplicate"
    assert store.status("v1")["cleaned_transactions"] == 1


def test_publication_failure_resumes_from_committed_history(store, artifact, row):
    features = RecordingFeatures()
    features.fail = True
    pipeline = Pipeline(store, artifact, features)
    with pytest.raises(ConnectionError):
        pipeline.process([message(row)])
    assert store.transaction_result("v1", 1)["state"] == "pending"
    assert store.status("v1")["pending_publications"] == 1
    features.fail = False
    pipeline.process([message(row)])
    assert store.status("v1")["pending_publications"] == 0
    assert store.status("v1")["events"] == {"processed": 1}


def test_quarantine_does_not_block_valid_records_or_daily_labels(store, artifact, row):
    pipeline = Pipeline(store, artifact, RecordingFeatures())
    bad = message(dict(row, transaction_date="invalid"))
    label = {
        "merchant_id": "new merchant with no transactions",
        "date": "2026-11-14",
        "is_anomaly": 1,
        "anomaly_type": "INTERRUPTION",
    }
    pipeline.process([bad, message(dict(row, id=2), 1), message(label, 0, table="training_labels")])
    pipeline.process([bad])
    assert store.transaction_result("v1", 1)["state"] == "quarantined"
    assert store.transaction_result("v1", 2)["state"] == "published"
    assert store.status("v1")["ingested_labels"] == 1


def test_feast_postgres_online_historical_and_registry_restart(store, artifact, row):
    features = Features(store.pool.conninfo, artifact, initialize=True)
    store.secure_feature_tables()
    Pipeline(store, artifact, features).process([message(row)])
    online = features.online(1)
    assert online["amount"] == float(row["amount"])
    assert len(online) == 28
    restarted = Features(store.pool.conninfo, artifact)
    assert restarted.online(1) == online
    entities = pd.DataFrame(
        {
            "transaction_id": [1],
            "event_timestamp": [pd.Timestamp(row["transaction_date"], tz="Africa/Algiers")],
        }
    )
    historical = restarted.historical(entities)
    assert historical.iloc[0]["amount"] == online["amount"]
    for name in artifact.feature_names:
        assert historical.iloc[0][name] == online[name]


def test_api_authentication_and_privacy(store, artifact, row):
    features = RecordingFeatures()
    Pipeline(store, artifact, features).process([message(row)])
    settings = Settings(database_url="unused", api_token="a-private-token-for-tests")
    app = create_app(settings, store=store, features=features)
    with TestClient(app) as client:
        assert client.get("/features/schema").status_code == 401
        headers = {"Authorization": f"Bearer {settings.api_token}"}
        schema = client.get("/features/schema", headers=headers)
        assert schema.status_code == 200
        assert len(schema.json()["features"]) == 28
        response = client.get("/transactions/1/features", headers=headers)
        assert response.status_code == 200
        assert "masked_pan" not in response.text
        assert row["masked_pan"] not in response.text


def test_artifact_is_immutable_and_source_rls_is_enabled(store, artifact, training_rows):
    from technocraft_backend.preprocessing import fit

    modified = fit([dict(training_rows[0], amount="123.45")])
    with pytest.raises(ValueError, match="immutable"):
        store.save_artifact(modified)
    with store.connection() as conn:
        secured = conn.execute(
            "select relrowsecurity from pg_class where oid='public.training_transactions'::regclass"
        ).fetchone()
        assert secured["relrowsecurity"]


def test_bootstrap_upgrades_existing_card_free_hosted_source_without_losing_rows(store, row):
    with store.connection() as conn:
        conn.execute(
            "insert into public.training_transactions(merchant_id,masked_pan,transaction_date,"
            "amount,payment_channel,transaction_status,merchant_category) "
            "values (%s,%s,%s,%s,%s,%s,%s)",
            tuple(
                row[key]
                for key in (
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
        conn.execute(
            "alter table public.training_transactions drop column masked_pan,"
            "drop column transaction_day,drop column source_split,drop column ingested_at"
        )
    store.bootstrap()
    store.bootstrap()
    records = list(store.training_rows())
    assert len(records) == 1
    assert "masked_pan" not in records[0]
    assert records[0]["source_split"] == "train"
    assert records[0]["transaction_day"] == records[0]["transaction_date"].date()


def test_local_initialization_reuses_source_and_frozen_artifact(store, artifact, monkeypatch):
    registered = []
    monkeypatch.setattr(
        "technocraft_backend.connector.register",
        lambda settings: registered.append(settings.version),
    )
    dsn = store.pool.conninfo
    settings = Settings(
        database_url=dsn,
        setup_database_url=dsn,
        cdc_database_url=dsn,
        api_token="private-initializer-test-token",
    )
    initialize(settings)
    initialize(settings)
    status = store.status("v1")
    assert status["source_transactions"] == 24582
    assert status["source_labels"] == 1890
    assert store.artifact("v1").checksum == artifact.checksum
    assert registered == ["v1", "v1"]
