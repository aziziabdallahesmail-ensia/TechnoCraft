"""Live profiles and immutable cluster reads, without importing the fitting stack."""

import hashlib
import json
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func
from sqlmodel import select

from .analytics import Analytics, aggregates, dimension, metric_values, search_condition
from .models import CleanTransaction as T
from .models import ProfilingCluster, ProfilingMember, ProfilingRun, WorkerState
from .preprocessing import LOCAL_TIME
from .profiling_schemas import (
    ClusterDetail,
    ClusterMember,
    ClusterSummary,
    MerchantProfile,
    ProfileMembership,
    ProfileMetrics,
    ProfilingOverview,
    ProfilingRunInfo,
)
from .schemas import ActivityFilters, GroupMetrics, Metrics, TrendPoint

CONFIG = {
    "algorithm": "dtw_kmeans",
    "window_days": 30,
    "normalization": "per_merchant_mean_variance",
    "random_state": 42,
    "n_init": 3,
    "max_iter": 30,
    "max_iter_barycenter": 20,
    "sakoe_chiba_radius": 2,
    "min_clusters": 2,
    "max_clusters": 6,
    "min_cluster_members": 2,
    "implementation_version": 1,
}


def worker_group(version):
    return f"merchant-profiling-{version}"


def profile_metrics(points, active_merchants=1):
    count = sum(p.transaction_count for p in points)
    total = sum((p.total_amount for p in points), Decimal(0))
    accepted = sum(p.accepted_count for p in points)
    declined = sum(p.declined_count for p in points)
    counts = [p.transaction_count for p in points]
    mean = statistics.fmean(counts) if counts else 0
    previous = sum(counts[-14:-7])
    return ProfileMetrics(
        transaction_count=count,
        total_amount=total,
        average_amount=total / count if count else None,
        active_merchants=active_merchants if count else 0,
        accepted_count=accepted,
        declined_count=declined,
        declined_rate=declined / count if count else None,
        active_days=sum(c > 0 for c in counts),
        average_daily_transactions=mean,
        daily_count_variability=statistics.pstdev(counts) / mean if mean else None,
        seven_day_growth_percent=(sum(counts[-7:]) - previous) / previous * 100
        if previous
        else None,
    )


def normalize(counts):
    mean, std = statistics.fmean(counts), statistics.pstdev(counts)
    return [(c - mean) / std for c in counts] if std else [0.0] * len(counts)


def combine_breakdowns(profiles, attribute):
    buckets = defaultdict(list)
    for profile in profiles:
        for item in getattr(profile, attribute):
            buckets[item.key].append(item)
    result = []
    for key, values in buckets.items():
        metrics = profile_metrics(values, active_merchants=len(values))
        result.append(
            GroupMetrics(key=key, **metrics.model_dump(include=set(Metrics.model_fields)))
        )
    return sorted(result, key=lambda item: (-item.transaction_count, item.key))


def cluster_summary(cluster_id, centroid, profiles, representative):
    points = []
    for day in range(CONFIG["window_days"]):
        values = profile_metrics([p.series[day] for p in profiles])
        points.append(values)
    return ClusterSummary(
        cluster_id=cluster_id,
        name=f"Group {cluster_id}",
        member_count=len(profiles),
        centroid=centroid,
        metrics=profile_metrics(points, active_merchants=len(profiles)),
        channel_breakdown=combine_breakdowns(profiles, "channel_breakdown"),
        category_breakdown=combine_breakdowns(profiles, "category_breakdown"),
        representative_merchant_id=representative,
    )


@dataclass
class InputSnapshot:
    version: str
    start_date: date
    end_date: date
    cutoff_at: datetime
    profiles: list[MerchantProfile]

    @property
    def fingerprint(self):
        data = {
            "version": self.version,
            "start_date": str(self.start_date),
            "end_date": str(self.end_date),
            "config": CONFIG,
            "profiles": [
                p.model_dump(mode="json", exclude={"latest_day_provisional"}) for p in self.profiles
            ],
        }
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def snapshot(analytics: Analytics, merchant_id=None, *, now=None):
    """Bulk GROUP BYs share the caller's repeatable-read snapshot with existing metrics."""
    now = now or datetime.now(UTC)
    session, version = analytics.session, analytics.version
    latest = session.exec(select(func.max(T.transaction_day)).where(T.version == version)).one()
    end = latest or now.astimezone(LOCAL_TIME).date()
    start = end - timedelta(days=CONFIG["window_days"] - 1)
    base = [T.version == version]
    if merchant_id is not None:
        base.append(T.merchant_id == merchant_id)
    universe = session.exec(
        select(T.merchant_id, func.min(T.transaction_day), func.max(T.event_timestamp))
        .where(*base)
        .group_by(T.merchant_id)
        .order_by(T.merchant_id)
    ).all()
    period = [*base, T.transaction_day >= start, T.transaction_day <= end]
    daily = defaultdict(dict)
    for row in session.execute(
        select(T.merchant_id, T.transaction_day, *aggregates())
        .where(*period)
        .group_by(T.merchant_id, T.transaction_day)
    ).mappings():
        daily[row["merchant_id"]][row["transaction_day"]] = Metrics(
            **metric_values({k: v for k, v in row.items() if k in Metrics.model_fields})
        )
    breakdowns = {}
    for name in ("payment_channel", "merchant_category"):
        values = defaultdict(list)
        key = dimension(name)
        for row in session.execute(
            select(T.merchant_id, key.label("key"), *aggregates())
            .where(*period)
            .group_by(T.merchant_id, key)
            .order_by(func.count().desc(), key)
        ).mappings():
            values[row["merchant_id"]].append(
                GroupMetrics(**metric_values({k: v for k, v in row.items() if k != "merchant_id"}))
            )
        breakdowns[name] = values
    profiles = []
    for merchant, first, last in universe:
        points = []
        for index in range(CONFIG["window_days"]):
            day = start + timedelta(days=index)
            metrics = daily[merchant].get(day, Metrics())
            points.append(
                TrendPoint(
                    timestamp=datetime.combine(day, time.min, LOCAL_TIME), **metrics.model_dump()
                )
            )
        metrics = profile_metrics(points)
        counts = [p.transaction_count for p in points]
        eligibility = "eligible"
        if first > start:
            eligibility = "insufficient_history"
        elif not metrics.transaction_count:
            eligibility = "inactive"
        elif not statistics.pstdev(counts):
            eligibility = "constant_activity"
        profiles.append(
            MerchantProfile(
                merchant_id=merchant,
                start_date=start,
                end_date=end,
                first_seen=first,
                last_transaction_at=last,
                latest_day_provisional=end >= now.astimezone(LOCAL_TIME).date(),
                eligibility=eligibility,
                metrics=metrics,
                series=points,
                normalized_counts=normalize(counts),
                channel_breakdown=breakdowns["payment_channel"][merchant],
                category_breakdown=breakdowns["merchant_category"][merchant],
            )
        )
    return InputSnapshot(version, start, end, now, profiles)


