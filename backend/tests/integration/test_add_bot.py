# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bot account of a new source (S37b, route A of ADR-0031): the maintainer creates it once,
then imports that source's entries under it (`paroles import FILE --as bot:<source>`)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.application.seed import BotChange, add_bot
from paroles.cli.main import app as cli

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 23, tzinfo=UTC)


def _accounts(engine: Engine, handle: str) -> list[tuple[str, str]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT handle, kind FROM app_user WHERE handle = :handle"), {"handle": handle}
        )
        return [(row.handle, row.kind) for row in rows]


def _created_events(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT details FROM audit_event WHERE action = 'app_user.created' ORDER BY id")
        )
        return [row.details for row in rows]


@pytest.fixture
def as_maintainer(migrated_url: str, app_url: str, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    return CliRunner()


async def test_add_bot_creates_a_bot_account_with_its_audit_event(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession], engine: Engine
) -> None:
    change = await add_bot(uow_factory(), "bot:exemple", now=lambda: NOW)

    assert change is BotChange.CREATED
    assert _accounts(engine, "bot:exemple") == [("bot:exemple", "bot")]
    # A bot's handle names a source, never a person: the event may carry it, as the seed's do.
    assert _created_events(engine) == [{"handle": "bot:exemple", "kind": "bot", "origin": "admin"}]


@pytest.mark.parametrize("handle", ["exemple", "bot:", "bot:Exemple!"])
def test_add_bot_refuses_a_handle_without_the_bot_prefix(
    as_maintainer: CliRunner, engine: Engine, handle: str
) -> None:
    result = as_maintainer.invoke(cli, ["admin", "add-bot", handle])

    assert result.exit_code == 1, result.output
    assert "Refused:" in result.output
    assert _accounts(engine, handle) == []
    assert _created_events(engine) == []


def test_add_bot_twice_changes_nothing(as_maintainer: CliRunner, engine: Engine) -> None:
    first = as_maintainer.invoke(cli, ["admin", "add-bot", "bot:exemple"])
    second = as_maintainer.invoke(cli, ["admin", "add-bot", "bot:exemple"])

    assert first.exit_code == 0, first.output
    assert "Created the bot account bot:exemple" in first.output
    assert second.exit_code == 0, second.output
    assert "Nothing to do: bot:exemple already exists." in second.output
    assert _accounts(engine, "bot:exemple") == [("bot:exemple", "bot")]
    assert len(_created_events(engine)) == 1
