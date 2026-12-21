# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operations commands (`paroles ops ...`)."""

import asyncio
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any

import structlog
import typer

from paroles.adapters.crypto import settings_cipher
from paroles.adapters.db.retention import (
    PurgeCounts,
    SnapshotRows,
    purge_expired,
    purge_snapshot_rows,
)
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.mail.build import build_mailer
from paroles.adapters.snapshot_files import FilePurge, FileSnapshotStore
from paroles.application.budget_alert import AlertOnBudget, BudgetAlert
from paroles.application.rotate_pii_key import KeyRotation, RotatePiiKey
from paroles.domain.errors import (
    ConfigurationError,
    DomainError,
    InvariantViolationError,
    MailError,
)
from paroles.domain.stance import LlmDayCost, month_span
from paroles.logging import configure_logging
from paroles.ports.mail import Mail
from paroles.ports.repositories import UnitOfWork
from paroles.settings import get_settings

ops_app = typer.Typer(no_args_is_help=True, help="Operations commands.")


# A copy no row refers to is removed once this old: a decision not committed yet keeps its own.
_COPY_GRACE = timedelta(days=1)


async def _purge(*, dry_run: bool) -> tuple[PurgeCounts, SnapshotRows, FilePurge]:
    settings = get_settings()
    now = datetime.now(UTC)
    engine = create_engine(settings)
    try:
        async with create_session_factory(engine)() as session:
            counts = await purge_expired(session)
            rows = await purge_snapshot_rows(
                session, before=now - timedelta(days=settings.snapshot_retention_days)
            )
            if dry_run:
                await session.rollback()
            else:
                await session.commit()
    finally:
        await engine.dispose()
    # Once the rows are committed: a file whose row is gone is never left referred to.
    files = FileSnapshotStore(settings.snapshot_dir).purge(
        referenced=rows.referenced, before=now - _COPY_GRACE, dry_run=dry_run
    )
    return counts, rows, files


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
    publication, who sent a published reply (the reply stays); the sign-in links and the
    sessions of accounts the day after they expired or ended; withdrawn appeals, the closed ones
    of deleted accounts, and answered ones 3 years after their answer; the copies of checked pages
    (PAROLES_SNAPSHOT_DIR): the evidence of contributions closed unpublished, every copy past
    PAROLES_SNAPSHOT_RETENTION_DAYS (its archive marked expired), and the files nothing refers
    to, once a day old. Runs as the application role; run it daily."""
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        counts, rows, files = asyncio.run(_purge(dry_run=dry_run))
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
        login_links_deleted=counts.login_links_deleted,
        sessions_deleted=counts.sessions_deleted,
        appeals_deleted=counts.appeals_deleted,
        evidence_deleted=rows.evidence_deleted,
        archives_expired=rows.archives_expired,
        staged_copies_deleted=files.staged,
        kept_copies_deleted=files.kept,
    )
    typer.echo(
        f"{counts.searches_deleted} searches deleted, {counts.fingerprints_erased} fingerprints"
        f" erased, {counts.openings_deleted} stream openings deleted,"
        f" {counts.feedback_deleted} feedback deleted,"
        f" {counts.moderation_fingerprints_erased} fingerprints of reports and reply requests"
        f" erased, {counts.reports_deleted} closed reports deleted,"
        f" {counts.replies_deleted} refused reply requests deleted,"
        f" {counts.reply_requesters_erased} senders of published replies erased,"
        f" {counts.login_links_deleted} sign-in links deleted,"
        f" {counts.sessions_deleted} sessions deleted,"
        f" {rows.evidence_deleted} evidence records deleted,"
        f" {rows.archives_expired} page copies expired,"
        f" {files.staged} copies set aside deleted,"
        f" {files.kept} kept page copies deleted,"
        f" {counts.appeals_deleted} appeals deleted"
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


@ops_app.command("rotate-pii-key")
def rotate_pii_key(
    *,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Count what would be rewritten, and change nothing.")
    ] = False,
) -> None:
    """Rewrite under the current key (PAROLES_PII_KEY) every e-mail address a former key
    (PAROLES_PII_OLD_KEYS) encrypted. To change the key: generate a new one, move the present
    one to PAROLES_PII_OLD_KEYS, restart the server, run this, then empty PAROLES_PII_OLD_KEYS.
    Ends in error when an address is read by no key of the server: it is left as it is."""
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        cipher = settings_cipher(settings)
    except ConfigurationError as exc:
        typer.echo(f"Stopped: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if cipher is None:
        typer.echo(
            "Stopped: PAROLES_PII_KEY is not set: there is no key to rewrite under", err=True
        )
        raise typer.Exit(code=1)

    async def rotate(uow_factory: Callable[[], UnitOfWork]) -> KeyRotation:
        return await RotatePiiKey(uow_factory, cipher).run(dry_run=dry_run)

    done = _run(rotate)
    structlog.get_logger("paroles.ops").info(
        "pii_key_rotated",
        dry_run=dry_run,
        rewritten=done.rewritten,
        current=done.current,
        unreadable=done.unreadable,
    )
    verb = "to rewrite" if dry_run else "rewritten"
    typer.echo(
        f"{done.rewritten} addresses {verb} under the current key, {done.current} already"
        f" under it, {done.unreadable} unreadable"
        + (" (dry run: nothing changed)" if dry_run else ""),
        err=bool(done.unreadable),
    )
    if done.unreadable:
        raise typer.Exit(code=1)


class DailyStep(StrEnum):
    """The steps of the daily job of the server (deploy/daily.sh), in their order."""

    PURGE = "purge"
    ACKNOWLEDGE_PENDING = "acknowledge-pending"
    NOTIFY_PENDING = "notify-pending"
    BACKUP = "backup"
    BUDGET_ALERT = "budget-alert"


@ops_app.command("job-failed")
def job_failed(
    step: Annotated[DailyStep, typer.Argument(help="The step of the daily job that failed.")],
) -> None:
    """Mail the operator (PAROLES_ALERT_EMAIL) that a step of the daily job failed: its name and
    where to read what it wrote, nothing else. Needs no database: deploy/daily.sh runs it when
    the database is down too."""
    settings = get_settings()
    configure_logging(settings.log_level)
    to = settings.alert_email
    if to is None:
        typer.echo("Stopped: PAROLES_ALERT_EMAIL is not set: nobody to warn", err=True)
        raise typer.Exit(code=1)
    mail = Mail(
        to=to,
        subject=f"paroles: the daily job failed ({step.value})",
        body=(
            f"The step {step.value} of the daily job failed on "
            f"{datetime.now(UTC):%Y-%m-%d at %H:%M} UTC.\n\n"
            "What it wrote is in the journal of the server:\n"
            "  journalctl --unit paroles-daily.service --since today\n\n"
            "What to do: docs/ops/deploy.md.\n"
        ),
    )
    try:
        asyncio.run(build_mailer(settings).send(mail))
    except MailError as exc:
        typer.echo(f"Stopped: the warning was not sent: {exc}", err=True)
        raise typer.Exit(code=1) from None
    structlog.get_logger("paroles.ops").info("job_failure_reported", step=step.value)
    typer.echo(f"The operator was told that {step.value} failed")
