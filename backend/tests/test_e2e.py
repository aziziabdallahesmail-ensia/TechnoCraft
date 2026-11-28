"""Opt-in integration using an isolated local database and CDC/Kafka namespace.

Only a disposable local database is accepted. Fixtures derive from the official data;
they never replace the training or evaluation files.
"""

import hashlib
import os
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime
from importlib.util import find_spec

import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from technocraft_backend.analytics import Analytics, AnalyticsDatabase
from technocraft_backend.cli import load_data
from technocraft_backend.config import Settings
from technocraft_backend.connector import publication, register
from technocraft_backend.db import DATA_DIR, Store
from technocraft_backend.feature_store import Features
from technocraft_backend.monitoring import kafka_lag
from technocraft_backend.preprocessing import fit
from technocraft_backend.profiling import merchant_profile
from technocraft_backend.profiling_worker import cycle

pytestmark = pytest.mark.e2e


def wait_for(predicate, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.2)
    pytest.fail("Timed out waiting for pipeline progress; inspect worker and connector status")


def test_snapshot_live_latency_restart_and_replay(tmp_path):
    dsn = os.environ.get("E2E_DATABASE_URL")
    if not dsn:
        pytest.skip("Set E2E_DATABASE_URL to an isolated technocraft_e2e* database")
    connection = conninfo_to_dict(dsn)
    if connection.get("host") not in ("127.0.0.1", "localhost") or not connection.get(
        "dbname", ""
    ).startswith("technocraft_e2e"):
        pytest.fail("E2E tests require a localhost database named technocraft_e2e*")
    namespace = "satim_e2e_" + hashlib.sha256(connection["dbname"].encode()).hexdigest()[:8]
    settings = Settings(
        database_url=dsn,
        setup_database_url=dsn,
        cdc_database_url=make_conninfo("", **{**connection, "host": "postgres", "port": "5432"}),
        api_token="local_e2e_private_token_for_testing",
        kafka_servers=os.environ.get("E2E_KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:59092"),
        connect_url=os.environ.get("E2E_KAFKA_CONNECT_URL", "http://127.0.0.1:18083"),
        topic_prefix=namespace,
        consumer_group=namespace + "-features-v1",
        connector_name=namespace + "-postgres",
        slot_name=namespace,
        publication_name=namespace,
    )
    env = {
        **os.environ,
        "DATABASE_URL": dsn,
        "SETUP_DATABASE_URL": dsn,
        "CDC_DATABASE_URL": settings.cdc_database_url,
        "API_TOKEN": settings.api_token,
        "KAFKA_BOOTSTRAP_SERVERS": settings.kafka_servers,
        "KAFKA_CONNECT_URL": settings.connect_url,
        "KAFKA_TOPIC_PREFIX": settings.topic_prefix,
        "DEBEZIUM_CONNECTOR_NAME": settings.connector_name,
        "DEBEZIUM_SLOT_NAME": settings.slot_name,
        "DEBEZIUM_PUBLICATION_NAME": settings.publication_name,
    }
    database = Store(dsn).open()
    process = None
    detector = None
    detector_log = None
    log_path = tmp_path / "worker.log"
    log = log_path.open("w")

    def start(group=None):
        return subprocess.Popen(
            [
                sys.executable,
                "-c",
                "from technocraft_backend.cli import main; raise SystemExit(main())",
                "worker",
            ],
            env={**env, "KAFKA_CONSUMER_GROUP": group or settings.consumer_group},
            stdout=log,
            stderr=subprocess.STDOUT,
        )

    def stop():
        nonlocal process
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            process = None

    def insert(merchant, second=2):
        with database.connection() as conn:
            return conn.execute(
                "insert into public.training_transactions(merchant_id,masked_pan,"
                "transaction_date,amount,payment_channel,transaction_status,"
                "merchant_category) select %s,masked_pan,%s::timestamp,"
                "amount,'new local-test channel',transaction_status,merchant_category "
                "from public.training_transactions where id=1 returning id",
                (merchant, f"2026-11-27 00:01:{second:02d}"),
            ).fetchone()["id"]

    def published(source_id):
        result = database.transaction_result("v1", source_id)
        return result and result["published_at"]

    try:
        database.bootstrap()
        with database.connection() as conn:
            publication(conn, settings)
            count = conn.execute(
                "select count(*) as n from public.training_transactions"
            ).fetchone()["n"]
        if not count:
            load_data(database, DATA_DIR)
        artifact = fit(database.training_rows())
        database.save_artifact(artifact)
        features = Features(dsn, artifact, initialize=True)
        database.secure_feature_tables()
        assert artifact.unique_training_rows == 24429
        register(settings)
        # This arrival overlaps connector startup / snapshot and has no daily label.
        concurrent_merchant = f"E2E_SNAPSHOT_{time.time_ns()}"
        concurrent_id = insert(concurrent_merchant)
        process = start()

        def caught_up():
            assert process.poll() is None, "Feature worker exited; inspect its private log"
            status = database.status("v1")
            return (
                sum(status["records"].values()) == status["source_transactions"]
                and status["ingested_labels"] == 1890
                and status["pending_publications"] == 0
            )

        wait_for(caught_up)
        assert published(concurrent_id)
        assert features.online(concurrent_id)["payment_channel_01"] == 1
        status = database.status("v1")
        assert status["records"].get("duplicate") == 153
        assert status["records"].get("quarantined", 0) == 0
        print(
            f"\nBackfill: {status['source_transactions']} source records accounted for; "
            f"{status['cleaned_transactions']} canonical rows; 1890 labels"
        )

        profiling_run = None
        if find_spec("tslearn"):
            analytics_db = AnalyticsDatabase(dsn)
            try:
                profiling_run = cycle(settings, database, analytics_db)
                with analytics_db.session() as session:
                    profile = merchant_profile(Analytics(session, settings), concurrent_merchant)
                    assert profile.metrics.transaction_count == 1
                    assert profile.membership.run_id == profiling_run["run_id"]
            finally:
                analytics_db.close()

        timings = []
        for i in range(5):
            started = time.monotonic()
            source_id = insert(
                concurrent_merchant if i == 0 else f"E2E_LATENCY_{time.time_ns()}_{i}", second=i + 3
            )
            wait_for(lambda source_id=source_id: published(source_id), timeout=15)
            assert features.online(source_id)["hour"] == 0
            timings.append(time.monotonic() - started)
        assert max(timings) < 5, f"Live processing exceeded 5 seconds: {timings}"
        print(f"Live commit-to-Feast timings (seconds): {[round(v, 3) for v in timings]}")

        if profiling_run:
            analytics_db = AnalyticsDatabase(dsn)
            try:
                with analytics_db.session() as session:
                    profile = merchant_profile(Analytics(session, settings), concurrent_merchant)
                    assert profile.metrics.transaction_count == 2
                    assert profile.membership.run_id == profiling_run["run_id"]
                refreshed = cycle(settings, database, analytics_db)
                assert refreshed["run_id"] > profiling_run["run_id"]
                assert cycle(settings, database, analytics_db)["state"] == "unchanged"
                print("Live merchant profile and changed clustering snapshot followed CDC arrivals")
            finally:
                analytics_db.close()

        process.kill()
        process.wait(timeout=5)
        recovered_id = insert(f"E2E_RESTART_{time.time_ns()}")
        process = start()
        wait_for(lambda: published(recovered_id), timeout=40)
        wait_for(lambda: kafka_lag(settings).get("total") == 0, timeout=30)
        stop()
        before = database.status("v1")["cleaned_transactions"]
        replay_group = f"satim-e2e-replay-{time.time_ns()}"
        process = start(replay_group)
        replay_settings = replace(settings, consumer_group=replay_group)
        wait_for(lambda: kafka_lag(replay_settings).get("total") == 0, timeout=120)
        assert database.status("v1")["cleaned_transactions"] == before
        print("Hard restart and complete Kafka replay preserved canonical feature counts")
        if find_spec("torch"):
            from technocraft_backend.detection_features import DetectionFeatures
            from technocraft_backend.detection_inputs import completed_day

            DetectionFeatures(database, "v1", initialize=True)
            database.secure_feature_tables()
            day = completed_day()

            def closed_transaction(second):
                stamp = datetime.combine(day, datetime.min.time()).replace(
                    hour=12, minute=34, second=second, microsecond=time.time_ns() % 1000000
                )
                with database.connection() as conn:
                    return conn.execute(
                        "insert into public.training_transactions(merchant_id,masked_pan,"
                        "transaction_date,amount,payment_channel,transaction_status,"
                        "merchant_category) "
                        "select merchant_id,masked_pan,%s,amount,"
                        "payment_channel,transaction_status,merchant_category "
                        "from public.training_transactions where id=1 returning id",
                        (stamp,),
                    ).fetchone()["id"]

            first_id = closed_transaction(51)
            wait_for(lambda: published(first_id), timeout=15)
            detector_log = (tmp_path / "detection.log").open("w")
            detector = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    "from technocraft_backend.cli import main; raise SystemExit(main())",
                    "detection-worker",
                ],
                env={**env, "DETECTION_INTERVAL_SECONDS": "10"},
                stdout=detector_log,
                stderr=subprocess.STDOUT,
            )

            def evaluated(source_id, previous_run=None):
                assert detector.poll() is None, "Detection supervisor exited; inspect private log"
                with database.connection() as conn:
                    row = conn.execute(
                        "select r.id,r.cutoff from pipeline.detection_runs r join "
                        "pipeline.detection_coverage c on c.run_id=r.id "
                        "where r.state='completed' and c.source_id=%s and c.state='evaluated' "
                        "order by r.completed_at desc limit 1",
                        (source_id,),
                    ).fetchone()
                    return row if row and row["id"] != previous_run else None

            first_detection = wait_for(lambda: evaluated(first_id), timeout=300)
            assert first_detection["cutoff"] == day
            late_id = closed_transaction(52)
            wait_for(lambda: published(late_id), timeout=15)
            second_detection = wait_for(
                lambda: evaluated(late_id, first_detection["id"]), timeout=300
            )
            assert second_detection["cutoff"] == day
            print(
                "Automatic CDC → Feast → model reevaluation completed for a late closed-day arrival"
            )
    finally:
        if detector:
            detector.terminate()
            try:
                detector.wait(timeout=30)
            except subprocess.TimeoutExpired:
                detector.kill()
                detector.wait(timeout=5)
        if detector_log:
            detector_log.close()
        stop()
        database.close()
        log.close()
