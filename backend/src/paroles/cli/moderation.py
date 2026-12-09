# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles moderation …`: the decisions of a moderator (roadmap S15).

Moderation is administered from this command line: there is no HTTP interface for it. The
commands run as the application role. A decision always carries its reasons (``--facts`` and
``--ground``) and the account that takes it (``--as``). A refused command exits with one line
on the error stream and changes nothing.
"""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Annotated, Any
from uuid import UUID

import typer

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.moderate_statement import ModerateStatement
from paroles.domain.enums import ModerationActionKind
from paroles.domain.errors import DomainError
from paroles.domain.ids import StatementId
from paroles.ports.repositories import UnitOfWork
from paroles.settings import get_settings

moderation_app = typer.Typer(no_args_is_help=True, help="Moderation decisions (S15).")

UowFactory = Callable[[], UnitOfWork]
StatementArg = Annotated[UUID, typer.Argument(help="ID of the statement.")]
ModeratorOpt = Annotated[str, typer.Option("--as", help="Moderator account that decides.")]
FactsOpt = Annotated[
    str,
    typer.Option("--facts", help="What was found: the facts and circumstances (required)."),
]
GroundOpt = Annotated[
    str,
    typer.Option("--ground", help="The rule or the law the decision rests on (required)."),
]


@moderation_app.callback()
def main() -> None:
    """Moderation decisions (S15)."""


def _run[T](work: Callable[[UowFactory], Coroutine[Any, Any, T]]) -> T:
    """Run ``work`` on the application role's engine; a refusal ends the command with one line
    on the error stream."""

    async def with_engine() -> T:
        engine = create_engine(get_settings())
        try:
            session_factory = create_session_factory(engine)
            return await work(lambda: SqlUnitOfWork(session_factory))
        finally:
            await engine.dispose()

    try:
        return asyncio.run(with_engine())
    except DomainError as exc:
        typer.echo(f"Refused: {exc}", err=True)
        raise typer.Exit(code=1) from None


def _decide(
    action: ModerationActionKind, statement_id: UUID, *, moderator: str, facts: str, ground: str
) -> None:
    decided = _run(
        lambda uow_factory: ModerateStatement(uow_factory).run(
            StatementId(statement_id),
            action,
            facts=facts,
            ground=ground,
            moderator_handle=moderator,
        )
    )
    typer.echo(f"Decision {decided.id} recorded: {action.value} on statement {statement_id}")


@moderation_app.command()
def hide(
    statement_id: StatementArg,
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
) -> None:
    """Hide a statement while it is examined: it leaves the search and its page at once."""
    _decide(
        ModerationActionKind.HIDE, statement_id, moderator=moderator, facts=facts, ground=ground
    )
