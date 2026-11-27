"""Local backend token authentication; no external identity service is required."""

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .schemas import Operator


def authentication(settings):
    bearer = HTTPBearer(auto_error=False)

    def authenticate(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Operator:
        if credentials and secrets.compare_digest(
            credentials.credentials.encode(), settings.api_token.encode()
        ):
            return Operator(subject="backend", authentication="backend_token", role="admin")
        raise HTTPException(
            401, "Invalid backend credentials", headers={"WWW-Authenticate": "Bearer"}
        )

    return authenticate
