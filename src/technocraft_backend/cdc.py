"""Debezium envelope decoding with safe errors and a stable source identity."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from .preprocessing import InvalidRecord


@dataclass(frozen=True)
class Event:
    topic: str
    partition: int
    offset: int
    table: str
    operation: str
    row: dict
    source_time: datetime | None

    @property
    def snapshot(self) -> bool:
        return self.operation == "r"


def decode(value: bytes | None, topic: str, partition: int, offset: int) -> Event | None:
    if value is None:
        return None  # Kafka tombstone, not a transaction record.
    try:
        payload = json.loads(value)
        if "payload" in payload:  # Also accept schema-enabled JSON fixtures/older connectors.
            payload = payload["payload"]
        if not isinstance(payload, dict):
            raise ValueError
        source = payload["source"]
        if source.get("schema") != "public" or source.get("table") not in (
            "training_transactions",
            "training_labels",
        ):
            raise InvalidRecord("unexpected_source_table")
        op = payload["op"]
        row = payload.get("after") or payload.get("before") or {}
        if not isinstance(row, dict):
            raise ValueError
        ts_ms = source.get("ts_ms")
        source_time = datetime.fromtimestamp(ts_ms / 1000, UTC) if ts_ms else None
        return Event(topic, partition, offset, source["table"], op, row, source_time)
    except InvalidRecord:
        raise
    except (ValueError, KeyError, TypeError, OverflowError, OSError) as exc:
        raise InvalidRecord("invalid_cdc_envelope") from exc
