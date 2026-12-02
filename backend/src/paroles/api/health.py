# SPDX-License-Identifier: AGPL-3.0-or-later
"""Liveness endpoint."""

from http import HTTPStatus
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from paroles.api.deps import DatabaseCheck, get_database_check

router = APIRouter(tags=["ops"])


class Health(BaseModel):
    """Service status and the result of a real database round trip."""

    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]


@router.get("/healthz", responses={HTTPStatus.SERVICE_UNAVAILABLE: {"model": Health}})
async def healthz(
    response: Response,
    database_check: Annotated[DatabaseCheck, Depends(get_database_check)],
) -> Health:
    """Report whether the API can reach its database."""
    if await database_check():
        return Health(status="ok", db="ok")
    response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
    return Health(status="degraded", db="error")
