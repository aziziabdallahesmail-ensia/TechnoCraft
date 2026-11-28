"""Read-only live detection repository; never trains a model or falls back to CSV."""

import json
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import text

from .detection_inputs import completed_day
from .ml import config as ml_config
from .schemas import filter_values


def first(session, query, **params):
    return session.execute(text(query), params).mappings().first()


def latest(session, version):
    return first(
        session,
        "select * from pipeline.detection_runs where version=:version "
        "and state='completed' order by completed_at desc,id desc limit 1",
        version=version,
    )


def target_day(session, settings):
    if settings.simulation_id:
        row = first(
            session,
            "select target_cutoff from simulation.run where id=:id",
            id=settings.simulation_id,
        )
        return row["target_cutoff"] if row else None
    return completed_day(grace_seconds=settings.detection_grace_seconds)


def status(session, settings):
    run = latest(session, settings.version)
    revision = first(
        session,
        "select * from pipeline.detection_revisions where version=:version",
        version=settings.version,
    )
    worker = first(
        session,
        "select * from pipeline.worker_state where consumer_group=:group",
        group=f"detection-{settings.version}",
    )
    reference = first(
        session,
        "select cutoff,checksum from pipeline.detection_references where version=:version",
        version=settings.version,
    )
    target = target_day(session, settings)
    pending = (
        revision is None
        or run is None
        or revision["revision"] > run["revision"]
        or (target is not None and run["cutoff"] < target)
    )
    alive = (
        worker is not None
        and worker["state"] != "stopped"
        and (datetime.now(UTC) - worker["heartbeat_at"]).total_seconds()
        <= max(90, settings.detection_interval_seconds * 2)
    )
    reference_updates = first(
        session,
        "select count(*) as n from public.training_transactions t join "
        "pipeline.detection_references r "
        "on r.version=:version where t.source_split<>'test' and t.id not in "
        "(select unnest(source_ids) from pipeline.detection_references where version=:version) "
        "and (t.source_split='train' or t.transaction_date::date<=r.cutoff)",
        version=settings.version,
    )["n"]
    return {
        "mode": settings.detection_results_source,
        "state": (
            "retrying" if worker and worker["error_code"] else "pending" if pending else "current"
        )
        if alive
        else "unavailable",
        "worker_state": worker["state"] if worker else None,
        "heartbeat_at": worker["heartbeat_at"] if worker else None,
        "error_code": worker["error_code"] if worker else None,
        "pending": pending,
        "target_cutoff": target,
        "completed_through": run["cutoff"] if run else None,
        "run_id": str(run["id"]) if run else None,
        "completed_at": run["completed_at"] if run else None,
        "training_cutoff": reference["cutoff"] if reference else None,
        "reference_checksum": reference["checksum"] if reference else None,
        "reference_update_required": int(reference_updates),
        "unit": "merchant_day",
        "timezone": "Africa/Algiers",
    }


