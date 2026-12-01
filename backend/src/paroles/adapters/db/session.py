# SPDX-License-Identifier: AGPL-3.0-or-later
"""Async SQLAlchemy engine and session factory."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from paroles.settings import Settings

_CONNECT_TIMEOUT_S = 5


def create_engine(settings: Settings, *, privileged: bool = False) -> AsyncEngine:
    """Build the async engine. No connection is opened until first use.

    Args:
        settings: Application settings.
        privileged: Connect as the database owner (migrations, admin commands). By
            default the restricted application role is used when it is configured.
    """
    url = settings.database_url
    if not privileged and settings.app_database_url is not None:
        url = settings.app_database_url
    return create_async_engine(
        url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": _CONNECT_TIMEOUT_S},
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Build the session factory bound to ``engine``."""
    return async_sessionmaker(engine, expire_on_commit=False)
