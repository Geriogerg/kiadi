# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API contract (roadmap R05): errors, headers and stream events a generated client can read.

No database: the claim search is a fake where a test needs one.
"""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from paroles.api.app import create_app
from paroles.settings import Settings

ORIGIN = "http://localhost:3000"


@pytest.fixture
def app() -> FastAPI:
    settings = Settings(
        _env_file=None,
        env="test",
        database_url="postgresql+psycopg://user:unused@localhost:1/unused",
        app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
        api_cors_origins=[ORIGIN],
    )
    app = create_app(settings)

    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError("internal detail that must not leak")

    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_error_responses_carry_noindex(client: httpx.AsyncClient) -> None:
    responses: dict[int, Any] = {
        404: await client.get("/nowhere"),
        422: await client.get("/v1/persons", params={"q": "a"}),
        503: await client.get("/v1/claims/018f0000-0000-7000-8000-000000000000"),
        500: await client.get("/_boom"),
    }

    for status, response in responses.items():
        assert response.status_code == status
        assert response.headers["content-type"] == "application/problem+json"
        assert response.headers.get("x-robots-tag") == "noindex", status
