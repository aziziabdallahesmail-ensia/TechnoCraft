"""Read-only Kafka lag and PostgreSQL replication-slot monitoring."""

from functools import lru_cache

from confluent_kafka import ConsumerGroupTopicPartitions, TopicPartition
from confluent_kafka.admin import AdminClient, OffsetSpec


@lru_cache(maxsize=4)
def _admin(servers):
    return AdminClient({"bootstrap.servers": servers, "socket.timeout.ms": 3000})


def kafka_lag(settings):
    try:
        admin = _admin(settings.kafka_servers)
        group = admin.list_consumer_group_offsets(
            [ConsumerGroupTopicPartitions(settings.consumer_group)], request_timeout=2
        )[settings.consumer_group].result(timeout=3)
        committed = {(p.topic, p.partition): p.offset for p in group.topic_partitions}
        metadata = admin.list_topics(timeout=2)
        partitions = [
            TopicPartition(topic, partition)
            for topic in settings.topics
            for partition in metadata.topics.get(topic).partitions
            if metadata.topics.get(topic).error is None
        ]
        latest = admin.list_offsets({p: OffsetSpec.latest() for p in partitions}, request_timeout=2)
        earliest = admin.list_offsets(
            {p: OffsetSpec.earliest() for p in partitions}, request_timeout=2
        )
        values = []
        for p in partitions:
            low = earliest[p].result(timeout=3).offset
            high = latest[p].result(timeout=3).offset
            position = committed.get((p.topic, p.partition), -1)
            values.append(
                {
                    "topic": p.topic,
                    "partition": p.partition,
                    "committed_offset": position,
                    "earliest_offset": low,
                    "latest_offset": high,
                    "lag": high - max(low, position),
                    "retention_gap": 0 <= position < low,
                }
            )
        return {"state": "available", "total": sum(p["lag"] for p in values), "partitions": values}
    except Exception:
        return {"state": "unavailable"}


def replication_slot(store, slot_name):
    try:
        with store.connection() as conn:
            row = conn.execute(
                "select active,wal_status,"
                "pg_wal_lsn_diff(pg_current_wal_lsn(),restart_lsn)::bigint "
                "as retained_wal_bytes from pg_replication_slots where slot_name=%s",
                (slot_name,),
            ).fetchone()
            return row or {"state": "not_created"}
    except Exception:
        return {"state": "unavailable"}
