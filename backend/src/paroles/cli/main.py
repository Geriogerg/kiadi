# SPDX-License-Identifier: AGPL-3.0-or-later
"""Root Typer application (`paroles ...`)."""

import asyncio
import io
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from typing import Annotated

import structlog
import typer

from paroles.adapters.db.roles import APP_ROLE, app_role_password, enable_app_role
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.accounts import DeleteAccount, Deletion
from paroles.application.add_moderator import add_moderator
from paroles.application.seed import seed_bot_users
from paroles.cli.adapt import adapt_app
from paroles.cli.data import data_app, export_entries, import_entries, segment_statements
from paroles.cli.eval import eval_app
from paroles.cli.index import index_app, search_passages
from paroles.cli.moderation import moderation_app
from paroles.cli.ops import ops_app
from paroles.cli.registry import registry_app
from paroles.cli.topics import topics_app
from paroles.domain.errors import ConfigurationError, DomainError
from paroles.logging import configure_logging
from paroles.settings import get_settings

app = typer.Typer(no_args_is_help=True, add_completion=False)
admin_app = typer.Typer(no_args_is_help=True, help="Administration commands.")
app.add_typer(admin_app, name="admin")
app.add_typer(registry_app, name="registry")
app.add_typer(data_app, name="data")
app.add_typer(adapt_app, name="adapt")
app.add_typer(index_app, name="index")
app.add_typer(eval_app, name="eval")
app.add_typer(ops_app, name="ops")
app.add_typer(topics_app, name="topics")
app.add_typer(moderation_app, name="moderation")
app.command("import")(import_entries)
app.command("export")(export_entries)
app.command("segment")(segment_statements)
app.command("search")(search_passages)


@app.callback()
def main() -> None:
    """Maintainer command-line interface for paroles."""
    # Names carry accents: always write UTF-8, whatever the locale of the terminal or the pipe.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


@app.command()
def version() -> None:
    """Print the installed paroles version."""
    typer.echo(package_version("paroles"))


@app.command("worker-placeholder")
def worker_placeholder(
    interval: Annotated[float, typer.Option(min=0, help="Seconds between two log lines.")] = 30.0,
    max_ticks: Annotated[
        int | None, typer.Option(min=1, hidden=True, help="Stop after N lines (tests).")
    ] = None,
) -> None:
    """Stand in for the task worker until the queue exists: log "worker alive" periodically."""
    configure_logging(get_settings().log_level)
    logger = structlog.get_logger("paroles.worker")
    ticks = 0
    try:
        while max_ticks is None or ticks < max_ticks:
            logger.info("worker alive")
            ticks += 1
            time.sleep(interval)
    except KeyboardInterrupt:
        logger.info("worker stopped")


async def _seed() -> list[str]:
    # The seed runs as the database owner, like the migrations.
    engine = create_engine(get_settings(), privileged=True)
    try:
        uow = SqlUnitOfWork(create_session_factory(engine))
        return await seed_bot_users(uow, now=lambda: datetime.now(UTC))
    finally:
        await engine.dispose()


@admin_app.command()
def seed() -> None:
    """Create the import bot accounts if they are missing. Safe to run again."""
    try:
        created = asyncio.run(_seed())
    except ConfigurationError as exc:
        typer.echo(f"Nothing was seeded: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if created:
        typer.echo(f"Created: {', '.join(created)}")
    else:
        typer.echo("Nothing to do: all bot accounts already exist.")


_REFUSED_WITHOUT_THE_SETTING = (
    "PAROLES_AUTH_SECRET is not set: the handles of deleted accounts are kept under a key drawn "
    "from it (ADR-0034)"
)


def _auth_secret() -> str:
    secret = get_settings().auth_secret
    if secret is None:
        typer.echo(f"Refused: {_REFUSED_WITHOUT_THE_SETTING}", err=True)
        raise typer.Exit(code=1)
    return secret.get_secret_value()


async def _add_moderator(handle: str, secret: str) -> bool:
    # As the application role: creating an account is ordinary work, not the owner's.
    engine = create_engine(get_settings())
    try:
        uow = SqlUnitOfWork(create_session_factory(engine))
        return await add_moderator(uow, handle, now=lambda: datetime.now(UTC), secret=secret)
    finally:
        await engine.dispose()


@admin_app.command("add-moderator")
def add_moderator_command(
    handle: Annotated[str, typer.Argument(help="Handle of the account (a-z, 0-9, '_', '-').")],
) -> None:
    """Create a moderator account: the only kind `paroles moderation` takes decisions from.

    Safe to run again. A handle taken by another kind of account is refused.
    """
    secret = _auth_secret()
    try:
        created = asyncio.run(_add_moderator(handle, secret))
    except DomainError as exc:
        typer.echo(f"Refused: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if created:
        typer.echo(f"Created the moderator account {handle}.")
    else:
        typer.echo(f"Nothing to do: {handle} is already a moderator account.")


async def _delete_account(account: str, operator: str, secret: str) -> Deletion:
    # As the application role, as the deletion an account asks for itself.
    engine = create_engine(get_settings())
    try:
        deletion = DeleteAccount(
            lambda: SqlUnitOfWork(create_session_factory(engine)), secret=secret
        )
        return await deletion.by_operator(account, operator=operator)
    finally:
        await engine.dispose()


@admin_app.command("delete-account")
def delete_account_command(
    account: Annotated[str, typer.Argument(help="Handle or id of the account.")],
    operator: Annotated[str, typer.Option("--as", help="Handle of the moderator who deletes it.")],
) -> None:
    """Delete an account (an anonymization, ADR-0032): for a request received by mail, and to
    replay a deletion after a backup is restored (docs/ops/restore.md).

    Safe to run again. The account is named by its id only in what is printed.
    """
    # Its line `account_deleted` is what a restore replays: JSON, as the API writes it.
    configure_logging(get_settings().log_level)
    secret = _auth_secret()
    try:
        deletion = asyncio.run(_delete_account(account, operator, secret))
    except DomainError as exc:
        typer.echo(f"Refused: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if deletion.done:
        typer.echo(f"Deleted the account {deletion.account_id}.")
    else:
        typer.echo(f"Nothing to do: the account {deletion.account_id} is already deleted.")


async def _enable_app_role(password: str) -> None:
    engine = create_engine(get_settings(), privileged=True)
    try:
        await enable_app_role(engine, password)
    finally:
        await engine.dispose()


@admin_app.command("enable-app-role")
def enable_app_role_command() -> None:
    """Let the restricted role log in with the password of PAROLES_APP_DATABASE_URL.

    Runs as the database owner, after the migrations. Safe to run again (it sets the same
    password). The password is never printed.
    """
    app_url = get_settings().app_database_url
    try:
        if app_url is None:
            raise ConfigurationError(  # noqa: TRY301 (one place reports every case)
                "PAROLES_APP_DATABASE_URL is not set: add it to .env (see .env.example)"
            )
        asyncio.run(_enable_app_role(app_role_password(app_url.get_secret_value())))
    except ConfigurationError as exc:
        typer.echo(f"The role {APP_ROLE} was not enabled: {exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"The role {APP_ROLE} can log in with the password of PAROLES_APP_DATABASE_URL.")
