"""Fail-closed PostgreSQL AST validation and bounded, snapshot-consistent tools."""

import asyncio
import json
import math
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlglot import exp, parse
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

from .assistant_db import ROLE_CHECK
from .assistant_policy import safe_output
from .assistant_schemas import Evidence

SCHEMA = {
    "activity": {
        "transaction_id": "BIGINT",
        "merchant_id": "TEXT",
        "timestamp": "TIMESTAMPTZ",
        "transaction_day": "DATE",
        "amount": "NUMERIC",
        "payment_channel": "TEXT",
        "transaction_status": "TEXT",
        "merchant_category": "TEXT",
        "source_split": "TEXT",
    },
    "anomalies": {
        "id": "TEXT",
        "merchant_id": "TEXT",
        "start_date": "DATE",
        "end_date": "DATE",
        "score": "DOUBLE",
        "anomaly_type": "TEXT",
        "criticality": "TEXT",
        "engine_signal": "TEXT",
        "days": "INT",
        "merchant_category": "TEXT",
        "source_split": "TEXT",
        "run_id": "TEXT",
        "affected_indicator": "TEXT",
        "observed_value": "NUMERIC",
        "reference_value": "NUMERIC",
        "explanation": "TEXT",
        "explanation_fr": "TEXT",
        "recommended_action": "TEXT",
        "estimated_impact_dzd": "NUMERIC",
        "explained_day": "DATE",
    },
    "data_status": {
        "version": "TEXT",
        "coverage_start": "DATE",
        "coverage_end": "DATE",
        "latest_transaction_at": "TIMESTAMPTZ",
        "last_published_at": "TIMESTAMPTZ",
        "pending_publications": "BIGINT",
        "last_processed_at": "TIMESTAMPTZ",
        "worker_heartbeat_at": "TIMESTAMPTZ",
        "worker_state": "TEXT",
        "detection_run_id": "TEXT",
        "detection_completed_through": "DATE",
        "detection_completed_at": "TIMESTAMPTZ",
    },
}
FUNCTIONS = {
    "COUNT",
    "SUM",
    "AVG",
    "MIN",
    "MAX",
    "ROUND",
    "ABS",
    "COALESCE",
    "NULLIF",
    "LOWER",
    "UPPER",
    "CAST",
    "EXTRACT",
    "DATE_TRUNC",
    "TIMESTAMP_TRUNC",
    "CURRENT_DATE",
    "CURRENT_TIMESTAMP",
    "ROW_NUMBER",
    "RANK",
    "DENSE_RANK",
    "LAG",
    "LEAD",
    "CASE",
    "IF",
    "GREATEST",
    "LEAST",
}
NODES = {
    "select",
    "from",
    "table",
    "tablealias",
    "identifier",
    "column",
    "star",
    "literal",
    "null",
    "boolean",
    "paren",
    "subquery",
    "cte",
    "with",
    "join",
    "where",
    "group",
    "having",
    "order",
    "ordered",
    "limit",
    "offset",
    "distinct",
    "filter",
    "window",
    "windowspec",
    "alias",
    "union",
    "intersect",
    "except",
    "and",
    "or",
    "not",
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "is",
    "in",
    "between",
    "like",
    "ilike",
    "exists",
    "add",
    "sub",
    "mul",
    "div",
    "mod",
    "neg",
    "interval",
    "var",
    "datatype",
    "datatypeparam",
    "tuple",
}
TYPES = {
    "TEXT",
    "VARCHAR",
    "CHAR",
    "DECIMAL",
    "INT",
    "BIGINT",
    "SMALLINT",
    "DOUBLE",
    "FLOAT",
    "DATE",
    "TIMESTAMP",
    "TIMESTAMPTZ",
    "BOOLEAN",
}


class UnsafeQuery(ValueError):
    """Only application-authored messages may reach the model."""


def validate_sql(query: str) -> tuple[str, set[str]]:
    try:
        if not query or len(query) > 8000 or not safe_output(query):
            raise ValueError
        statements = parse(query, read="postgres")
        if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.SetOperation)):
            raise ValueError
        tree = statements[0]
        if sum(1 for _ in tree.walk()) > 500:
            raise ValueError
        for node in tree.walk():
            if isinstance(node, exp.Func):
                if node.sql_name() not in FUNCTIONS:
                    raise ValueError
            elif node.key not in NODES:
                raise ValueError
            if isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
                raise ValueError
            if isinstance(node, exp.With) and node.args.get("recursive"):
                raise ValueError
            if isinstance(node, exp.DataType) and node.this.value not in TYPES:
                raise ValueError
            if isinstance(node, exp.DataTypeParam):
                if not node.this.is_int or not 0 <= int(node.this.this) <= 1000:
                    raise ValueError
            if isinstance(node, exp.Literal) and len(node.this) > 500:
                raise ValueError
            if isinstance(node, exp.Var) and node.this.upper() not in {
                "YEAR",
                "MONTH",
                "DAY",
                "WEEK",
                "HOUR",
                "MINUTE",
                "SECOND",
                "DOW",
                "EPOCH",
            }:
                raise ValueError
            # Comments never become part of the SQL sent to PostgreSQL or shown as evidence.
            node.comments = None
        tables = set()
        for scope in traverse_scope(tree):
            for source in scope.sources.values():
                if isinstance(source, Scope):
                    continue
                if not isinstance(source, exp.Table) or not isinstance(source.this, exp.Identifier):
                    raise ValueError
                if (
                    source.catalog
                    or source.db not in ("", "assistant")
                    or source.name not in SCHEMA
                ):
                    raise ValueError
                tables.add(source.name)
                source.set("db", exp.to_identifier("assistant"))
        if not tables or len(tree.selects) > 20:
            raise ValueError
        tree = qualify(tree, dialect="postgres", schema={"assistant": SCHEMA}, db="assistant")
        if len(tree.named_selects) != len(set(tree.named_selects)):
            raise ValueError
        # Cap output, never aggregate inputs. One extra row lets the tool report truncation.
        limit = tree.args.get("limit")
        if limit is not None:
            value = limit.expression
            if not isinstance(value, exp.Literal) or not value.is_int or int(value.this) < 1:
                raise ValueError
            tree = tree.limit(min(int(value.this), 101))
        else:
            tree = tree.limit(101)
        offset = tree.args.get("offset")
        if offset and (not offset.expression.is_int or int(offset.expression.this) > 10000):
            raise ValueError
        return tree.sql(dialect="postgres"), tables
    except Exception:
        raise UnsafeQuery(
            "Query rejected. Use a single SELECT over the documented assistant views, "
            "explicit allowed columns and supported SQL functions."
        ) from None


