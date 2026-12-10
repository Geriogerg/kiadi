# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operations commands (`paroles ops ...`)."""

import asyncio
from typing import Annotated

import structlog
import typer

from paroles.adapters.db.retention import PurgeCounts, purge_expired
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.domain.errors import ConfigurationError
from paroles.logging import configure_logging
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
