"""Restart-safe profiling service, isolated from Kafka polling and API requests."""

import logging
import signal
import threading
import time
from contextlib import nullcontext

import psycopg
from psycopg.types.json import Jsonb

from .analytics import Analytics, AnalyticsDatabase
from .db import Store
from .profiling import CONFIG, latest_run, snapshot, worker_group
from .profiling_fit import fit
from .schemas import ActivityFilters

logger = logging.getLogger(__name__)


def save_result(store, data, result, duration_ms, *, lease=None):
    """A run becomes visible only after every cluster and membership commits."""
    with store.connection() if lease is None else nullcontext(lease) as conn, conn.transaction():
        run_id = conn.execute(
            "insert into pipeline.profiling_runs(version,fingerprint,state,start_date,end_date,"
            "cutoff_at,config,quality,cluster_count,merchant_count,duration_ms) "
            "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
            (
                data.version,
                data.fingerprint,
                "completed" if result.clusters else "insufficient_data",
                data.start_date,
                data.end_date,
                data.cutoff_at,
                Jsonb(CONFIG),
                Jsonb(result.quality),
                len(result.clusters),
                len(data.profiles),
                duration_ms,
            ),
        ).fetchone()
        run_id = run_id["id"] if isinstance(run_id, dict) else run_id[0]
        for cluster in result.clusters:
            conn.execute(
                "insert into pipeline.profiling_clusters(run_id,cluster_id,payload) "
                "values (%s,%s,%s)",
                (run_id, cluster.cluster_id, Jsonb(cluster.model_dump(mode="json"))),
            )
        for member in result.members:
            conn.execute(
                "insert into pipeline.profiling_memberships(run_id,merchant_id,cluster_id,payload) "
                "values (%s,%s,%s,%s)",
                (run_id, member["profile"]["merchant_id"], member["cluster_id"], Jsonb(member)),
            )
    return run_id


def cycle(settings, store, database, *, lease=None):
    started = time.monotonic()
    with database.session() as session:
        analytics = Analytics(session, settings)
        data = snapshot(analytics)
        context = analytics.context(
            ActivityFilters(start_date=data.start_date, end_date=data.end_date)
        )
        if context.freshness.state == "catching_up":
            return {"state": "catching_up"}
        previous = latest_run(session, settings.version)
        if previous and previous.fingerprint == data.fingerprint:
            return {"state": "unchanged", "run_id": previous.id}
    result = fit(data)
    run_id = save_result(store, data, result, int((time.monotonic() - started) * 1000), lease=lease)
    return {"state": "completed" if result.clusters else "insufficient_data", "run_id": run_id}


def run(settings, *, once=False):
    stop = threading.Event()
    if not once:
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stop.set())
    store = Store(settings.database_url).open()
    database = AnalyticsDatabase(settings.database_url)
    group = worker_group(settings.version)
    state = {"value": "running", "error": None, "retries": 0}

    def heartbeat():
        while not stop.wait(10):
            try:
                store.heartbeat(
                    group, settings.version, state["value"], state["retries"], state["error"]
                )
            except Exception:
                logger.warning("Profiling heartbeat unavailable; payload omitted")

    thread = None
    try:
        with psycopg.connect(settings.database_url, autocommit=True) as lease:
            locked = lease.execute(
                "select pg_try_advisory_lock(hashtextextended(%s,0))", (group,)
            ).fetchone()[0]
            if not locked:
                return {"state": "already_running"}
            store.heartbeat(group, settings.version, "running")
            thread = threading.Thread(target=heartbeat, daemon=True)
            thread.start()
            while not stop.is_set():
                lease.execute("select 1")
                try:
                    result = cycle(settings, store, database, lease=lease)
                    # Detect a lost lease before advertising a healthy completed cycle.
                    lease.execute("select 1")
                    state.update(value=result["state"], error=None, retries=0)
                    logger.info("Profiling cycle %s", result["state"])
                except Exception as exc:
                    state.update(
                        value="retrying", error=type(exc).__name__, retries=state["retries"] + 1
                    )
                    store.heartbeat(
                        group, settings.version, "retrying", state["retries"], state["error"]
                    )
                    if once:
                        raise
                    logger.warning(
                        "Profiling cycle failed (%s); payload omitted", type(exc).__name__
                    )
                store.heartbeat(
                    group, settings.version, state["value"], state["retries"], state["error"]
                )
                if once:
                    return result
                delay = (
                    min(60, 2 ** min(state["retries"], 6))
                    if state["error"]
                    else settings.profiling_interval_seconds
                )
                stop.wait(delay)
    finally:
        stop.set()
        if thread:
            thread.join(timeout=12)
        database.close()
        store.close()
