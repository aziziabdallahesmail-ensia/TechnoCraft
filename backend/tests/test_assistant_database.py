"""Real PostgreSQL boundaries, using only the guarded disposable test database."""

import asyncio
import secrets
import uuid
from dataclasses import replace
from decimal import Decimal

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb
from test_monitoring import monitoring as monitoring

from technocraft_backend.assistant_db import ROLE_CHECK, provision_reader
from technocraft_backend.assistant_sql import AssistantDatabase, UnsafeQuery, validate_sql

pytestmark = pytest.mark.integration


@pytest.fixture
def reader(monitoring, store):
    _, _, _, _, settings = monitoring
    name = "tc_assistant_test_" + secrets.token_hex(4)
    params = conninfo_to_dict(store.pool.conninfo)
    params.update(user=name, password=secrets.token_urlsafe(24))
    settings = replace(
        settings,
        setup_database_url=store.pool.conninfo,
        assistant_database_url=make_conninfo(**params),
        detection_results_source="database",
    )
    provision_reader(store, settings)
    yield settings
    with store.connection() as conn:
        conn.execute(sql.SQL("drop owned by {}").format(sql.Identifier(name)))
        conn.execute(sql.SQL("drop role {}").format(sql.Identifier(name)))


async def checked(session, query):
    normalized, _ = validate_sql(query)
    session.checked.add(normalized)
    return await session.execute(normalized)


def test_reader_has_no_base_access_and_bootstrap_is_idempotent(reader, store):
    store.bootstrap()
    provision_reader(store, reader)
    with psycopg.connect(reader.assistant_database_url, autocommit=True) as conn:
        assert conn.execute(ROLE_CHECK).fetchone()[0]
        assert conn.execute("show default_transaction_read_only").fetchone()[0] == "on"
        assert conn.execute("select count(*) from assistant.activity").fetchone()[0] == 0
        for query in [
            "select amount from pipeline.cleaned_transactions",
            "select masked_pan from public.training_transactions",
            "select * from public.training_labels",
            "update assistant.activity set amount=0",
            "create table assistant.evil(id integer)",
        ]:
            with pytest.raises(psycopg.Error):
                conn.execute(query)


def test_all_history_canonical_metrics_version_isolation_and_metadata(reader, monitoring):
    expected = (
        monitoring[0]
        .get(
            "/dashboard/summary",
            params={
                "start_date": "2026-08-31",
                "end_date": "2026-09-03",
            },
        )
        .json()["current"]
    )

    async def scenario():
        db = AssistantDatabase(reader.assistant_database_url)
        await db.open()
        try:
            async with db.turn(reader) as session:
                result = await checked(
                    session,
                    "SELECT count(*) AS n,sum(amount) AS amount,"
                    "count(*) FILTER(WHERE lower(transaction_status)='declined') "
                    "AS declined FROM assistant.activity",
                )
                # One duplicate and invalid-date quarantine are excluded; v2 is isolated.
                assert result["rows"][0][0] == 4
                assert result["rows"][0][2] == 1
                assert Decimal(result["rows"][0][1]) == Decimal(expected["total_amount"])
                rate = await checked(
                    session,
                    "SELECT count(*) FILTER(WHERE "
                    "lower(transaction_status)='declined')::numeric / "
                    "NULLIF(count(*),0) AS rate FROM activity",
                )
                assert rate["rows"] == [["0.25000000000000000000"]]
                assert session.metadata["coverage_start"] == "2026-08-31"
                assert session.metadata["coverage_end"] == "2026-09-03"
                assert session.metadata["detection_run_id"] is None
            async with db.turn(replace(reader, version="v2")) as session:
                assert (await checked(session, "SELECT count(*) AS n FROM activity"))["rows"] == [
                    [1]
                ]
        finally:
            await db.close()

    asyncio.run(scenario())


def test_unchecked_query_is_not_executed_and_missing_detection_is_not_zero(reader):
    async def scenario():
        db = AssistantDatabase(reader.assistant_database_url)
        await db.open()
        try:
            async with db.turn(reader) as session:
                assert "error" in await session.execute("SELECT count(*) FROM activity")
                assert session.attempts == 0
                result = await checked(session, "SELECT count(*) FROM anomalies")
                assert "Detection unavailable" in result["error"]
                assert not session.evidence
        finally:
            await db.close()

    asyncio.run(scenario())


def test_database_error_rolls_back_savepoint_and_execution_budget_is_bounded(reader):
    async def scenario():
        db = AssistantDatabase(reader.assistant_database_url)
        await db.open()
        try:
            async with db.turn(reader) as session:
                failed = await checked(session, "SELECT amount/0 FROM activity")
                assert "error" in failed
                assert (await checked(session, "SELECT count(*) AS n FROM activity"))["rows"] == [
                    [4]
                ]
                assert "error" not in await checked(session, "SELECT sum(amount) FROM activity")
                assert (
                    "budget" in (await checked(session, "SELECT count(*) FROM activity"))["error"]
                )
                assert session.attempts == 3
        finally:
            await db.close()

    asyncio.run(scenario())


def test_privileged_connection_is_rejected_before_generated_sql(reader, store):
    async def scenario():
        db = AssistantDatabase(store.pool.conninfo)
        await db.open()
        try:
            with pytest.raises(UnsafeQuery):
                async with db.turn(reader):
                    pytest.fail("Owner connection must not enter a query session")
        finally:
            await db.close()

    asyncio.run(scenario())


