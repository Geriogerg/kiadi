# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from fastapi import FastAPI
from testcontainers.community.postgres import PostgresContainer

from paroles.api.app import create_app
from paroles.settings import Settings

from .conftest import APP_ROLE, POSTGRES_IMAGE, as_app_role, create_app_role

pytestmark = pytest.mark.integration


@pytest.fixture
def postgres() -> Iterator[PostgresContainer]:
    # Its own server: the test stops it.
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        create_app_role(container)
        yield container


@pytest.fixture
async def app(postgres: PostgresContainer) -> AsyncIterator[FastAPI]:
    owner_url = postgres.get_connection_url()
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=owner_url,
        app_database_url=as_app_role(owner_url),
    )
    app = create_app(settings)
    yield app
    await app.state.engine.dispose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_healthz_reports_db_status(
    postgres: PostgresContainer, app: FastAPI, client: httpx.AsyncClient
) -> None:
    up = await client.get("/healthz")

    assert app.state.engine.url.username == APP_ROLE
    assert up.status_code == 200
    assert up.json() == {"status": "ok", "db": "ok"}

    postgres.get_wrapped_container().stop(timeout=2)  # stopped, not removed: the fixture cleans up
    down = await client.get("/healthz")

    assert down.status_code == 503
    assert down.json() == {"status": "degraded", "db": "error"}
