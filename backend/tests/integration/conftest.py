# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared Postgres for integration tests: one container per session, one database per test."""

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine
from testcontainers.community.postgres import PostgresContainer

POSTGRES_IMAGE = "pgvector/pgvector:pg18"
BACKEND_DIR = Path(__file__).resolve().parents[2]


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = database_url
    config.attributes["configure_logging"] = False
    return config


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[PostgresContainer]:
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        yield container


@pytest.fixture
def database_url(postgres_server: PostgresContainer) -> str:
    """URL of a new, empty database."""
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
    """URL of a new database with every migration applied."""
    command.upgrade(alembic_config(database_url), "head")
    return database_url


@pytest.fixture
def engine(migrated_url: str) -> Iterator[Engine]:
    """Synchronous engine on a migrated database (the same driver works in both modes)."""
    engine = create_engine(migrated_url)
    yield engine
    engine.dispose()
