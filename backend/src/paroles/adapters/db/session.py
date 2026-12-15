# SPDX-License-Identifier: AGPL-3.0-or-later
"""Async SQLAlchemy engine and session factory."""

import psycopg
from pydantic import SecretStr
from sqlalchemy import event, make_url
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from paroles.adapters.db.roles import APP_ROLE
from paroles.domain.errors import ConfigurationError
from paroles.settings import Settings

_CONNECT_TIMEOUT_S = 5


def create_engine(settings: Settings, *, privileged: bool = False) -> AsyncEngine:
    """Build the async engine. No connection is opened until first use.

    Args:
        settings: Application settings.
        privileged: Connect as the database owner. Only migrations, the seed and the command
            that enables the application role need it. Everything else (API, worker, imports)
            connects as the restricted role ``paroles_app``.

    Raises:
        ConfigurationError: If the role asked for is not configured. There is no fallback to
            the owner: that would silently drop the protection of the history.
    """
    if privileged:
        url = owner_url(settings)
    elif settings.app_database_url is None:
        raise ConfigurationError(
            "PAROLES_APP_DATABASE_URL is not set: the application connects as the restricted "
            "role paroles_app, never as the database owner. Add it to .env (see .env.example), "
            "then run `make migrate`."
        )
    elif _user(settings.app_database_url) != APP_ROLE:
        raise ConfigurationError(
            f"PAROLES_APP_DATABASE_URL must connect as the restricted role {APP_ROLE}: another "
            "role (the owner) would drop the protection of the history and the narrow rights "
            "of the purge (roadmap R15)."
        )
    else:
        url = settings.app_database_url
    engine = create_async_engine(
        url.get_secret_value(),
        pool_pre_ping=True,
        # A database error never prints its bound values: a hypothesis, a client's fingerprint
        # (roadmap R14, docs/legal/retention.md).
        hide_parameters=True,
        connect_args={"connect_timeout": _CONNECT_TIMEOUT_S},
    )
    event.listen(engine.sync_engine, "handle_error", _without_detail)
    return engine


def owner_url(settings: Settings) -> SecretStr:
    """The URL of the database owner, which only the migrations, the seed and the command that
    enables the application role use.

    Raises:
        ConfigurationError: If it is not set (the containers of the application never get it).
    """
    if settings.database_url is None:
        raise ConfigurationError(
            "PAROLES_DATABASE_URL is not set: only the migrations, `paroles admin seed` and "
            "`paroles admin enable-app-role` need the owner's URL; give it to them alone."
        )
    return settings.database_url


def _user(url: SecretStr) -> str | None:
    try:
        return make_url(url.get_secret_value()).username
    except ArgumentError:
        return None


def _without_detail(context: ExceptionContext) -> None:
    """A database error says what failed, never the values: its message loses PostgreSQL's
    DETAIL, which quotes a refused row ("Failing row contains (...)") or key. The fields stay
    readable on ``error.diag`` (roadmap R14)."""
    error, wrapped = context.original_exception, context.sqlalchemy_exception
    if not isinstance(error, psycopg.Error) or error.diag.message_primary is None:
        return
    error.args = (error.diag.message_primary,)
    if wrapped is not None:
        kind = type(error)
        wrapped.args = (f"({kind.__module__}.{kind.__name__}) {error}",)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Build the session factory bound to ``engine``."""
    return async_sessionmaker(engine, expire_on_commit=False)
