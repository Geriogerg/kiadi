# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI dependencies: the only place where the API wires concrete adapters."""

from collections.abc import Awaitable, Callable
from functools import partial
from typing import Protocol

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine

from paroles.adapters.db.health import database_is_up
from paroles.adapters.db.session import create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.statement_page import GetStatementPage, StatementPage
from paroles.domain.ids import StatementId

DatabaseCheck = Callable[[], Awaitable[bool]]


def get_engine(request: Request) -> AsyncEngine:
    """Return the engine created by the application factory."""
    engine: AsyncEngine = request.app.state.engine
    return engine


def get_database_check(request: Request) -> DatabaseCheck:
    """Return a zero-argument coroutine function telling whether the database answers."""
    return partial(database_is_up, get_engine(request))


class StatementPageQuery(Protocol):
    async def run(self, statement_id: StatementId) -> StatementPage | None: ...


def get_statement_page(request: Request) -> StatementPageQuery:
    """The read model of a statement's page, on the application role's engine."""
    session_factory = create_session_factory(get_engine(request))
    return GetStatementPage(lambda: SqlUnitOfWork(session_factory))