def latest_run(session, version, run_id=None):
    query = select(ProfilingRun).where(ProfilingRun.version == version)
    if run_id is not None:
        query = query.where(ProfilingRun.id == run_id)
    return session.exec(query.order_by(ProfilingRun.id.desc()).limit(1)).first()


def run_info(run):
    return ProfilingRunInfo(
        **run.model_dump(),
        silhouette_score=run.quality.get("silhouette_score"),
        candidate_scores=run.quality.get("candidate_scores", {}),
        latest_day_provisional=run.end_date >= run.cutoff_at.astimezone(LOCAL_TIME).date(),
    )


def overview(analytics):
    session, version = analytics.session, analytics.version
    run = latest_run(session, version)
    worker = session.get(WorkerState, worker_group(version))
    now = datetime.now(UTC)
    response = ProfilingOverview(
        state="warming_up",
        refresh_interval_seconds=analytics.settings.profiling_interval_seconds,
        worker_heartbeat_at=worker.heartbeat_at if worker else None,
    )
    if worker:
        # Error codes are class names only; source payloads and database URLs are omitted.
        response.error_code = worker.error_code
    if not run:
        if response.error_code:
            response.state = "stale"
        return response
    response.run = run_info(run)
    response.clusters = [
        ClusterSummary.model_validate(c.payload)
        for c in session.exec(
            select(ProfilingCluster)
            .where(ProfilingCluster.run_id == run.id)
            .order_by(ProfilingCluster.cluster_id)
        ).all()
    ]
    members = session.exec(select(ProfilingMember).where(ProfilingMember.run_id == run.id)).all()
    response.unclustered_counts = dict(
        Counter(
            "no_valid_group"
            if m.payload["profile"]["eligibility"] == "eligible"
            else m.payload["profile"]["eligibility"]
            for m in members
            if m.cluster_id is None
        )
    )
    current = snapshot(analytics, now=now)
    response.input_changed = current.fingerprint != run.fingerprint
    context = analytics.context(ActivityFilters(start_date=run.start_date, end_date=run.end_date))
    response.state = "current" if run.state == "completed" else "insufficient_data"
    if response.input_changed or context.freshness.state == "catching_up":
        response.state = "catching_up"
    pending_since = None
    if response.input_changed:
        pending_since = session.exec(
            select(func.min(T.created_at)).where(T.version == version, T.created_at > run.cutoff_at)
        ).one()
    if (
        not worker
        or now - worker.heartbeat_at > timedelta(seconds=30)
        or response.error_code
        or (pending_since is not None and now - pending_since > timedelta(minutes=10))
    ):
        response.state = "stale"
    return response


def merchant_profile(analytics, merchant_id):
    data = snapshot(analytics, merchant_id)
    if not data.profiles:
        raise HTTPException(404, "No processed transactions for this merchant")
    profile = data.profiles[0]
    profile.context = analytics.context(
        ActivityFilters(start_date=data.start_date, end_date=data.end_date, merchant_id=merchant_id)
    )
    run = latest_run(analytics.session, analytics.version)
    member = analytics.session.get(ProfilingMember, (run.id, merchant_id)) if run else None
    if member:
        profile.membership = ProfileMembership(
            run_id=run.id,
            cluster_id=member.cluster_id,
            distance=member.payload.get("distance"),
            eligibility=member.payload["profile"]["eligibility"],
            cutoff_at=run.cutoff_at,
        )
    return profile


def cluster_detail(analytics, cluster_id, run_id, q, limit, offset):
    session = analytics.session
    run = latest_run(session, analytics.version, run_id)
    cluster = session.get(ProfilingCluster, (run_id, cluster_id)) if run else None
    if not cluster:
        raise HTTPException(404, "Profiling group or snapshot not found")
    conditions = [ProfilingMember.run_id == run_id, ProfilingMember.cluster_id == cluster_id]
    if q:
        conditions.append(search_condition(ProfilingMember.merchant_id, q))
    total = session.exec(select(func.count()).select_from(ProfilingMember).where(*conditions)).one()
    members = session.exec(
        select(ProfilingMember)
        .where(*conditions)
        .order_by(ProfilingMember.merchant_id)
        .limit(limit)
        .offset(offset)
    ).all()
    return ClusterDetail(
        run=run_info(run),
        cluster=ClusterSummary.model_validate(cluster.payload),
        total=total,
        limit=limit,
        offset=offset,
        items=[ClusterMember.model_validate(m.payload) for m in members],
    )
