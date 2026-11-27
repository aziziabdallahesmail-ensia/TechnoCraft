"""Atomic historical writes followed by resumable, idempotent Feast publication."""

from datetime import UTC, datetime

from psycopg import sql
from psycopg.types.json import Jsonb

from .cdc import Event, decode
from .db import Store
from .preprocessing import Artifact, InvalidRecord, label_date, text, transform


class Pipeline:
    def __init__(self, store: Store, artifact: Artifact, features):
        self.store, self.artifact, self.features = store, artifact, features

    def _transaction(self, conn, event: Event) -> int | None:
        row = event.row
        source_id = row.get("id")
        if not isinstance(source_id, int) or isinstance(source_id, bool) or source_id < 1:
            raise InvalidRecord("invalid_transaction_id")
        version = self.artifact.version
        existing = conn.execute(
            "select canonical_id,state,reason from pipeline.transaction_results "
            "where version=%s and source_id=%s",
            (version, source_id),
        ).fetchone()
        if existing:
            if existing["state"] == "quarantined":
                raise InvalidRecord(existing["reason"])
            return existing["canonical_id"]
        try:
            cleaned = transform(row, self.artifact, cdc=True)
        except InvalidRecord as exc:
            conn.execute(
                "insert into pipeline.transaction_results(version,source_id,state,reason) "
                "values (%s,%s,'quarantined',%s)",
                (version, source_id, str(exc)),
            )
            raise
        canonical = conn.execute(
            "insert into pipeline.cleaned_transactions(version,transaction_id,"
            "fingerprint,merchant_id,event_timestamp,transaction_day,amount,categories,quality_flags,"
            "source_split) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "on conflict (version,fingerprint) do nothing returning transaction_id",
            (
                version,
                source_id,
                cleaned.fingerprint,
                cleaned.merchant_id,
                cleaned.event_timestamp,
                cleaned.transaction_day,
                cleaned.amount,
                Jsonb(cleaned.categories),
                Jsonb(cleaned.quality_flags),
                cleaned.source_split,
            ),
        ).fetchone()
        if canonical:
            canonical_id = source_id
            values = {
                "transaction_id": source_id,
                "event_timestamp": cleaned.event_timestamp,
                **cleaned.features,
            }
            conn.execute(
                sql.SQL(
                    "insert into feast_offline.{} ({}) values ({}) "
                    "on conflict (transaction_id) do nothing"
                ).format(
                    sql.Identifier(f"transaction_features_{version}"),
                    sql.SQL(",").join(map(sql.Identifier, values)),
                    sql.SQL(",").join(sql.Placeholder() for _ in values),
                ),
                list(values.values()),
            )
        else:
            canonical_id = conn.execute(
                "select transaction_id from pipeline.cleaned_transactions "
                "where version=%s and fingerprint=%s",
                (version, cleaned.fingerprint),
            ).fetchone()["transaction_id"]
        published = conn.execute(
            "select published_at from pipeline.cleaned_transactions "
            "where version=%s and transaction_id=%s",
            (version, canonical_id),
        ).fetchone()["published_at"]
        state = (
            ("published" if canonical_id == source_id else "duplicate") if published else "pending"
        )
        conn.execute(
            "insert into pipeline.transaction_results(version,source_id,canonical_id,state,"
            "quality_flags) values (%s,%s,%s,%s,%s)",
            (version, source_id, canonical_id, state, Jsonb(cleaned.quality_flags)),
        )
        return canonical_id

    def _label(self, conn, event: Event):
        row = event.row
        merchant = text(row.get("merchant_id"))
        flag = row.get("is_anomaly")
        kind = text(row.get("anomaly_type"))
        if not merchant or flag not in (0, 1) or not kind:
            raise InvalidRecord("invalid_daily_label")
        day = label_date(row.get("date"))
        conn.execute(
            "insert into pipeline.labels(merchant_id,date,is_anomaly,anomaly_type) "
            "values (%s,%s,%s,%s) on conflict (merchant_id,date) do nothing",
            (merchant, day, flag, kind),
        )

    def process(self, messages: list[tuple[str, int, int, bytes | None]]):
        """A return means it is safe for the caller to commit these Kafka offsets."""
        canonical_ids = set()
        version = self.artifact.version
        with self.store.connection() as conn:
            for topic, partition, offset, value in messages:
                state, reason, event = "prepared", None, None
                try:
                    event = decode(value, topic, partition, offset)
                    if event is None:
                        continue
                    if event.operation not in ("r", "c"):
                        raise InvalidRecord("unsupported_source_mutation")
                    if event.table == "training_transactions":
                        canonical = self._transaction(conn, event)
                        if canonical is not None:
                            canonical_ids.add(canonical)
                    else:
                        self._label(conn, event)
                except InvalidRecord as exc:
                    state, reason = "quarantined", str(exc)
                # Receipts survive operational rejection and replays. Source IDs, not
                # operational canonical IDs, define the model's independent input set.
                if event and event.operation in ("r", "c"):
                    conn.execute(
                        "insert into pipeline.detection_revisions(version) values (%s) "
                        "on conflict do nothing",
                        (version,),
                    )
                    changed = False
                    if event.table == "training_transactions":
                        source_id = event.row.get("id")
                        if isinstance(source_id, int) and not isinstance(source_id, bool):
                            changed = (
                                conn.execute(
                                    "insert into pipeline.detection_receipts(version,source_id) "
                                    "values (%s,%s) on conflict do nothing returning source_id",
                                    (version, source_id),
                                ).fetchone()
                                is not None
                            )
                    else:
                        changed = (
                            conn.execute(
                                "select 1 from pipeline.events where version=%s and topic=%s "
                                'and partition=%s and "offset"=%s',
                                (version, topic, partition, offset),
                            ).fetchone()
                            is None
                        )
                    if changed:
                        conn.execute(
                            "update pipeline.detection_revisions set revision=revision+1 "
                            "where version=%s",
                            (version,),
                        )
                conn.execute(
                    'insert into pipeline.events(version,topic,partition,"offset",'
                    "source_table,state,reason,snapshot,source_time) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                    'on conflict (version,topic,partition,"offset") do nothing',
                    (
                        version,
                        topic,
                        partition,
                        offset,
                        event.table if event else None,
                        state,
                        reason,
                        event.snapshot if event else False,
                        event.source_time if event else None,
                    ),
                )
        # Historical data and ledger are committed before this external operation.
        pending = self.store.pending_features(self.artifact, sorted(canonical_ids))
        if pending:
            self.features.publish(pending)
            self.store.mark_published(version, [row["transaction_id"] for row in pending])
        # Processing latency includes feature publication; snapshots are excluded by status().
        with self.store.connection() as conn:
            for topic, partition, offset, _ in messages:
                conn.execute(
                    "update pipeline.events set processed_at=%s where version=%s and "
                    "topic=%s and partition=%s and \"offset\"=%s and state='prepared'",
                    (datetime.now(UTC), version, topic, partition, offset),
                )
                conn.execute(
                    "update pipeline.events set state='processed' where version=%s and "
                    "topic=%s and partition=%s and \"offset\"=%s and state='prepared'",
                    (version, topic, partition, offset),
                )
