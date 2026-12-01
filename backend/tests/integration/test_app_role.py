# SPDX-License-Identifier: AGPL-3.0-or-later
"""The application role can add to the history and the audit log, never rewrite them."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from typer.testing import CliRunner

from paroles.adapters.db.models import Base
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.seed import BOT_HANDLES, seed_bot_users
from paroles.cli.main import app as cli
from paroles.domain.entities import Person, PersonAffiliation
from paroles.domain.enums import DataLayer, PersonKind
from paroles.domain.ids import uuid7
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

APP_ROLE = "paroles_app"
APP_PASSWORD = "test-only-not-a-secret"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def app_engine(engine: Engine, migrated_url: str) -> Iterator[Engine]:
    """Engine connected as ``paroles_app``, with one user and one revision already stored."""
    with engine.begin() as connection:
        # An operator enables the role once; the migration creates it without login.
        connection.execute(text(f"ALTER ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}'"))
        user_id = connection.execute(
            text("INSERT INTO app_user (kind, handle) VALUES ('human', 'exemple_42') RETURNING id")
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO revision (entity_type, entity_id, revision, data, author_id, reason) "
                "VALUES ('person', uuidv7(), 1, '{}', :author, 'initial')"
            ),
            {"author": user_id},
        )
        connection.execute(text("INSERT INTO audit_event (action) VALUES ('test.event')"))
    app_url = make_url(migrated_url).set(username=APP_ROLE, password=APP_PASSWORD)
    app_engine = create_engine(app_url)
    yield app_engine
    app_engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE revision SET reason = 'rewritten'",
        "DELETE FROM revision",
        "TRUNCATE revision",
        "UPDATE audit_event SET action = 'rewritten'",
        "DELETE FROM audit_event",
        "TRUNCATE audit_event",
        "UPDATE alembic_version SET version_num = '0000'",
        "DELETE FROM person",
        "DROP TABLE claim_query",
        "CREATE TABLE intruder (id int)",
    ],
)
def test_app_role_cannot(app_engine: Engine, statement: str) -> None:
    with (
        pytest.raises(ProgrammingError, match=r"permission denied|must be owner"),
        app_engine.begin() as connection,
    ):
        connection.execute(text(statement))


def test_app_role_can_append_to_history_and_audit(app_engine: Engine) -> None:
    with app_engine.begin() as connection:
        author = connection.execute(text("SELECT id FROM app_user")).scalar_one()
        connection.execute(
            text(
                "INSERT INTO revision (entity_type, entity_id, revision, data, author_id, reason) "
                "VALUES ('person', uuidv7(), 1, '{}', :author, 'added by the app')"
            ),
            {"author": author},
        )
        connection.execute(text("INSERT INTO audit_event (action) VALUES ('app.event')"))
        assert connection.execute(text("SELECT count(*) FROM revision")).scalar_one() == 2
        assert connection.execute(text("SELECT count(*) FROM audit_event")).scalar_one() == 2


def test_app_role_can_do_its_ordinary_work(app_engine: Engine) -> None:
    with app_engine.begin() as connection:
        connection.execute(text("UPDATE app_user SET public_profile = false"))
        person_id = connection.execute(
            text(
                "INSERT INTO person (display_name, kind, layer, wikidata_qid) "
                "VALUES ('Personne Exemple', 'other', 'curated', 'Q1234567') RETURNING id"
            )
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO claim_query "
                "(person_id, hypothesis_raw, hypothesis_norm, hypothesis_hash) "
                "VALUES (:person, 'h', 'h', 'hash')"
            ),
            {"person": person_id},
        )
        # Planned purge of search logs: the one kind of deletion the application performs.
        assert connection.execute(text("DELETE FROM claim_query")).rowcount == 1
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def test_app_role_has_privileges_on_every_table(engine: Engine) -> None:
    """A later migration that adds a table must also grant the application role."""
    with engine.connect() as connection:
        missing = [
            table
            for table in Base.metadata.tables
            if not connection.execute(
                text("SELECT has_table_privilege(:role, :table, 'SELECT, INSERT')"),
                {"role": APP_ROLE, "table": table},
            ).scalar_one()
        ]

    assert missing == []


def test_cli_seed_is_idempotent(
    engine: Engine, migrated_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.delenv("PAROLES_APP_DATABASE_URL", raising=False)
    runner = CliRunner()

    first = runner.invoke(cli, ["admin", "seed"])
    second = runner.invoke(cli, ["admin", "seed"])

    assert first.exit_code == 0, first.output
    assert "bot:vie-publique" in first.output
    assert second.exit_code == 0, second.output
    assert "Nothing to do" in second.output
    with engine.connect() as connection:
        handles = connection.execute(text("SELECT handle FROM app_user ORDER BY handle")).scalars()
        assert list(handles) == sorted(BOT_HANDLES)


def test_fixture_really_connects_as_the_application_role(app_engine: Engine) -> None:
    with app_engine.connect() as connection:
        assert connection.execute(text("SELECT current_user")).scalar_one() == APP_ROLE


def test_app_role_privileges_are_exactly_the_intended_ones(engine: Engine) -> None:
    """Fails if a migration grants the application role more (or less) than intended."""
    ordinary = {"SELECT", "INSERT", "UPDATE"}
    expected = dict.fromkeys(Base.metadata.tables, ordinary)
    expected |= {key: {"SELECT", "INSERT"} for key in ("revision", "audit_event")}
    expected |= dict.fromkeys(("claim_query", "pipeline_step"), ordinary | {"DELETE"})
    # A projection of the person's current revision, replaced when the affiliations change.
    expected["person_affiliation"] = ordinary | {"DELETE"}
    expected["alembic_version"] = {"SELECT"}

    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = :role AND table_schema = 'public'"
            ),
            {"role": APP_ROLE},
        ).all()
    actual: dict[str, set[str]] = {}
    for table, privilege in rows:
        actual.setdefault(table, set()).add(privilege)

    assert actual == expected


async def test_repositories_work_as_the_application_role(
    app_engine: Engine, engine: Engine
) -> None:
    """The real write paths (row lock, revision, audit, seed) need no more than the role has."""
    async_engine = create_async_engine(app_engine.url)
    factory = async_sessionmaker(async_engine, expire_on_commit=False)
    try:
        assert await seed_bot_users(SqlUnitOfWork(factory), now=lambda: NOW) == list(BOT_HANDLES)
        async with SqlUnitOfWork(factory) as uow:
            bot = await uow.users.get_by_handle("bot:an")
            assert bot is not None
            context = ChangeContext(author_id=bot.id, reason="registry sync")
            person = Person(
                id=uuid7(),
                display_name="Personne Exemple",
                kind=PersonKind.POLITICIAN,
                layer=DataLayer.CURATED,
                wikidata_qid="Q7654321",
                affiliations=(PersonAffiliation(org_label="Parti Exemple", role="member"),),
            )
            await uow.persons.add(person, context)
            # Replacing the affiliations deletes rows of person_affiliation (migration 0004).
            renamed = replace(
                person,
                display_name="Personne Renommée",
                affiliations=(PersonAffiliation(org_label="Autre Parti", role="member"),),
            )
            await uow.persons.update(renamed, context)
            await uow.audit.record("person.renamed", actor_id=bot.id, target_id=person.id)
            await uow.commit()
    finally:
        await async_engine.dispose()

    with engine.connect() as connection:
        numbers = connection.execute(
            text("SELECT revision FROM revision WHERE entity_id = :id ORDER BY revision"),
            {"id": person.id},
        ).scalars()
        assert list(numbers) == [1, 2]
        labels = connection.execute(text("SELECT org_label FROM person_affiliation")).scalars()
        assert list(labels) == ["Autre Parti"]
