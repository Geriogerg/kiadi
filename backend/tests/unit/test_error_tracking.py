# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unhandled errors reported to an error tracker (GlitchTip, roadmap S16, ADR-0028)."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, SecretStr
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from paroles.adapters.observability.errors import ErrorTracker
from paroles.api.app import create_app
from paroles.settings import Settings

DSN = SecretStr("https://public@errors.example.org/1")
CLIENT_ADDRESS = "203.0.113.9"
IN_QUERY = "said-in-the-query-string"
IN_BODY = "said-in-the-body"
IN_COOKIE = "said-in-a-cookie"
IN_HEADER = "said-in-a-header"


class _Recording(Transport):
    """Keeps what would leave for the tracker."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, Any]] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.events.extend(
            dict(event) for item in envelope.items if (event := item.get_event()) is not None
        )


class _Note(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


def _settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        database_url="postgresql+psycopg://user:unused@localhost:1/unused",
        app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
        **overrides,
    )


def _app(errors: ErrorTracker | None = None) -> FastAPI:
    app = create_app(_settings(), errors=errors)

    @app.post("/_fails")
    async def fails(note: _Note) -> None:
        kept = f"a local copy of {note.text}"
        raise RuntimeError(f"{len(kept)} characters could not be handled")

    @app.get("/_slow_down")
    async def slow_down() -> None:
        raise HTTPException(429, "too many requests")

    return app


@pytest.fixture
def sent() -> _Recording:
    return _Recording()


@pytest.fixture
async def client(sent: _Recording) -> AsyncIterator[httpx.AsyncClient]:
    tracker = ErrorTracker(DSN, environment="test", release="paroles@test", transport=sent)
    transport = httpx.ASGITransport(
        app=_app(tracker), raise_app_exceptions=False, client=(CLIENT_ADDRESS, 4321)
    )
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    tracker.close()


async def test_without_an_address_nothing_is_reported() -> None:
    app = _app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/_fails", json={"text": IN_BODY})

    assert response.status_code == 500
    assert app.state.errors.enabled is False


async def test_an_unhandled_error_is_reported_with_its_request_id(
    client: httpx.AsyncClient, sent: _Recording
) -> None:
    response = await client.post("/_fails", json={"text": IN_BODY})

    assert response.status_code == 500
    [event] = sent.events
    [error] = event["exception"]["values"]
    assert error["type"] == "RuntimeError"
    assert event["tags"]["request_id"] == response.json()["request_id"]
    assert (event["environment"], event["release"]) == ("test", "paroles@test")


async def test_a_reported_error_holds_nothing_of_the_request_or_its_sender(
    client: httpx.AsyncClient, sent: _Recording
) -> None:
    await client.post(
        "/_fails",
        params={"q": IN_QUERY},
        json={"text": IN_BODY},
        headers={"Cookie": f"visit={IN_COOKIE}", "User-Agent": IN_HEADER},
    )

    [event] = sent.events
    written = json.dumps(event, default=str)
    for said in (IN_QUERY, IN_BODY, IN_COOKIE, IN_HEADER, CLIENT_ADDRESS):
        assert said not in written
    # The values of the local variables of each frame, the request and its sender have no
    # place in the event at all; nor has the name of the machine.
    assert '"vars"' not in written
    assert not {"request", "user", "extra", "modules"} & set(event)
    assert not event.get("server_name")
    assert not event.get("breadcrumbs", {}).get("values")


async def test_an_error_the_api_answers_itself_is_not_reported(
    client: httpx.AsyncClient, sent: _Recording
) -> None:
    not_found = await client.get("/v1/nothing-here")
    invalid = await client.post("/_fails", json={"unknown": IN_BODY})
    limited = await client.get("/_slow_down")

    assert [r.status_code for r in (not_found, invalid, limited)] == [404, 422, 429]
    assert sent.events == []
