"""Authenticated assistant endpoints; responses never contain provider errors."""

from fastapi import APIRouter, Depends, HTTPException, Response

from .assistant import AssistantUnavailable
from .assistant_schemas import AssistantQuestion, AssistantReply, AssistantStatus


def assistant_router(service, authenticate):
    router = APIRouter(prefix="/assistant", dependencies=[Depends(authenticate)])

    @router.get("/status", response_model=AssistantStatus)
    async def status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return await service.status()

    @router.post("/ask", response_model=AssistantReply)
    async def ask(question: AssistantQuestion, response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            return await service.ask(question)
        except AssistantUnavailable as error:
            raise HTTPException(
                error.status_code,
                {"code": error.code, "message": error.message},
                headers={"Cache-Control": "no-store"},
            ) from None

    return router
