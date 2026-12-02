# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared Postgres for integration tests: one container per session, one database per test.

Tests connect as the restricted application role ``paroles_app``, like the application does.
The owner is used for what only the owner does: migrations, the seed command, enabling the role.
"""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer

POSTGRES_IMAGE = "pgvector/pgvector:pg18"
BACKEND_DIR = Path(__file__).resolve().parents[2]
APP_ROLE = "paroles_app"
APP_PASSWORD = "test-only-not-a-secret"


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = database_url
    config.attributes["configure_logging"] = False
    return config


def create_app_role(server: PostgresContainer, password: str = APP_PASSWORD) -> None:
    """Create the application role with a login, or reset its password.

    Roles belong to the server: the migrations then find the role and only grant it its
    privileges in each new database.
    """
    with psycopg.connect(
        host=server.get_container_host_ip(),
        port=int(server.get_exposed_port(5432)),
        user=server.username,
        password=server.password,
        dbname=server.dbname,
        autocommit=True,
    ) as connection:
        exists = connection.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_ROLE,)
        ).fetchone()
        action = psycopg.sql.SQL("ALTER" if exists else "CREATE")
        connection.execute(
            psycopg.sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                action, psycopg.sql.Identifier(APP_ROLE), psycopg.sql.Literal(password)
            )
        )


def as_app_role(owner_url: str, password: str = APP_PASSWORD) -> str:
    """The same database, reached as the application role."""
    url = make_url(owner_url).set(username=APP_ROLE, password=password)
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[PostgresContainer]:
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        create_app_role(container)
        yield container


@pytest.fixture
def database_url(postgres_server: PostgresContainer) -> str:
    """Owner URL of a new, empty database."""
    name = f"t_{uuid4().hex}"
    host = postgres_server.get_container_host_ip()
    port = int(postgres_server.get_exposed_port(5432))
    with psycopg.connect(
        host=host,
        port=port,
        user=postgres_server.username,
        password=postgres_server.password,
        dbname=postgres_server.dbname,
        autocommit=True,
    ) as connection:
        connection.execute(f'CREATE DATABASE "{name}"')
    base_url = postgres_server.get_connection_url()
    return f"{base_url.rsplit('/', 1)[0]}/{name}"


@pytest.fixture
def migrated_url(database_url: str) -> str:
    """Owner URL of a new database with every migration applied."""
    command.upgrade(alembic_config(database_url), "head")
    return database_url


@pytest.fixture
def app_url(migrated_url: str) -> str:
    """URL of a migrated database, reached as the application role."""
    return as_app_role(migrated_url)


@pytest.fixture
def engine(app_url: str) -> Iterator[Engine]:
    """Synchronous engine connected as the application role (the default for tests)."""
    engine = create_engine(app_url)
    yield engine
    engine.dispose()


@pytest.fixture
def owner_engine(migrated_url: str) -> Iterator[Engine]:
    """Synchronous engine connected as the owner, for what the application role may not do."""
    engine = create_engine(migrated_url)
    yield engine
    engine.dispose()


@pytest.fixture
async def session_factory(app_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Async sessions connected as the application role."""
    engine = create_async_engine(app_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()
