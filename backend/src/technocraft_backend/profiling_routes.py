"""Read-only profiling endpoints protected by the standard operator credential."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from . import profiling
from .analytics import Analytics
from .profiling_schemas import ClusterDetail, MerchantProfile, ProfilingOverview


def profiling_router(settings, database, authenticate):
    router = APIRouter(prefix="/profiling", dependencies=[Depends(authenticate)])

    def analytics():
        with database.session() as session:
            yield Analytics(session, settings)

    service = Annotated[Analytics, Depends(analytics)]

    @router.get("/merchants/{merchant_id}", response_model=MerchantProfile)
    def merchant(merchant_id: Annotated[str, Path(min_length=1, max_length=200)], db: service):
        return profiling.merchant_profile(db, merchant_id)

    @router.get("/clusters", response_model=ProfilingOverview)
    def clusters(db: service):
        return profiling.overview(db)

    @router.get("/clusters/{cluster_id}", response_model=ClusterDetail)
    def cluster(
        cluster_id: Annotated[int, Path(gt=0)],
        run_id: Annotated[int, Query(gt=0)],
        db: service,
        q: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    ):
        return profiling.cluster_detail(db, cluster_id, run_id, q, limit, offset)

    return router
