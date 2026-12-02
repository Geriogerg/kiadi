# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI dependencies: the only place where the API wires concrete adapters."""

from collections.abc import Awaitable, Callable
from functools import partial

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine

from paroles.adapters.db.health import database_is_up

DatabaseCheck = Callable[[], Awaitable[bool]]


def get_engine(request: Request) -> AsyncEngine:
    """Return the engine created by the application factory."""
    engine: AsyncEngine = request.app.state.engine
    return engine


def get_database_check(request: Request) -> DatabaseCheck:
    """Return a zero-argument coroutine function telling whether the database answers."""
    return partial(database_is_up, get_engine(request))