def transaction(session, settings, source_id):
    source = first(
        session,
        "select id,merchant_id,transaction_date::date as day,source_split "
        "from public.training_transactions where id=:id",
        id=source_id,
    )
    if not source:
        raise HTTPException(404, "Transaction not found")
    reference = first(
        session,
        "select cutoff,:id=any(source_ids) as included "
        "from pipeline.detection_references where version=:version",
        version=settings.version,
        id=source_id,
    )
    run = latest(session, settings.version)
    state = "pending"
    target = target_day(session, settings)
    if source["source_split"] == "test":
        state = "evaluation_only"
    elif (
        reference
        and not reference["included"]
        and (
            source["source_split"] == "train"
            or (source["day"] and source["day"] <= reference["cutoff"])
        )
    ):
        state = "reference_update_required"
    elif source["day"] and (target is None or source["day"] > target):
        state = "awaiting_day_close"
    elif run:
        coverage = first(
            session,
            "select state from pipeline.detection_coverage where run_id=:run and source_id=:id",
            run=run["id"],
            id=source_id,
        )
        revision = first(
            session,
            "select revision from pipeline.detection_revisions where version=:version",
            version=settings.version,
        )
        if coverage and (
            settings.simulation_id or not revision or revision["revision"] <= run["revision"]
        ):
            state = coverage["state"]
    day = None
    if state == "evaluated" and run:
        row = first(
            session,
            "select payload from pipeline.detection_days where run_id=:run "
            "and merchant_id=:merchant and day=:day",
            run=run["id"],
            merchant=source["merchant_id"],
            day=source["day"],
        )
        if row:
            p = row["payload"]
            day = {
                "score": round(p["anomaly_score"] / 100, 4),
                "is_anomaly": bool(p["is_anomaly"]),
                "episode_id": p.get("episode_id"),
                "signal": p.get("signal"),
            }
    return {
        "transaction_id": source_id,
        "state": state,
        "unit": "merchant_day",
        "merchant_id": source["merchant_id"],
        "day": source["day"],
        "run_id": str(run["id"]) if run else None,
        "result": day,
    }


def list_anomalies(session, version, filters, anomaly_type=None, level=None, limit=50, offset=0):
    run = latest(session, version)
    if run is None:
        return None
    conditions = ["run_id=:run"]
    params = {"run": run["id"], "limit": limit, "offset": offset}
    for key, value in (
        ("merchant_id", filters.merchant_id),
        ("merchant_category", filters.merchant_category),
        ("source_split", filters.source_split),
        ("anomaly_type", anomaly_type),
        ("criticality", level),
    ):
        if values := filter_values(value):
            conditions.append(f"payload->>'{key}'=any(:{key})")
            params[key] = values
    if filters.start_date:
        conditions.append("end_date>=:start")
        params["start"] = filters.start_date
    if filters.end_date:
        conditions.append("start_date<=:end")
        params["end"] = filters.end_date
    where = " and ".join(conditions)
    total = first(
        session, f"select count(*) as n from pipeline.detection_episodes where {where}", **params
    )["n"]
    rows = session.execute(
        text(
            f"select payload from pipeline.detection_episodes where {where} "
            "order by score desc,start_date,id limit :limit offset :offset"
        ),
        params,
    ).mappings()
    return int(total), [r["payload"] for r in rows]


def get_anomaly(session, version, anomaly_id, *, explanation=False):
    column = "e.explanation" if explanation else "e.payload"
    row = first(
        session,
        f"select {column} as payload from pipeline.detection_episodes e "
        "join pipeline.detection_runs r on r.id=e.run_id "
        "where r.version=:version and r.state='completed' and e.id=:id",
        version=version,
        id=anomaly_id,
    )
    if row is None and latest(session, version) is None:
        raise HTTPException(
            503, {"code": "detection_unavailable", "message": "Detection unavailable"}
        )
    return row["payload"] if row else None


def model_card(session, version):
    run = latest(session, version)
    if run is None:
        raise HTTPException(503, "Detection unavailable")
    selection = (
        json.loads(ml_config.MODEL_SELECTION.read_text())
        if ml_config.MODEL_SELECTION.is_file()
        else {}
    )
    anomaly = selection.get("anomaly", {})
    counts = first(
        session,
        "select count(*) as days,count(*) filter (where "
        "(payload->>'is_anomaly')::int=1) as flagged "
        "from pipeline.detection_days where run_id=:run",
        run=run["id"],
    )
    episodes = first(
        session,
        "select count(*) as n from pipeline.detection_episodes where run_id=:run",
        run=run["id"],
    )
    return {
        "selected_model": anomaly.get("selected", "statistical_engine"),
        "selected_by": anomaly.get("selected_by"),
        "consensus_members": anomaly.get("consensus_members", []),
        "held_out_test_metrics": anomaly.get("official_test_oof", {}),
        "forecast_members": [],
        "flagged_days": counts["flagged"],
        "episodes": episodes["n"],
        "submission": None,
    }