def test_output_row_limit_does_not_change_aggregate_inputs(reader, store):
    with store.connection() as conn:
        conn.execute(
            "insert into pipeline.cleaned_transactions "
            "(version,transaction_id,fingerprint,merchant_id,event_timestamp,"
            "transaction_day,amount,categories,quality_flags,source_split) "
            "select 'v1',1000+i,'test-extra-'||i,'TEST-'||i,now(),current_date,1,"
            "'{\"transaction_status\":\"Accepted\"}'::jsonb,'[]'::jsonb,'live' "
            "from generate_series(1,105) i"
        )

    async def scenario():
        db = AssistantDatabase(reader.assistant_database_url)
        await db.open()
        try:
            async with db.turn(reader) as session:
                result = await checked(
                    session, "SELECT transaction_id FROM activity ORDER BY transaction_id"
                )
                assert len(result["rows"]) == 100 and result["truncated"]
                total = await checked(session, "SELECT count(*) AS n FROM activity")
                assert total["rows"] == [[109]]
        finally:
            await db.close()

    asyncio.run(scenario())


def test_latest_completed_run_is_pinned_and_artifact_mode_is_unavailable(reader, store):
    def complete():
        run_id = uuid.uuid4()
        with store.connection() as conn:
            conn.execute(
                "insert into pipeline.detection_runs "
                "(id,version,revision,cutoff,fingerprint,state,lineage,completed_at) "
                "values (%s,'v1',1,'2026-09-03',%s,'completed','{}',clock_timestamp())",
                (run_id, str(run_id)),
            )
            conn.execute(
                "insert into pipeline.detection_episodes "
                "(id,run_id,merchant_id,start_date,end_date,score,payload,explanation,facts) "
                "values (%s,%s,'MER-1000','2026-09-01','2026-09-02',0.9,%s,%s,'{}')",
                (
                    f"{run_id}:EP-0001",
                    run_id,
                    Jsonb(
                        {
                            "anomaly_type": "INTERRUPTION",
                            "criticality": "critical",
                            "days": 2,
                        }
                    ),
                    Jsonb(
                        {
                            "affected_indicator": "Transactions",
                            "observed_value": "0",
                            "reference_value": "10",
                            "explained_day": "2026-09-02",
                            "explanation": "No activity during the completed day.",
                        }
                    ),
                ),
            )
        return str(run_id)

    first = complete()

    async def scenario():
        db = AssistantDatabase(reader.assistant_database_url)
        await db.open()
        try:
            async with db.turn(reader) as session:
                assert session.metadata["detection_run_id"] == first
                second = complete()
                result = await checked(session, "SELECT run_id,observed_value FROM anomalies")
                assert result["rows"] == [[first, "0"]]
            async with db.turn(reader) as session:
                assert session.metadata["detection_run_id"] == second
                assert (await checked(session, "SELECT count(*) FROM anomalies"))["rows"] == [[1]]
            async with db.turn(replace(reader, detection_results_source="artifacts")) as session:
                result = await checked(session, "SELECT count(*) FROM anomalies")
                assert "unavailable" in result["error"]
        finally:
            await db.close()

    asyncio.run(scenario())


def test_timeout_recovers_and_stored_private_text_never_becomes_evidence(reader, store):
    async def scenario():
        db = AssistantDatabase(reader.assistant_database_url)
        await db.open()
        try:
            async with db.turn(reader) as session:
                await session.conn.execute("SET LOCAL statement_timeout='1ms'")
                query = "SELECT count(*) FROM activity a " + " ".join(
                    f"CROSS JOIN activity a{i}" for i in range(12)
                )
                result = await checked(session, query)
                assert "timed out" in result["error"]
                await session.conn.execute("SET LOCAL statement_timeout='5s'")
                assert (await checked(session, "SELECT count(*) FROM activity"))["rows"] == [[4]]
            with store.connection() as conn:
                conn.execute(
                    "update pipeline.cleaned_transactions set categories="
                    "jsonb_set(categories,'{merchant_category}','\"4111 1111 1111 1111\"') "
                    "where version='v1'"
                )
            async with db.turn(reader) as session:
                result = await checked(session, "SELECT merchant_category FROM activity")
                assert "withheld" in result["error"] and not session.evidence
        finally:
            await db.close()

    asyncio.run(scenario())


def test_full_http_agent_uses_real_reader_and_returns_current_results(reader, store):
    from fastapi.testclient import TestClient
    from langchain_core.messages import AIMessage
    from test_assistant import ScriptedModel, call

    from technocraft_backend.api import create_app
    from technocraft_backend.assistant import AssistantService

    query = "SELECT count(*) AS total FROM activity"
    sql_query, _ = validate_sql(query)
    model = ScriptedModel(
        script=[
            call("sql_db_query", {"query": query}, "execute"),
            AIMessage(content=sql_query),
            call(
                "AgentAnswer",
                {
                    "status": "answered",
                    "answer": "4 transactions.",
                    "scope": "All available history",
                    "evidence_ids": ["query_1"],
                },
                "answer",
            ),
        ]
    )
    config = replace(reader, assistant_enabled=True)
    service = AssistantService(config, model=model)
    with TestClient(create_app(config, store=store, assistant_service=service)) as client:
        assert client.post("/assistant/ask", json={"question": "How many?"}).status_code == 401
        assert model.script
        client.headers["Authorization"] = f"Bearer {config.api_token}"
        assert client.get("/assistant/status").json()["available"]
        response = client.post("/assistant/ask", json={"question": "How many transactions?"})
        assert response.status_code == 200
        assert response.json()["evidence"][0]["rows"] == [[4]]
        assert response.json()["freshness"]["coverage_start"] == "2026-08-31"
        assert response.headers["cache-control"] == "no-store"
