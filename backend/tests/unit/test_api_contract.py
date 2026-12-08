# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API contract (roadmap R05): errors, headers and stream events a generated client can read.

No database: the claim search is a fake where a test needs one.
"""

from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from paroles.api.app import create_app
from paroles.api.deps import get_search_claim
from paroles.domain.errors import RateLimitedError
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


class RateLimitedSearch:
    """A claim search that refuses every new search: the client searched too much."""

    async def submit(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RateLimitedError(retry_after_s=120)


async def test_a_429_is_readable_from_another_origin(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    app.dependency_overrides[get_search_claim] = RateLimitedSearch
    body = {"person_id": str(uuid4()), "hypothesis": "Il faut une hypothèse fictive"}

    response = await client.post("/v1/claims/search", json=body, headers={"Origin": ORIGIN})

    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["access-control-allow-origin"] == ORIGIN
    exposed = {
        name.strip().lower()
        for name in response.headers["access-control-expose-headers"].split(",")
    }
    assert {"retry-after", "x-method-version", "location", "x-request-id"} <= exposed
    assert response.headers["retry-after"] == "120"
    assert response.json()["retry_after_s"] == 120
