# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import AsyncIterator

import httpx
import pytest
import structlog
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from paroles.api.app import create_app
from paroles.api.deps import get_database_check
from paroles.api.errors import PROBLEM_JSON
from paroles.settings import Settings

ORIGIN = "http://localhost:3000"


class _Note(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


def _database_check(*, up: bool):
    async def check() -> bool:
        return up

    return lambda: check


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
    app.dependency_overrides[get_database_check] = _database_check(up=True)

    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError("internal detail that must not leak")

    @app.get("/_items/{item_id}")
    async def item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    @app.get("/_stream")
    async def stream() -> StreamingResponse:
        async def body() -> AsyncIterator[str]:
            yield str(structlog.contextvars.get_contextvars().get("request_id"))

        return StreamingResponse(body())

    @app.post("/_notes")
    async def note(note: _Note) -> dict[str, int]:
        return {"length": len(note.text)}

    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_healthz_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok"}


async def test_healthz_degraded_when_database_is_down(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    app.dependency_overrides[get_database_check] = _database_check(up=False)

    response = await client.get("/healthz")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "db": "error"}


async def test_response_carries_a_generated_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert len(response.headers["X-Request-ID"]) == 32


# S16-C4: what runs while an answer is streamed (the calls to the LLM of a search) still knows
# the id of its request: the trace of a call is found by it.
async def test_a_streamed_answer_still_knows_its_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/_stream")

    assert response.text == response.headers["X-Request-ID"]


async def test_safe_incoming_request_id_is_kept(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"X-Request-ID": "abc-123"})

    assert response.headers["X-Request-ID"] == "abc-123"


async def test_unsafe_incoming_request_id_is_replaced(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"X-Request-ID": "bad id\twith spaces"})

    assert response.headers["X-Request-ID"] != "bad id\twith spaces"
    assert len(response.headers["X-Request-ID"]) == 32


async def test_not_found_is_problem_json(client: httpx.AsyncClient) -> None:
    response = await client.get("/nope", headers={"X-Request-ID": "req-1"})

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "instance": "/nope",
        "detail": "Not Found",
        "request_id": "req-1",
    }


async def test_validation_error_is_problem_json_without_echoing_input(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/_items/not-a-number")

    body = response.json()
    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_JSON
    assert body["errors"][0]["loc"] == ["path", "item_id"]
    assert "input" not in body["errors"][0]
    assert "not-a-number" not in str(body["errors"])


async def test_validation_error_never_echoes_the_name_of_an_unknown_field(
    client: httpx.AsyncClient,
) -> None:
    # The name of a field the route does not know is written by the sender, like a value.
    sent = {"text": "x", "camille@example.org": "y", "mot de passe temoin": "z"}

    response = await client.post("/_notes", json=sent)

    body = response.json()
    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_JSON
    assert [(error["loc"], error["type"]) for error in body["errors"]] == [
        (["body"], "extra_forbidden"),
        (["body"], "extra_forbidden"),
    ]
    assert "camille" not in response.text
    assert "temoin" not in response.text
    # A field the route knows is still named: the route wrote that name, not the sender.
    missing = await client.post("/_notes", json={})
    assert missing.json()["errors"][0]["loc"] == ["body", "text"]


async def test_unhandled_error_is_problem_json_without_internal_detail(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/_boom")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["title"] == "Internal Server Error"
    assert "internal detail" not in response.text


async def test_cors_allows_configured_origin_only(client: httpx.AsyncClient) -> None:
    allowed = await client.get("/healthz", headers={"Origin": ORIGIN})
    refused = await client.get("/healthz", headers={"Origin": "http://elsewhere.example"})

    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-origin" not in refused.headers
