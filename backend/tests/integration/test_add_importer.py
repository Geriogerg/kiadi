# SPDX-License-Identifier: AGPL-3.0-or-later
"""The importer's role: the maintainer gives it to a person's account, and takes it back (S37,
ADR-0037). Only an account with it uploads a file of entries on the site."""

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.application.importer_role import RoleChange, grant_importer, revoke_importer
from paroles.cli.main import app as cli
from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.errors import ConflictError, NotFoundError
from paroles.domain.ids import UserId, uuid7

pytestmark = pytest.mark.integration

HANDLE = "importatrice-exemple"
NOW = datetime(2026, 12, 22, tzinfo=UTC)


def a_person(**changes: Any) -> AppUser:
    values: dict[str, Any] = {
        "id": UserId(uuid7()),
        "kind": UserKind.HUMAN,
        "handle": HANDLE,
        "created_at": NOW,
    }
    return AppUser(**(values | changes))


async def stored(uow_factory: Any, account: AppUser) -> None:
    async with uow_factory() as uow:
        await uow.users.add(account)
        await uow.commit()


async def roles_and_events(
    session_factory: async_sessionmaker[AsyncSession], account: AppUser
) -> tuple[list[str], list[tuple[str, Any, dict[str, Any]]]]:
    async with session_factory() as session:
        roles = await session.scalar(
            text("SELECT roles FROM app_user WHERE id = :id"), {"id": account.id}
        )
        rows = await session.execute(
            text("SELECT action, target_id, details FROM audit_event ORDER BY id")
        )
    return list(roles or []), [(action, target, details) for action, target, details in rows]


async def test_the_role_is_given_once_and_taken_back(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    person = a_person()
    await stored(uow_factory, person)

    assert await grant_importer(uow_factory(), HANDLE) is RoleChange.GRANTED
    assert await grant_importer(uow_factory(), HANDLE) is RoleChange.UNCHANGED
    granted = await roles_and_events(session_factory, person)
    assert await revoke_importer(uow_factory(), HANDLE) is RoleChange.REVOKED
    assert await revoke_importer(uow_factory(), HANDLE) is RoleChange.UNCHANGED

    assert granted[0] == ["importer"]
    roles, events = await roles_and_events(session_factory, person)
    assert roles == []
    # The role only: never the handle (ADR-0032).
    assert events == [
        ("account.role_granted", person.id, {"role": "importer"}),
        ("account.role_revoked", person.id, {"role": "importer"}),
    ]


@pytest.mark.parametrize("account", ["unknown", "bot", "moderator", "deleted"])
async def test_the_role_is_only_a_persons_account(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession], account: str
) -> None:
    accounts = {
        "bot": a_person(kind=UserKind.BOT, handle="bot:exemple"),
        "moderator": a_person(kind=UserKind.ADMIN, handle="moderatrice", roles=("moderator",)),
        "deleted": a_person(deleted_at=NOW),
    }
    handle = "personne-inconnue"
    if account in accounts:
        handle = accounts[account].handle
        await stored(uow_factory, accounts[account])

    refused = NotFoundError if account == "unknown" else ConflictError
    with pytest.raises(refused) as raised:
        await grant_importer(uow_factory(), handle)
    with pytest.raises(refused):
        await revoke_importer(uow_factory(), handle)

    assert handle not in str(raised.value)
    async with session_factory() as session:
        assert await session.scalar(text("SELECT count(*) FROM audit_event")) == 0
        roles = await session.scalars(text("SELECT roles FROM app_user"))
        assert all("importer" not in found for found in roles)


def test_the_maintainer_gives_and_takes_back_the_role_from_the_command_line(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO app_user (kind, handle) VALUES ('human', :person), ('bot', :bot)"),
            {"person": HANDLE, "bot": "bot:exemple"},
        )
    runner = CliRunner()

    def roles() -> list[str]:
        with engine.connect() as connection:
            found = connection.execute(
                text("SELECT roles FROM app_user WHERE handle = :handle"), {"handle": HANDLE}
            ).scalar_one()
        return list(found)

    added = runner.invoke(cli, ["admin", "add-importer", HANDLE])
    again = runner.invoke(cli, ["admin", "add-importer", HANDLE])
    granted = roles()
    removed = runner.invoke(cli, ["admin", "remove-importer", HANDLE])
    bot = runner.invoke(cli, ["admin", "add-importer", "bot:exemple"])

    assert added.exit_code == 0, added.output
    assert "/importer" in added.output
    assert again.exit_code == 0, again.output
    assert "Nothing to do" in again.output
    assert granted == ["importer"]
    assert removed.exit_code == 0, removed.output
    assert "no longer" in removed.output
    assert (bot.exit_code, bot.output.startswith("Refused:")) == (1, True)
    assert roles() == []
