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
from paroles.application.reject_report import RejectReport
from paroles.domain.enums import ModerationActionKind
from paroles.domain.errors import DomainError
from paroles.domain.ids import ReportId, StatementId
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
ReportOpt = Annotated[
    UUID | None,
    typer.Option("--report", help="The notice this decision answers: it is closed with it."),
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
    action: ModerationActionKind,
    statement_id: UUID,
    *,
    moderator: str,
    facts: str,
    ground: str,
    report: UUID | None,
) -> None:
    decided = _run(
        lambda uow_factory: ModerateStatement(uow_factory).run(
            StatementId(statement_id),
            action,
            facts=facts,
            ground=ground,
            moderator_handle=moderator,
            report_id=None if report is None else ReportId(report),
        )
    )
    closed = "" if report is None else f"; report {report} is closed (actioned)"
    typer.echo(
        f"Decision {decided.id} recorded: {action.value} on statement {statement_id}{closed}"
    )


@moderation_app.command()
def hide(
    statement_id: StatementArg,
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
    report: ReportOpt = None,
) -> None:
    """Hide a statement while it is examined: it leaves the search and its page at once."""
    _decide(
        ModerationActionKind.HIDE,
        statement_id,
        moderator=moderator,
        facts=facts,
        ground=ground,
        report=report,
    )


@moderation_app.command()
def restore(
    statement_id: StatementArg,
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
    report: ReportOpt = None,
) -> None:
    """Make a hidden statement public again. A legal removal is never restored."""
    _decide(
        ModerationActionKind.RESTORE,
        statement_id,
        moderator=moderator,
        facts=facts,
        ground=ground,
        report=report,
    )


@moderation_app.command("remove-legal")
def remove_legal(
    statement_id: StatementArg,
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
    report: ReportOpt = None,
) -> None:
    """Remove a statement for a legal reason: for good, and no import touches it again."""
    _decide(
        ModerationActionKind.REMOVE_LEGAL,
        statement_id,
        moderator=moderator,
        facts=facts,
        ground=ground,
        report=report,
    )


@moderation_app.command()
def reject(
    report_id: Annotated[UUID, typer.Argument(help="ID of the notice.")],
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
) -> None:
    """Close a notice without acting on its content, with the reasons of the rejection."""
    _run(
        lambda uow_factory: RejectReport(uow_factory).run(
            ReportId(report_id), facts=facts, ground=ground, moderator_handle=moderator
        )
    )
    typer.echo(f"Report {report_id} is closed (rejected)")
