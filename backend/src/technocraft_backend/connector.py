"""Configuration and registration of the allowlisted Debezium connector."""

import httpx
from confluent_kafka.admin import AdminClient, NewTopic
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from .config import Settings, UserError


def configuration(settings: Settings) -> dict:
    connection = conninfo_to_dict(settings.cdc_database_url or settings.database_url)
    host = connection.get("host", "localhost")
    if "pooler" in host:
        raise UserError("Debezium requires the direct PostgreSQL endpoint, not a pooler")
    return {
        "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
        "tasks.max": "1",
        "database.hostname": host,
        "database.port": str(connection.get("port", 5432)),
        "database.user": connection.get("user", "postgres"),
        "database.password": connection.get("password", ""),
        "database.dbname": connection.get("dbname", "postgres"),
        "database.sslmode": connection.get("sslmode", "require"),
        "plugin.name": "pgoutput",
        "slot.name": settings.slot_name,
        "slot.drop.on.stop": "false",
        "publication.name": settings.publication_name,
        "publication.autocreate.mode": "disabled",
        "topic.prefix": settings.topic_prefix,
        "table.include.list": "public.training_transactions,public.training_labels,"
        "pipeline.cdc_heartbeat,pipeline.debezium_signal",
        # pgoutput omits generated columns. Explicit projection also keeps incremental
        # snapshots from selecting columns absent from Debezium's internal schema.
        "column.exclude.list": r"public\.training_transactions\.transaction_day",
        "snapshot.include.collection.list": "public.training_transactions,public.training_labels",
        "snapshot.mode": "initial",
        "decimal.handling.mode": "string",
        "time.precision.mode": "adaptive_time_microseconds",
        "key.converter": "org.apache.kafka.connect.json.JsonConverter",
        "value.converter": "org.apache.kafka.connect.json.JsonConverter",
        "key.converter.schemas.enable": "false",
        "value.converter.schemas.enable": "false",
        "heartbeat.interval.ms": "10000",
        "heartbeat.action.query": "insert into pipeline.cdc_heartbeat(id,updated_at) values "
        "(1,now()) on conflict(id) do update set updated_at=excluded.updated_at",
        "signal.data.collection": "pipeline.debezium_signal",
        "include.schema.changes": "false",
        "topic.creation.default.partitions": "1",
        "topic.creation.default.replication.factor": "1",
        "topic.creation.default.retention.ms": "604800000",
    }


def publication(conn, settings: Settings):
    name = settings.publication_name
    exists = conn.execute("select 1 from pg_publication where pubname=%s", (name,)).fetchone()
    statement = "alter publication {} set table " if exists else "create publication {} for table "
    conn.execute(
        sql.SQL(
            statement + "public.training_transactions,public.training_labels,"
            "pipeline.cdc_heartbeat,pipeline.debezium_signal"
        ).format(sql.Identifier(name))
    )


def register(settings: Settings):
    config = configuration(settings)
    # Explicit source-topic retention. Control topics are also created by Connect as needed.
    admin = AdminClient({"bootstrap.servers": settings.kafka_servers})
    topics = [
        *settings.topics,
        f"{settings.topic_prefix}.pipeline.cdc_heartbeat",
        f"{settings.topic_prefix}.pipeline.debezium_signal",
    ]
    futures = admin.create_topics(
        [
            NewTopic(
                topic,
                num_partitions=1,
                replication_factor=1,
                config={"retention.ms": "604800000", "cleanup.policy": "delete"},
            )
            for topic in topics
        ]
    )
    for future in futures.values():
        try:
            future.result(timeout=20)
        except Exception as exc:
            from confluent_kafka import KafkaError, KafkaException

            if (
                not isinstance(exc, KafkaException)
                or exc.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS
            ):
                raise
    with httpx.Client(timeout=30) as client:
        response = client.put(
            f"{settings.connect_url}/connectors/{settings.connector_name}/config", json=config
        )
        if response.status_code >= 400:
            # Connect errors may echo its full config, so never print response.text.
            raise RuntimeError(f"Connector registration failed with HTTP {response.status_code}")
