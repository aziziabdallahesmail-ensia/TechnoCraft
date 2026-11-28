"""Profile calculations and API snapshots use disposable, card-free canonical fixtures."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_pipeline import RecordingFeatures, message

from technocraft_backend.analytics import Analytics, AnalyticsDatabase
from technocraft_backend.api import create_app
from technocraft_backend.config import Settings
from technocraft_backend.pipeline import Pipeline
from technocraft_backend.profiling import (
    cluster_detail,
    cluster_summary,
    merchant_profile,
    normalize,
    overview,
    profile_metrics,
    snapshot,
    worker_group,
)
from technocraft_backend.profiling_fit import FittedSnapshot
from technocraft_backend.profiling_schemas import MerchantProfile
from technocraft_backend.profiling_worker import cycle, run, save_result
from technocraft_backend.schemas import Metrics, TrendPoint


def test_normalization_and_growth_do_not_confuse_scale_with_shape():
    counts = [1, 3, 2] * 10
    assert normalize(counts) == pytest.approx(normalize([c * 100 for c in counts]))
    assert normalize([4] * 30) == [0] * 30
    points = [
        Metrics(transaction_count=c, total_amount=Decimal("0.10") * c)
        for c in [0] * 16 + [2] * 7 + [4] * 7
    ]
    metrics = profile_metrics(points)
    assert metrics.seven_day_growth_percent == 100
    assert metrics.total_amount == Decimal("4.20")
    assert metrics.average_amount == Decimal("0.10")
    assert metrics.active_days == 14
    assert profile_metrics([Metrics()] * 30).declined_rate is None


@pytest.fixture
def profiling_db(store, artifact, training_rows):
    base = dict(training_rows[0])
    base.update(amount="0.10", transaction_status="Accepted", source_split="train")
    rows = []
    for merchant, multiplier, reverse in [
        ("profile-a", 1, False),
        ("profile-b", 2, False),
        ("profile-c", 1, True),
        ("profile-d", 2, True),
    ]:
        for day in range(30):
            count = (1 if (day < 15) != reverse else 3) * multiplier
            for second in range(count):
                rows.append(
                    dict(
                        base,
                        id=len(rows) + 1,
                        merchant_id=merchant,
                        transaction_date=(
                            datetime(2026, 9, 1) + timedelta(days=day, seconds=second)
                        ).isoformat(),
                    )
                )
    pipeline = Pipeline(store, artifact, RecordingFeatures())
    pipeline.process([message(row, i) for i, row in enumerate(rows)])
    settings = Settings(database_url=store.pool.conninfo, api_token="private-profiling-test-token")
    database = AnalyticsDatabase(settings.database_url)
    try:
        yield SimpleNamespace(
            store=store,
            artifact=artifact,
            base=base,
            pipeline=pipeline,
            settings=settings,
            database=database,
            next_id=len(rows) + 1,
        )
    finally:
        database.close()


def with_analytics(env, operation):
    with env.database.session() as session:
        return operation(Analytics(session, env.settings))


@pytest.mark.integration
def test_live_profiles_match_monitoring_and_handle_late_duplicate_and_new_records(profiling_db):
    env = profiling_db
    profile = with_analytics(env, lambda db: merchant_profile(db, "profile-a"))
    assert profile.eligibility == "eligible"
    assert len(profile.series) == 30
    assert profile.metrics.transaction_count == 60
    assert profile.metrics.total_amount == Decimal("6.00")
    assert profile.series[0].timestamp.isoformat() == "2026-09-01T00:00:00+01:00"
    late = dict(
        env.base, id=env.next_id, merchant_id="profile-a", transaction_date="2026-09-10T23:59:59"
    )
    env.pipeline.process([message(late, 5000)])
    env.pipeline.process([message(late, 5000), message(dict(late, id=env.next_id + 1), 5001)])
    live = with_analytics(env, lambda db: merchant_profile(db, "profile-a"))
    assert live.metrics.transaction_count == 61
    assert live.series[9].transaction_count == 2
    assert live.metrics.total_amount == Decimal("6.10")
    new = dict(
        late, id=env.next_id + 2, merchant_id="new-profile", transaction_date="2026-10-01T00:00:00"
    )
    env.pipeline.process([message(new, 5002)])
    fresh = with_analytics(env, lambda db: merchant_profile(db, "new-profile"))
    assert fresh.eligibility == "insufficient_history"
    assert sum(p.transaction_count for p in fresh.series) == 1
    assert fresh.series[0].average_amount is None
    # A second preprocessing version must never inflate the active profile.
    other = replace(env.artifact, version="v2")
    env.store.save_artifact(other)
    Pipeline(env.store, other, RecordingFeatures()).process([message(late)])
    assert (
        with_analytics(env, lambda db: merchant_profile(db, "profile-a")).metrics.transaction_count
        == 60
    )


@pytest.mark.integration
def test_partial_day_and_profile_eligibility(profiling_db):
    env = profiling_db
    with env.database.session() as session:
        data = snapshot(Analytics(session, env.settings), now=datetime(2026, 9, 30, 12, tzinfo=UTC))
    assert all(p.latest_day_provisional for p in data.profiles)
    with env.store.connection() as conn:
        conn.execute(
            "delete from pipeline.cleaned_transactions where merchant_id='profile-a' "
            "and transaction_day>'2026-09-01'"
        )
        conn.execute(
            "delete from pipeline.cleaned_transactions where merchant_id='profile-b' "
            "and transaction_day>='2026-09-01'"
        )
        # Keep an older record so the inactive merchant still exists in the universe.
        conn.execute(
            "update pipeline.cleaned_transactions set transaction_day='2026-08-01' "
            "where merchant_id='profile-c'"
        )
    inactive = with_analytics(env, lambda db: merchant_profile(db, "profile-c"))
    assert inactive.eligibility == "inactive"
    assert inactive.metrics.transaction_count == 0
    assert inactive.metrics.daily_count_variability is None
    with env.store.connection() as conn:
        conn.execute(
            "delete from pipeline.cleaned_transactions where merchant_id='profile-d' "
            "and extract(second from event_timestamp)>0"
        )
    constant = with_analytics(env, lambda db: merchant_profile(db, "profile-d"))
    assert constant.eligibility == "constant_activity"
    assert constant.normalized_counts == [0] * 30


@pytest.mark.integration
@pytest.mark.profiling
def test_clustering_is_deterministic_and_snapshot_drilldowns_are_pinned(profiling_db):
    pytest.importorskip("tslearn")
    from technocraft_backend.profiling_fit import fit

    env = profiling_db
    data = with_analytics(env, snapshot)
    result, repeated = fit(data), fit(data)
    assert len(result.clusters) == 2
    assert result.quality == repeated.quality
    assert result.members == repeated.members
    groups = {m["profile"]["merchant_id"]: m["cluster_id"] for m in result.members}
    assert groups["profile-a"] == groups["profile-b"]
    assert groups["profile-a"] != groups["profile-c"]
    run_id = save_result(env.store, data, result, 10)
    detail = with_analytics(env, lambda db: cluster_detail(db, 1, run_id, None, 1, 0))
    assert detail.total == 2 and len(detail.items) == 1
    assert isinstance(detail.items[0].profile.metrics.total_amount, Decimal)
    first = with_analytics(env, lambda db: cluster_detail(db, 1, run_id, "profile-a", 20, 0))
    assert first.total == 1
    env.store.heartbeat(worker_group("v1"), "v1", "running")
    assert with_analytics(env, overview).state == "current"
    assert cycle(env.settings, env.store, env.database)["state"] == "unchanged"
    late = dict(
        env.base, id=env.next_id, merchant_id="profile-a", transaction_date="2026-09-10T23:59:59"
    )
    env.pipeline.process([message(late, 7000)])
    assert with_analytics(env, overview).input_changed
    next_run = cycle(env.settings, env.store, env.database)
    assert next_run["run_id"] > run_id
    pinned = with_analytics(env, lambda db: cluster_detail(db, 1, run_id, "profile-a", 20, 0))
    assert pinned.items[0].profile.metrics.transaction_count == 60
    assert (
        with_analytics(env, lambda db: merchant_profile(db, "profile-a")).metrics.transaction_count
        == 61
    )
    env.store.heartbeat(worker_group("v1"), "v1", "retrying", 1, "RuntimeError")
    assert with_analytics(env, overview).state == "stale"
    assert with_analytics(env, overview).run.id == next_run["run_id"]


@pytest.mark.integration
def test_warming_auth_validation_and_not_found(profiling_db):
    env = profiling_db
    app = create_app(env.settings, store=env.store)
    with TestClient(app) as client:
        assert client.get("/profiling/clusters").status_code == 401
        client.headers["Authorization"] = f"Bearer {env.settings.api_token}"
        assert client.get("/profiling/clusters").json()["state"] == "warming_up"
        profile = client.get("/profiling/merchants/profile-a")
        assert profile.status_code == 200
        assert profile.json()["metrics"]["total_amount"] == "6.00"
        assert "masked_pan" not in profile.text
        assert client.get("/profiling/merchants/absent").status_code == 404
        assert client.get("/profiling/clusters/1").status_code == 422
        assert client.get("/profiling/clusters/1?run_id=999").status_code == 404
        assert client.get("/profiling/clusters/0?run_id=1").status_code == 422


@pytest.mark.integration
def test_saved_groups_are_readable_without_loading_tslearn(profiling_db):
    env = profiling_db
    data = with_analytics(env, snapshot)
    clusters, members = [], []
    for number, profiles in enumerate((data.profiles[:2], data.profiles[2:]), 1):
        clusters.append(
            cluster_summary(
                number, profiles[0].normalized_counts, profiles, profiles[0].merchant_id
            )
        )
        members.extend(
            {"profile": p.model_dump(mode="json"), "cluster_id": number, "distance": 0.0}
            for p in profiles
        )
    result = FittedSnapshot(clusters, members, {"silhouette_score": 0.9})
    run_id = save_result(env.store, data, result, 5)
    env.store.bootstrap()
    with env.store.connection() as conn:
        conn.execute("set local role technocraft_runtime")
        assert (
            conn.execute(
                "select count(*) as n from pipeline.profiling_memberships where run_id=%s",
                (run_id,),
            ).fetchone()["n"]
            == 4
        )
    env.store.heartbeat(worker_group("v1"), "v1", "running")
    with TestClient(create_app(env.settings, store=env.store)) as client:
        client.headers["Authorization"] = f"Bearer {env.settings.api_token}"
        response = client.get("/profiling/clusters")
        assert response.status_code == 200
        assert response.json()["state"] == "current"
        assert (
            response.json()["refresh_interval_seconds"] == env.settings.profiling_interval_seconds
        )
        assert response.json()["run"]["id"] == run_id
        assert response.json()["clusters"][0]["metrics"]["total_amount"] == "18.00"
        group = client.get(f"/profiling/clusters/1?run_id={run_id}&q=profile-a")
        assert group.status_code == 200
        assert group.json()["total"] == 1
        assert group.json()["items"][0]["profile"]["metrics"]["transaction_count"] == 60
        profile = client.get("/profiling/merchants/profile-a").json()
        assert profile["membership"]["run_id"] == run_id
        assert "masked_pan" not in response.text + group.text
    # Reopening the store simulates a worker restart: unchanged inputs must not fit again.
    assert cycle(env.settings, env.store, env.database)["state"] == "unchanged"
    with psycopg.connect(env.settings.database_url) as lease:
        lease.close()
        with pytest.raises(psycopg.OperationalError):
            save_result(env.store, data, result, 5, lease=lease)
    assert with_analytics(env, overview).run.id == run_id


@pytest.mark.integration
def test_snapshot_failure_rolls_back_and_worker_lease_prevents_overlap(profiling_db):
    env = profiling_db
    data = with_analytics(env, snapshot)
    invalid = SimpleNamespace(
        clusters=[],
        quality={},
        members=[
            {"profile": data.profiles[0].model_dump(mode="json"), "cluster_id": 99, "distance": 0.0}
        ],
    )
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        save_result(env.store, data, invalid, 1)
    assert with_analytics(env, overview).run is None
    with psycopg.connect(env.settings.database_url, autocommit=True) as lease:
        lease.execute("select pg_advisory_lock(hashtextextended(%s,0))", (worker_group("v1"),))
        assert run(env.settings, once=True)["state"] == "already_running"


@pytest.mark.integration
def test_catching_up_defers_fitting(profiling_db, monkeypatch):
    env = profiling_db
    with env.store.connection() as conn:
        conn.execute(
            "update pipeline.cleaned_transactions set published_at=null where transaction_id=1"
        )
    monkeypatch.setattr(
        "technocraft_backend.profiling_worker.fit",
        lambda _: pytest.fail("fit must not run while catching up"),
    )
    assert cycle(env.settings, env.store, env.database) == {"state": "catching_up"}


@pytest.mark.profiling
def test_insufficient_diversity_and_shifted_patterns():
    pytest.importorskip("tslearn")
    from technocraft_backend.profiling import InputSnapshot
    from technocraft_backend.profiling_fit import fit

    def profile(name, counts):
        start = datetime(2026, 9, 1, tzinfo=UTC)
        points = [
            TrendPoint(timestamp=start + timedelta(days=i), transaction_count=c)
            for i, c in enumerate(counts)
        ]
        return MerchantProfile(
            merchant_id=name,
            start_date=start.date(),
            end_date=(start + timedelta(days=29)).date(),
            first_seen=start.date(),
            last_transaction_at=start,
            latest_day_provisional=False,
            eligibility="eligible",
            metrics=profile_metrics(points),
            series=points,
            normalized_counts=normalize(counts),
        )

    a = [1] * 8 + [5] * 5 + [1] * 17
    shifted = [1] * 9 + [5] * 5 + [1] * 16
    b = [1] * 22 + [5] * 5 + [1] * 3
    profiles = [
        profile("a", a),
        profile("a-shift", shifted),
        profile("b", b),
        profile("b-scale", [v * 20 for v in b]),
    ]
    data = InputSnapshot(
        "v1", profiles[0].start_date, profiles[0].end_date, datetime.now(UTC), profiles
    )
    result = fit(data)
    groups = {m["profile"]["merchant_id"]: m["cluster_id"] for m in result.members}
    assert len(result.clusters) == 2
    assert groups["a"] == groups["a-shift"] != groups["b"]
    same = replace(data, profiles=[profile(str(i), a) for i in range(4)])
    assert not fit(same).clusters
