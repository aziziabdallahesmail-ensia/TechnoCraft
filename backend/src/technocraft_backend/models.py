"""SQLModel mappings for existing private pipeline tables, never public API schemas."""

from datetime import date as CalendarDate
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Column, DateTime, Numeric
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class CleanTransaction(SQLModel, table=True):
    __tablename__ = "cleaned_transactions"
    __table_args__ = {"schema": "pipeline"}

    version: str = Field(primary_key=True)
    transaction_id: int = Field(primary_key=True)
    merchant_id: str
    event_timestamp: datetime = Field(sa_column=Column(DateTime(timezone=True)))
    transaction_day: CalendarDate
    amount: Decimal = Field(sa_column=Column(Numeric))
    categories: dict[str, str] = Field(sa_column=Column(JSONB))
    quality_flags: list[str] = Field(sa_column=Column(JSONB))
    source_split: str
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))
    published_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


class TransactionResult(SQLModel, table=True):
    __tablename__ = "transaction_results"
    __table_args__ = {"schema": "pipeline"}

    version: str = Field(primary_key=True)
    source_id: int = Field(primary_key=True)
    canonical_id: int | None
    state: str
    reason: str | None
    quality_flags: list[str] = Field(sa_column=Column(JSONB))
    processed_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))


class DailyLabel(SQLModel, table=True):
    __tablename__ = "labels"
    __table_args__ = {"schema": "pipeline"}

    # Only merchant/date are mapped. Training targets are not monitoring results.
    merchant_id: str = Field(primary_key=True)
    date: CalendarDate = Field(primary_key=True)


class WorkerState(SQLModel, table=True):
    __tablename__ = "worker_state"
    __table_args__ = {"schema": "pipeline"}

    consumer_group: str = Field(primary_key=True)
    version: str
    heartbeat_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))
    state: str
    error_code: str | None = None


class SourceTransaction(SQLModel, table=True):
    __tablename__ = "training_transactions"
    __table_args__ = {"schema": "public"}

    # Only count source records to detect an ingestion backlog. No card field is mapped.
    id: int = Field(primary_key=True)


class ProfilingRun(SQLModel, table=True):
    __tablename__ = "profiling_runs"
    __table_args__ = {"schema": "pipeline"}

    id: int | None = Field(default=None, sa_column=Column(BigInteger, primary_key=True))
    version: str
    fingerprint: str
    state: str
    start_date: CalendarDate
    end_date: CalendarDate
    cutoff_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))
    config: dict = Field(sa_column=Column(JSONB))
    quality: dict = Field(sa_column=Column(JSONB))
    cluster_count: int
    merchant_count: int
    duration_ms: int


class ProfilingCluster(SQLModel, table=True):
    __tablename__ = "profiling_clusters"
    __table_args__ = {"schema": "pipeline"}

    run_id: int = Field(primary_key=True)
    cluster_id: int = Field(primary_key=True)
    payload: dict = Field(sa_column=Column(JSONB))


class ProfilingMember(SQLModel, table=True):
    __tablename__ = "profiling_memberships"
    __table_args__ = {"schema": "pipeline"}

    run_id: int = Field(primary_key=True)
    merchant_id: str = Field(primary_key=True)
    cluster_id: int | None = None
    payload: dict = Field(sa_column=Column(JSONB))
