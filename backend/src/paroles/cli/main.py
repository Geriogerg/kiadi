# SPDX-License-Identifier: AGPL-3.0-or-later
"""Root Typer application (`paroles ...`)."""

import asyncio
import io
import sys
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from typing import Annotated

import typer

from paroles.adapters.crypto import settings_cipher
from paroles.adapters.db.roles import APP_ROLE, app_role_password, enable_app_role
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.accounts import DeleteAccount, Deletion
from paroles.application.add_moderator import (
    ModeratorChange,
    SealedAddress,
    add_moderator,
    seal_address,
)
from paroles.application.importer_role import RoleChange, grant_importer, revoke_importer
from paroles.application.seed import BotChange, add_bot, seed_bot_users
from paroles.cli.adapt import adapt_app
from paroles.cli.contributions import contributions_app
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
app.add_typer(contributions_app, name="contributions")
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


async def _add_bot(handle: str) -> BotChange:
    # As the application role, like the other accounts the maintainer creates.
    engine = create_engine(get_settings())
    try:
        uow = SqlUnitOfWork(create_session_factory(engine))
        return await add_bot(uow, handle, now=lambda: datetime.now(UTC))
    finally:
        await engine.dispose()


@admin_app.command("add-bot")
def add_bot_command(
    handle: Annotated[str, typer.Argument(help="bot:<source>, e.g. bot:exemple.")],
) -> None:
    """Create the import bot of a new source (S37b): `paroles import FILE --as bot:<source>`
    then imports that source's entries under it. Safe to run again."""
    try:
        change = asyncio.run(_add_bot(handle))
    except DomainError as exc:
        typer.echo(f"Refused: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if change is BotChange.UNCHANGED:
        typer.echo(f"Nothing to do: {handle} already exists.")
        return
    typer.echo(f"Created the bot account {handle}: import its source with --as {handle}.")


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


async def _add_moderator(handle: str, secret: str, address: SealedAddress) -> ModeratorChange:
    # As the application role: creating an account is ordinary work, not the owner's.
    engine = create_engine(get_settings())
    try:
        uow = SqlUnitOfWork(create_session_factory(engine))
        return await add_moderator(
            uow, handle, now=lambda: datetime.now(UTC), secret=secret, address=address
        )
    finally:
        await engine.dispose()


_SAID = {
    ModeratorChange.CREATED: "Created the moderator account {handle}: it signs in on the site"
    " (/connexion) with the address given.",
    ModeratorChange.ADDRESS_SET: "The moderator account {handle} now signs in on the site"
    " (/connexion) with the address given.",
    ModeratorChange.UNCHANGED: "Nothing to do: {handle} is already a moderator account with"
    " this address.",
}


@admin_app.command("add-moderator")
def add_moderator_command(
    handle: Annotated[str, typer.Argument(help="Handle of the account (a-z, 0-9, '_', '-').")],
) -> None:
    """Create a moderator account: the only kind `paroles moderation` and the moderation pages
    of the site take decisions from. Asks for the address it signs in with (never an argument:
    it would stay in the shell's history), stored encrypted.

    Safe to run again; gives an address to a moderator made without one. A handle taken by
    another kind of account, or an address of another account, is refused.
    """
    secret = _auth_secret()
    try:
        cipher = settings_cipher(get_settings())
    except ConfigurationError as exc:
        typer.echo(f"Refused: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if cipher is None:
        typer.echo(
            "Refused: PAROLES_PII_KEY is not set: the address a moderator signs in with is"
            " stored encrypted under it",
            err=True,
        )
        raise typer.Exit(code=1)
    email = typer.prompt("Address the moderator signs in with")
    try:
        change = asyncio.run(
            _add_moderator(handle, secret, seal_address(email, cipher=cipher, key=secret))
        )
    except DomainError as exc:
        typer.echo(f"Refused: {exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(_SAID[change].format(handle=handle))


async def _change_importer(handle: str, *, grant: bool) -> RoleChange:
    # As the application role, as a moderator's account is added.
    engine = create_engine(get_settings())
    try:
        uow = SqlUnitOfWork(create_session_factory(engine))
        return await (grant_importer if grant else revoke_importer)(uow, handle)
    finally:
        await engine.dispose()


_IMPORTER_SAID = {
    RoleChange.GRANTED: "{handle} may now upload files of entries on the site (/importer); a"
    " moderator accepts or refuses each file as a whole.",
    RoleChange.REVOKED: "{handle} may no longer upload files of entries; its batches stay as"
    " they are.",
}


def _importer_command(handle: str, *, grant: bool) -> None:
    try:
        change = asyncio.run(_change_importer(handle, grant=grant))
    except DomainError as exc:
        typer.echo(f"Refused: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if change is RoleChange.UNCHANGED:
        has = "already has" if grant else "does not have"
        typer.echo(f"Nothing to do: {handle} {has} the importer's role.")
        return
    typer.echo(_IMPORTER_SAID[change].format(handle=handle))


@admin_app.command("add-importer")
def add_importer_command(
    handle: Annotated[str, typer.Argument(help="Handle of a person's account.")],
) -> None:
    """Give the importer's role to a person's account: it may upload files of entries on the
    site (/importer), each accepted or refused as a whole by a moderator (S37, ADR-0037).

    Safe to run again. Refused for a bot, an administrator or a deleted account.
    """
    _importer_command(handle, grant=True)


@admin_app.command("remove-importer")
def remove_importer_command(
    handle: Annotated[str, typer.Argument(help="Handle of a person's account.")],
) -> None:
    """Take the importer's role back: the account may no longer upload files of entries. Its
    batches stay as they are (a moderator withdraws an accepted one).
    """
    _importer_command(handle, grant=False)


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
