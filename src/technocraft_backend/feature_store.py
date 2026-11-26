"""Feast definitions and PostgreSQL online/offline adapters."""

from datetime import timedelta

import pandas as pd
from feast import Entity, FeatureService, FeatureStore, FeatureView, Field, PushSource, ValueType
from feast.data_source import PushMode
from feast.infra.offline_stores.contrib.postgres_offline_store.postgres_source import (
    PostgreSQLSource,
)
from feast.repo_config import RepoConfig
from feast.types import Float64, Int64
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import URL

from .preprocessing import Artifact


class Features:
    def __init__(self, dsn: str, artifact: Artifact, *, initialize: bool = False):
        self.artifact = artifact
        connection = conninfo_to_dict(dsn)
        common = {
            "type": "postgres",
            "host": connection.get("host", "localhost"),
            "port": int(connection.get("port", 5432)),
            "database": connection.get("dbname", "postgres"),
            "user": connection.get("user", "postgres"),
            "password": connection.get("password", ""),
            "sslmode": connection.get("sslmode", "require"),
        }
        if connection.get("sslrootcert"):
            common["sslrootcert_path"] = connection["sslrootcert"]
        registry_query = {
            "sslmode": common["sslmode"],
            "options": "-csearch_path=feast_registry,public",
        }
        if connection.get("sslrootcert"):
            registry_query["sslrootcert"] = connection["sslrootcert"]
        registry_url = URL.create(
            "postgresql+psycopg",
            username=common["user"],
            password=common["password"],
            host=common["host"],
            port=common["port"],
            database=common["database"],
            query=registry_query,
        ).render_as_string(hide_password=False)
        self.store = FeatureStore(
            config=RepoConfig(
                project="technocraft",
                provider="local",
                registry={
                    "registry_type": "sql",
                    "path": registry_url,
                    "schema_mode": "auto" if initialize else "verify",
                    "sqlalchemy_config_kwargs": {
                        "pool_size": 2,
                        "max_overflow": 2,
                        "pool_pre_ping": True,
                    },
                },
                offline_store={
                    **common,
                    "db_schema": "feast_offline",
                    "entity_select_mode": "embed_query",
                },
                online_store={
                    **common,
                    "db_schema": "feast_online",
                    "vector_enabled": False,
                    "min_conn": 1,
                    "max_conn": 4,
                },
                entity_key_serialization_version=3,
            )
        )
        self.view_name = f"transaction_features_{artifact.version}"
        self.push_name = f"transactions_push_{artifact.version}"
        entity = Entity(
            name="transaction", join_keys=["transaction_id"], value_type=ValueType.INT64
        )
        batch = PostgreSQLSource(
            name=f"transactions_batch_{artifact.version}",
            table=f"feast_offline.{self.view_name}",
            timestamp_field="event_timestamp",
        )
        push = PushSource(name=self.push_name, batch_source=batch)
        self.view = FeatureView(
            name=self.view_name,
            entities=[entity],
            source=push,
            ttl=timedelta(0),
            schema=[
                Field(name=name, dtype=Float64 if name == "amount" else Int64)
                for name in artifact.feature_names
            ],
            online=True,
            tags={
                "preprocessing_version": artifact.version,
                "artifact_checksum": artifact.checksum,
            },
        )
        self.service = FeatureService(name=f"transactions_{artifact.version}", features=[self.view])
        if initialize:
            self.store.apply([entity, push, self.view, self.service])

    @property
    def references(self):
        return [f"{self.view_name}:{name}" for name in self.artifact.feature_names]

    def publish(self, rows: list[dict]):
        if not rows:
            return
        frame = pd.DataFrame(rows)
        frame["event_timestamp"] = pd.to_datetime(frame["event_timestamp"], utc=True)
        self.store.push(self.push_name, frame, to=PushMode.ONLINE)

    def online(self, transaction_id: int) -> dict:
        values = self.store.get_online_features(
            features=self.references, entity_rows=[{"transaction_id": transaction_id}]
        ).to_dict()
        return {name: values[name][0] for name in self.artifact.feature_names}

    def historical(self, entities: pd.DataFrame) -> pd.DataFrame:
        return self.store.get_historical_features(
            entity_df=entities, features=self.references
        ).to_df()
