# SPDX-License-Identifier: AGPL-3.0-or-later
"""``GET /metrics``: counts and durations of the requests, for a Prometheus scraper (roadmap
S16, ADR-0028). Closed unless the server holds a token and the scraper sends it."""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from paroles.api.app import create_app
from paroles.settings import Settings

TOKEN = "not-a-real-metrics-token"
SCRAPER = {"Authorization": f"Bearer {TOKEN}"}


def _app(**settings: Any) -> FastAPI:
    app = create_app(
        Settings(
            _env_file=None,
            env="test",
            database_url="postgresql+psycopg://user:unused@localhost:1/unused",
            app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
            **settings,
        )
    )

    @app.get("/_items/{item_id}")
    async def item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError("an error no handler answers")

    return app


async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async for client in _client(_app(metrics_token=TOKEN)):
        yield client


# S16-E1
async def test_metrics_are_closed_without_the_token(client: httpx.AsyncClient) -> None:
    async for unset in _client(_app()):
        assert (await unset.get("/metrics", headers=SCRAPER)).status_code == 404
        assert (await unset.get("/metrics")).status_code == 404

    nothing = await client.get("/metrics")
    wrong = await client.get("/metrics", headers={"Authorization": "Bearer another-token"})
    basic = await client.get("/metrics", headers={"Authorization": f"Basic {TOKEN}"})
    opened = await client.get("/metrics", headers=SCRAPER)

    # 404, like any address the API does not know: nothing says the page exists.
    assert [r.status_code for r in (nothing, wrong, basic)] == [404, 404, 404]
    assert nothing.json()["title"] == "Not Found"
    assert opened.status_code == 200
    assert opened.headers["content-type"].startswith("text/plain")


# S16-E2
async def test_metrics_count_requests_by_route_and_status(client: httpx.AsyncClient) -> None:
    await client.get("/_items/7")
    await client.get("/_items/8?detail=said-in-the-query")
    await client.get("/_items/not-a-number")
    await client.get("/nowhere/123")
    await client.get("/_boom")
    await client.request("BREW", "/_items/9")

    metrics = (await client.get("/metrics", headers=SCRAPER)).text

    counted = 'paroles_http_requests_total{method="GET",route="/_items/{item_id}",status='
    assert f'{counted}"200"}} 2.0' in metrics
    assert f'{counted}"422"}} 1.0' in metrics
    assert 'paroles_http_requests_total{method="GET",route="/_boom",status="500"} 1.0' in metrics
    # An address no route answers is one label, whatever was asked; so is an unusual method.
    assert 'paroles_http_requests_total{method="GET",route="unmatched",status="404"} 1.0' in metrics
    assert 'method="OTHER"' in metrics
    for asked in ("/_items/7", "/_items/8", "not-a-number", "nowhere", "said-in-the-query", "BREW"):
        assert asked not in metrics


# S16-E3
async def test_metrics_time_requests(client: httpx.AsyncClient) -> None:
    await client.get("/_items/7")
    await client.get("/_items/8")

    metrics = (await client.get("/metrics", headers=SCRAPER)).text

    timed = 'paroles_http_request_duration_seconds_count{method="GET",route="/_items/{item_id}"}'
    assert f"{timed} 2.0" in metrics
    assert 'paroles_http_request_duration_seconds_bucket{le="0.1",method="GET"' in metrics


# S16-E4: the page is for the operator, not for the clients of the API.
async def test_metrics_stay_out_of_the_api_contract(client: httpx.AsyncClient) -> None:
    contract = (await client.get("/openapi.json")).json()

    assert "/metrics" not in contract["paths"]


# Two servers of one process (tests, a reload) each count their own requests.
async def test_each_app_counts_its_own_requests(client: httpx.AsyncClient) -> None:
    await client.get("/_items/7")

    async for other in _client(_app(metrics_token=TOKEN)):
        metrics = (await other.get("/metrics", headers=SCRAPER)).text

    assert "/_items/{item_id}" not in metrics
