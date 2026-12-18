# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's line per request names the template of its route, never the values in its path:
``GET /v1/users/{handle}`` holds a handle, which is never logged (ADR-0032, S24 review)."""

import json
from collections.abc import AsyncIterator

import httpx
import pytest
import structlog
from fastapi import FastAPI

from paroles.api.app import create_app
from paroles.settings import Settings

HANDLE = "camille-temoin"


@pytest.fixture(autouse=True)
def _reset_structlog() -> AsyncIterator[None]:
    yield
    structlog.reset_defaults()


def _app() -> FastAPI:
    app = create_app(
        Settings(
            _env_file=None,
            env="test",
            log_level="INFO",
            database_url="postgresql+psycopg://user:unused@127.0.0.1:1/unused",
            app_database_url="postgresql+psycopg://paroles_app:unused@127.0.0.1:1/unused",
        )
    )

    @app.get("/_items/{item_id}")
    async def item(item_id: str) -> dict[str, str]:
        return {"item_id": item_id}

    return app


async def _requests(*paths: str) -> None:
    transport = httpx.ASGITransport(app=_app(), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for path in paths:
            await client.get(path)


def _lines(out: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in out.splitlines() if line.startswith("{")]


async def test_the_request_log_names_the_route_never_the_values_in_its_path(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The profile's database is out of reach here: its line is the one of a failed request.
    await _requests(f"/v1/users/{HANDLE}", f"/_items/{HANDLE}", f"/nowhere/{HANDLE}")

    out = capsys.readouterr().out
    logged = [line for line in _lines(out) if line["event"] in {"request", "request_failed"}]
    assert HANDLE not in out
    assert [line["route"] for line in logged] == [
        "/v1/users/{handle}",
        "/_items/{item_id}",
        "unmatched",
    ]
    assert all("path" not in line for line in logged)