def json_value(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise UnsafeQuery("Non-finite result cannot support a verified answer")
    if isinstance(value, (Decimal, date, datetime)):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise UnsafeQuery("Unsupported result type")


class AssistantDatabase:
    def __init__(self, dsn):
        self.pool = AsyncConnectionPool(
            dsn,
            min_size=0,
            max_size=2,
            timeout=3,
            open=False,
            kwargs={"autocommit": True, "row_factory": dict_row, "connect_timeout": 3},
        )

    async def open(self):
        await self.pool.open()

    async def close(self):
        await self.pool.close()

    @asynccontextmanager
    async def turn(self, settings):
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            await conn.execute("SET LOCAL statement_timeout='5s'")
            await conn.execute("SET LOCAL lock_timeout='1s'")
            await conn.execute("SET LOCAL idle_in_transaction_session_timeout='65s'")
            await conn.execute("SET LOCAL search_path=pg_catalog,assistant")
            await conn.execute("SET LOCAL timezone='Africa/Algiers'")
            cursor = await conn.execute(ROLE_CHECK)
            role = await cursor.fetchone()
            if not role or not role["safe"]:
                raise UnsafeQuery("Assistant reader permissions are unsafe")
            for key, value in (
                ("technocraft.assistant_version", settings.version),
                ("technocraft.assistant_detection_mode", settings.detection_results_source),
                ("technocraft.assistant_consumer_group", settings.consumer_group),
            ):
                await conn.execute("select set_config(%s,%s,true)", (key, value))
            cursor = await conn.execute("SELECT * FROM assistant.data_status")
            metadata = {k: json_value(v) for k, v in (await cursor.fetchone()).items()}
            yield QuerySession(conn, metadata)


class QuerySession:
    def __init__(self, conn, metadata):
        self.conn = conn
        self.metadata = metadata
        self.evidence: list[Evidence] = []
        self.checked: set[str] = set()
        self.attempts = 0
        self.bytes = 0
        self.lock = asyncio.Lock()

    async def execute(self, query):
        async with self.lock:
            try:
                sql, tables = validate_sql(query)
            except UnsafeQuery as exc:
                return {"error": str(exc)}
            if sql not in self.checked:
                return {"error": "Call sql_db_query_checker on this exact query before execution."}
            if "anomalies" in tables and not self.metadata.get("detection_run_id"):
                return {
                    "error": "Detection unavailable: no completed run. Never report zero anomalies."
                }
            if self.attempts >= 3:
                return {"error": "SQL execution budget exhausted. Ask a narrower question."}
            self.attempts += 1
            try:
                async with self.conn.transaction():  # Savepoint permits a bounded correction.
                    cursor = await self.conn.execute(sql)
                    columns = [c.name for c in cursor.description]
                    records = await cursor.fetchmany(101)
            except psycopg.errors.QueryCanceled:
                return {
                    "error": "Query timed out. Ask for a shorter period or a specific merchant."
                }
            except psycopg.Error:
                return {"error": "Query failed. Check the documented columns and PostgreSQL types."}
            rows = []
            truncated = len(records) > 100
            for record in records[:100]:
                row = [json_value(record[column]) for column in columns]
                size = len(json.dumps(row, ensure_ascii=False).encode())
                if self.bytes + size > 60000:
                    truncated = True
                    break
                rows.append(row)
                self.bytes += size
            evidence = Evidence(
                id=f"query_{len(self.evidence) + 1}",
                sql=sql,
                columns=columns,
                rows=rows,
                truncated=truncated,
            )
            if not safe_output(evidence.model_dump_json()):
                return {"error": "Result withheld by the privacy or operational wording policy."}
            # Include SQL, column names and JSON overhead in the total evidence budget.
            if (
                len(json.dumps([e.model_dump() for e in [*self.evidence, evidence]]).encode())
                > 65536
            ):
                return {"error": "Evidence budget exhausted. Ask a narrower question."}
            self.evidence.append(evidence)
            return evidence.model_dump()
