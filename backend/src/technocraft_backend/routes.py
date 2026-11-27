"""Operator-facing monitoring routes. Model execution is intentionally absent."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import Field

from .analytics import Analytics
from .schemas import (
    ActivityFilters,
    Anomaly,
    AnomalyExplanation,
    AnomalyList,
    AnomalyType,
    Breakdown,
    Context,
    Criticality,
    Dimension,
    FilterOptions,
    Granularity,
    MerchantDetail,
    MerchantList,
    Operator,
    Summary,
    TransactionDetail,
    TransactionList,
    Trends,
)


class TrendQuery(ActivityFilters):
    granularity: Granularity = "daily"


class BreakdownQuery(ActivityFilters):
    group_by: Dimension = "payment_channel"
    limit: int = Field(default=100, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=1000000)


class MerchantQuery(ActivityFilters):
    q: str | None = Field(default=None, min_length=1, max_length=200)
    sort_by: Literal["merchant_id", "transaction_count", "total_amount", "last_transaction_at"] = (
        "merchant_id"
    )
    order: Literal["asc", "desc"] = "asc"
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=1000000)


class TransactionQuery(ActivityFilters):
    sort_by: Literal["timestamp", "amount", "merchant_id", "transaction_id"] = "timestamp"
    order: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=1000000)


class AnomalyQuery(ActivityFilters):
    anomaly_type: AnomalyType | None = None
    criticality: Criticality | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=1000000)


def filters_from(query):
    return ActivityFilters.model_validate(
        query.model_dump(include=set(ActivityFilters.model_fields))
    )


def monitoring_router(settings, database, authenticate):
    router = APIRouter(dependencies=[Depends(authenticate)])

    def analytics():
        with database.session() as session:
            yield Analytics(session, settings)

    service = Annotated[Analytics, Depends(analytics)]

    @router.get("/auth/me", response_model=Operator)
    def me(operator: Annotated[Operator, Depends(authenticate)]):
        return operator

    @router.get("/dashboard/summary", response_model=Summary)
    def summary(query: Annotated[ActivityFilters, Query()], db: service):
        return db.summary(db.context(query))

    @router.get("/dashboard/trends", response_model=Trends)
    def trends(query: Annotated[TrendQuery, Query()], db: service):
        return db.trends(db.context(filters_from(query)), query.granularity)

    @router.get("/dashboard/breakdown", response_model=Breakdown)
    def breakdown(query: Annotated[BreakdownQuery, Query()], db: service):
        return db.breakdown(
            db.context(filters_from(query)), query.group_by, query.limit, query.offset
        )

    @router.get("/data/status", response_model=Context)
    def data_status(query: Annotated[ActivityFilters, Query()], db: service):
        return db.context(query)

    @router.get("/filters", response_model=FilterOptions)
    def filters(query: Annotated[ActivityFilters, Query()], db: service):
        return db.filter_options(db.context(query))

    @router.get("/merchants", response_model=MerchantList)
    def merchants(query: Annotated[MerchantQuery, Query()], db: service):
        return db.merchants(
            db.context(filters_from(query)),
            query.q,
            query.sort_by,
            query.order,
            query.limit,
            query.offset,
        )

    @router.get("/merchants/{merchant_id}", response_model=MerchantDetail)
    def merchant(
        merchant_id: Annotated[str, Path(min_length=1, max_length=200)],
        query: Annotated[ActivityFilters, Query()],
        db: service,
    ):
        if query.merchant_id and query.merchant_id != merchant_id:
            raise HTTPException(422, "merchant_id filter must match the requested merchant")
        return db.merchant_detail(db.context(query.model_copy(update={"merchant_id": merchant_id})))

    @router.get("/transactions", response_model=TransactionList)
    def transactions(query: Annotated[TransactionQuery, Query()], db: service):
        return db.transactions(
            db.context(filters_from(query)), query.sort_by, query.order, query.limit, query.offset
        )

    @router.get("/transactions/{transaction_id}", response_model=TransactionDetail)
    def transaction(transaction_id: Annotated[int, Path(gt=0)], db: service):
        return db.transaction_detail(transaction_id)

    @router.get("/anomalies", response_model=AnomalyList)
    def anomalies(query: Annotated[AnomalyQuery, Query()]):
        # No database query: training labels must never masquerade as model results.
        return AnomalyList(limit=query.limit, offset=query.offset)

    @router.get("/anomalies/{anomaly_id}", response_model=Anomaly)
    def anomaly(anomaly_id: Annotated[str, Path(min_length=1, max_length=200)]):
        raise HTTPException(
            503, {"code": "detection_unavailable", "message": "Detection unavailable"}
        )

    @router.get("/anomalies/{anomaly_id}/explanation", response_model=AnomalyExplanation)
    def explanation(anomaly_id: Annotated[str, Path(min_length=1, max_length=200)]):
        raise HTTPException(
            503, {"code": "detection_unavailable", "message": "Detection unavailable"}
        )

    return router
