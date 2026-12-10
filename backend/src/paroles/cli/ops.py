# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operations commands (`paroles ops ...`)."""

import asyncio
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Annotated, Any

import structlog
import typer

from paroles.adapters.db.retention import PurgeCounts, purge_expired
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.mail.build import build_mailer
from paroles.application.budget_alert import AlertOnBudget, BudgetAlert
from paroles.domain.errors import ConfigurationError, DomainError, InvariantViolationError
from paroles.domain.stance import LlmDayCost, month_span
from paroles.logging import configure_logging
from paroles.ports.repositories import UnitOfWork
from paroles.settings import get_settings

ops_app = typer.Typer(no_args_is_help=True, help="Operations commands.")


async def _purge(*, dry_run: bool) -> PurgeCounts:
    engine = create_engine(get_settings())
    try:
        async with create_session_factory(engine)() as session:
            counts = await purge_expired(session)
            if dry_run:
                await session.rollback()
            else:
                await session.commit()
        return counts
    finally:
        await engine.dispose()


@ops_app.command()
def purge(
    *,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Count what would go, and change nothing.")
    ] = False,
) -> None:
    """Apply the retention periods (docs/legal/retention.md): client fingerprints after 30 days
    (of searches, reports and reply requests), searches, their summaries and the feedback on
    stance labels after 12 months, closed reports 3 years after their decision (the decision
    stays), refused reply requests 3 years after their decision and, as long after its
    publication, who sent a published reply (the reply stays). Runs as the application role;
    run it daily."""
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        counts = asyncio.run(_purge(dry_run=dry_run))
    except ConfigurationError as exc:
        typer.echo(f"Stopped: {exc}", err=True)
        raise typer.Exit(code=1) from None
    structlog.get_logger("paroles.ops").info(
        "retention_purged",
        dry_run=dry_run,
        searches_deleted=counts.searches_deleted,
        fingerprints_erased=counts.fingerprints_erased,
        openings_deleted=counts.openings_deleted,
        feedback_deleted=counts.feedback_deleted,
        moderation_fingerprints_erased=counts.moderation_fingerprints_erased,
        reports_deleted=counts.reports_deleted,
        replies_deleted=counts.replies_deleted,
        reply_requesters_erased=counts.reply_requesters_erased,
    )
    typer.echo(
        f"{counts.searches_deleted} searches deleted, {counts.fingerprints_erased} fingerprints"
        f" erased, {counts.openings_deleted} stream openings deleted,"
        f" {counts.feedback_deleted} feedback deleted,"
        f" {counts.moderation_fingerprints_erased} fingerprints of reports and reply requests"
        f" erased, {counts.reports_deleted} closed reports deleted,"
        f" {counts.replies_deleted} refused reply requests deleted,"
        f" {counts.reply_requesters_erased} senders of published replies erased"
        + (" (dry run: nothing changed)" if dry_run else "")
    )


def _run[T](work: Callable[[Callable[[], UnitOfWork]], Coroutine[Any, Any, T]]) -> T:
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
        typer.echo(f"Stopped: {exc}", err=True)
        raise typer.Exit(code=1) from None


def _month(written: str | None) -> str:
    """The month asked for, or the current UTC month."""
    month = written or f"{datetime.now(UTC):%Y-%m}"
    try:
        month_span(month)
    except InvariantViolationError as exc:
        raise typer.BadParameter(str(exc)) from None
    return month


def _cost_line(cost: LlmDayCost) -> str:
    return (
        f"{cost.day}  {cost.purpose.value:<7}  {cost.model}  {cost.calls} calls"
        f"  {cost.input_tokens} tokens in  {cost.output_tokens} tokens out"
        f"  {cost.cost_eur:.4f} €"
    )


@ops_app.command()
def costs(
    *,
    month: Annotated[
        str | None,
        typer.Option("--month", help="The month to show, as YYYY-MM (default: this month)."),
    ] = None,
) -> None:
    """What the LLM cost in a month, from the ledger of paid calls (llm_usage): one line per
    UTC day, purpose and model, then the total and its share of the monthly budget."""
    settings = get_settings()
    shown = _month(month)

    async def read(uow_factory: Callable[[], UnitOfWork]) -> list[LlmDayCost]:
        async with uow_factory() as uow:
            return await uow.llm_usage.by_day(*month_span(shown))

    found = _run(read)
    if not found:
        typer.echo(f"No paid call in {shown}.")
        return
    typer.echo(f"LLM costs of {shown} (UTC days)")
    for cost in found:
        typer.echo(_cost_line(cost))
    total, calls = sum(cost.cost_eur for cost in found), sum(cost.calls for cost in found)
    budget = settings.llm_monthly_budget_eur
    share = f"{total / budget:.1%}".replace("%", " %") if budget else "no"
    typer.echo(
        f"Total: {total:.4f} € in {calls} calls, {share} of the monthly budget ({budget:.2f} €)"
    )


@ops_app.command("budget-alert")
def budget_alert() -> None:
    """Mail the operator (PAROLES_ALERT_EMAIL) once the month's LLM spending reaches 80 % of
    the budget; once a month. Run it daily. Ends in error when the message could not leave:
    the next run sends it."""
    settings = get_settings()
    configure_logging(settings.log_level)
    to = settings.alert_email
    if to is None:
        typer.echo("Stopped: PAROLES_ALERT_EMAIL is not set: nobody to warn", err=True)
        raise typer.Exit(code=1)

    async def alert(uow_factory: Callable[[], UnitOfWork]) -> BudgetAlert:
        return await AlertOnBudget(
            uow_factory,
            build_mailer(settings),
            to=to,
            monthly_budget_eur=settings.llm_monthly_budget_eur,
        ).run()

    found = _run(alert)
    spending = f"{found.spent_eur:.2f} of {found.budget_eur:.2f} €"
    structlog.get_logger("paroles.ops").info(
        "llm_budget_checked",
        status=found.status,
        month=found.month,
        spent_eur=round(found.spent_eur, 4),
        budget_eur=found.budget_eur,
    )
    if found.status == "sent":
        typer.echo(
            f"Alert sent: {found.share * 100:.0f} % of the LLM budget of {found.month} ({spending})"
        )
    elif found.status == "already_sent":
        typer.echo(f"Alert already sent for {found.month} ({spending})")
    else:
        typer.echo(f"Under the alert threshold in {found.month} ({spending})")
