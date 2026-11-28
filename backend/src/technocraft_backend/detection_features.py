"""Offline-only, immutable model views. Inference always reads through Feast."""

from datetime import UTC, datetime, timedelta

import pandas as pd
from feast import Entity, FeatureView, Field, ValueType
from feast.infra.offline_stores.contrib.postgres_offline_store.postgres_source import (
    PostgreSQLSource,
)
from feast.types import Bool, Float64, Int64, String
from psycopg.types.json import Jsonb

from .detection_inputs import CONTRACT, DAY_TYPES, TX_TYPES, json_safe, restore
from .feature_store import Features


class DetectionFeatures:
    def __init__(self, store, version, *, initialize=False):
        self.db = store
        self.store = Features(store.pool.conninfo, store.artifact(version)).store
        entity = Entity(name="detection_row", join_keys=["row_key"], value_type=ValueType.STRING)
        self.views = {}
        for kind, types in (("day", DAY_TYPES), ("transaction", TX_TYPES)):
            casts = {
                "int32": "integer",
                "int64": "bigint",
                "float64": "double precision",
                "bool": "boolean",
                "object": "text",
            }
            columns = ", ".join(
                f"(payload->>'{key}')::{casts[dtype]} as {key}" for key, dtype in types.items()
            )
            source = PostgreSQLSource(
                name=f"detection_{kind}_source_v1",
                query=f"select row_key,event_timestamp,1::bigint as present,{columns} "
                f"from feast_offline.detection_features_v1 where kind='{kind}'",
                timestamp_field="event_timestamp",
            )
            dtypes = {
                "int32": Int64,
                "int64": Int64,
                "float64": Float64,
                "bool": Bool,
                "object": String,
            }
            view = FeatureView(
                name=f"detection_{kind}_v1",
                entities=[entity],
                source=source,
                ttl=timedelta(0),
                online=False,
                schema=[Field(name=k, dtype=dtypes[v]) for k, v in types.items()]
                + [Field(name="present", dtype=Int64)],
                tags={"contract": CONTRACT, "privacy": "no-card-identifiers"},
            )
            self.views[kind] = view
        if initialize:
            self.store.apply([entity, *self.views.values()])

    def publish(self, run_id, tx, days, *, stop=None):
        stamp = datetime.now(UTC)
        entities = {}
        with self.db.connection() as conn:
            for kind, frame in (("transaction", tx), ("day", days)):
                if stop and stop.is_set():
                    raise InterruptedError("Detection stopping")
                rows = []
                keys = []
                for i, payload in enumerate(frame.to_dict("records")):
                    key = f"{run_id}:{kind}:{i}"
                    keys.append(key)
                    rows.append((key, run_id, kind, stamp, Jsonb(json_safe(payload))))
                with conn.cursor() as cursor:
                    for start in range(0, len(rows), 500):
                        if stop and stop.is_set():
                            raise InterruptedError("Detection stopping")
                        cursor.executemany(
                            "insert into feast_offline.detection_features_v1 "
                            "(row_key,run_id,kind,event_timestamp,payload) values (%s,%s,%s,%s,%s)",
                            rows[start : start + 500],
                        )
                entities[kind] = pd.DataFrame({"row_key": keys, "event_timestamp": stamp})
        return entities

    def historical(self, kind, entities, *, stop=None):
        types = DAY_TYPES if kind == "day" else TX_TYPES
        references = [f"{self.views[kind].name}:{key}" for key in [*types, "present"]]
        parts = []
        for start in range(0, len(entities), 2500):
            if stop and stop.is_set():
                raise InterruptedError("Detection stopping")
            entity_chunk = entities.iloc[start : start + 2500]
            retrieved = self.store.get_historical_features(
                entity_df=entity_chunk, features=references
            ).to_df()
            if (
                len(retrieved) != len(entity_chunk)
                or retrieved.present.isna().any()
                or retrieved.row_key.duplicated().any()
            ):
                raise ValueError("Incomplete model feature snapshot")
            parts.append(retrieved.set_index("row_key").loc[entity_chunk.row_key].reset_index())
        if not parts:
            return pd.DataFrame(columns=types)
        frame = pd.concat(parts, ignore_index=True)
        nullable = {"holiday", "ticket_median"} if kind == "day" else {"amount"}
        if frame[[key for key in types if key not in nullable]].isna().any().any():
            raise ValueError("Required model feature is missing")
        return restore(frame, types)
