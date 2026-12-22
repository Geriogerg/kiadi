# SPDX-License-Identifier: AGPL-3.0-or-later
"""The application role can add to the history and the audit log, never rewrite them."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer
from typer.testing import CliRunner, Result

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.models import Base
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.seed import BOT_HANDLES, seed_bot_users
from paroles.cli.main import app as cli
from paroles.domain.accounts import email_lookup_hash
from paroles.domain.entities import Person, PersonAffiliation
from paroles.domain.enums import DataLayer, PersonKind
from paroles.domain.ids import uuid7
from paroles.ports.repositories import ChangeContext

from .conftest import APP_ROLE, AUTH_SECRET, PII_KEY, as_app_role, create_app_role

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
# What a new cut, a revised statement and the vector index change on a passage (migration 0018).
PASSAGE_UPDATES = {
    "ordinal",
    "language",
    "char_start",
    "char_end",
    "start_ms",
    "end_ms",
    "spoken_at",
    "prev_passage_id",
    "next_passage_id",
    "segmenter_version",
    "embedding",
    "embedding_model",
    "topics_examined_by",  # the method that last examined the passage for themes (0021)
}
# All that changes on a decision of a moderator once written (migration 0023).
MODERATION_ACTION_UPDATES = {"notified_at"}
# A link is used once: its use is dated and a sign-up forgets the address and the handle, which
# the account now holds (S19).
LOGIN_LINK_UPDATES = {"used_at", "email_encrypted", "handle"}
SESSION_UPDATES = {"revoked_at"}
# What a contributor sent stays as it was sent: only its status and its decision change (S20,
# migration 0033).
CONTRIBUTION_UPDATES = {"status", "decided_at", "decision_reason"}
# An appeal keeps its words; only its answer closes it (S25c, migration 0039).
APPEAL_UPDATES = {"status", "decided_at", "outcome_id"}


@pytest.fixture
def app_engine(engine: Engine) -> Engine:
    """The engine of the application role, with one user and one revision already stored."""
    with engine.begin() as connection:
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
    return engine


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
        "UPDATE llm_usage SET cost_eur = 0",
        "DELETE FROM llm_usage",
        "DELETE FROM person",
        "DROP TABLE claim_query",
        "CREATE TABLE intruder (id int)",
        # S21 (ADR-0034): a check is written once; a retired handle is never given back.
        "UPDATE verification_check SET result = 'pass'",
        "DELETE FROM verification_check",
        "UPDATE retired_handle SET fingerprint = fingerprint",
        "DELETE FROM retired_handle",
        # The evidence a contribution is held for review on is kept as it was read (0035).
        "UPDATE contribution_evidence SET sha256 = sha256",
        "UPDATE contribution_evidence SET captured_at = now()",
        # S25c (0039): an appeal keeps the words it was sent with, and is never deleted by the
        # application; a review of a feedback is written once.
        "UPDATE appeal SET explanation = 'Autre chose.'",
        "UPDATE appeal SET decision_id = decision_id",
        "DELETE FROM appeal",
        "UPDATE stance_feedback_review SET outcome = 'kept'",
        "DELETE FROM stance_feedback_review",
        # S37 (0040): a batch's sample is drawn once and never changed.
        "UPDATE batch_sample SET seed = seed",
        "UPDATE batch_sample SET lines = lines",
        "DELETE FROM batch_sample",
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
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


# R15: a passage is an exact slice of its statement's text; only what a new cut or a vector
# changes may be updated (column privileges).
def test_the_app_role_cannot_rewrite_a_passage_text(engine: Engine) -> None:
    for column in ("text", "statement_id", "person_id", "visibility"):
        with engine.begin() as connection, pytest.raises(ProgrammingError, match="permission"):
            connection.execute(text(f"UPDATE passage SET {column} = {column}"))  # noqa: S608 (constants)
    with engine.begin() as connection:
        connection.execute(text("UPDATE passage SET embedding = NULL, embedding_model = NULL"))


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
    # The seed is one of the few commands that run as the owner: it needs no application URL.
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


# S15-B14, S25-a16: a moderator is added from the command line, with the address it signs in
# with (asked, never an argument: it would stay in the shell's history), stored as a sign-up
# stores one: encrypted, and found by its keyed hash. Neither the address nor the handle is
# printed back or audited.
def test_cli_adds_a_moderator_with_an_address_asked_not_given(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    # As the application role: the owner's address leads nowhere here.
    commands_use_test_database.setenv(
        "PAROLES_DATABASE_URL", "postgresql+psycopg://owner:unused@127.0.0.1:1/nowhere"
    )
    commands_use_test_database.setenv("PAROLES_PII_KEY", PII_KEY)
    address = "moderatrice@example.org"
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO app_user (kind, handle, email_hash, email_encrypted)"
                " VALUES ('human', 'lectrice', :hash, :stored)"
            ),
            {
                "hash": email_lookup_hash("lectrice@example.org", key=AUTH_SECRET),
                "stored": b"not-read-here",
            },
        )
    runner = CliRunner()

    def stored() -> tuple[list[Any], list[Any]]:
        with engine.connect() as connection:
            users = connection.execute(
                # By handle: one account is dated by the database, the other by the command.
                text(
                    "SELECT id, handle, kind, roles, deleted_at, email_hash, email_encrypted"
                    " FROM app_user ORDER BY handle"
                )
            ).all()
            events = connection.execute(
                text("SELECT action, actor_id, target_type, target_id, details FROM audit_event")
            ).all()
        return list(users), list(events)

    def add(handle: str, typed: str = f"  {address}\n") -> Result:
        return runner.invoke(cli, ["admin", "add-moderator", handle], input=typed)

    first = add("moderatrice-exemple")
    created = stored()
    second = add("moderatrice-exemple")

    assert first.exit_code == 0, first.output
    assert "moderatrice-exemple" in first.output
    [_, account], [event] = created
    assert (account.handle, account.kind, account.roles, account.deleted_at) == (
        "moderatrice-exemple",
        "admin",
        ["moderator"],
        None,
    )
    assert account.email_hash == email_lookup_hash(address, key=AUTH_SECRET)
    assert FernetCipher(PII_KEY).decrypt(account.email_encrypted) == address
    assert (event.action, event.actor_id) == ("app_user.created", None)
    assert (event.target_type, event.target_id) == ("app_user", account.id)
    # Never the handle (ADR-0032): an account's deletion must not leave it behind.
    assert event.details == {
        "kind": "admin",
        "roles": ["moderator"],
        "origin": "add-moderator",
    }
    # Run again with the same address, it changes nothing.
    assert second.exit_code == 0, second.output
    assert "Nothing to do" in second.output
    assert stored() == created
    for answer in (first, second):
        assert answer.output.count(address) <= 1  # the echo of what was typed, never more

    # A handle that is taken by another kind of account, or that is not a handle; an address
    # that is not one, that is another account's, or another than the moderator's: refused,
    # in one line that never holds the address.
    for handle, typed in (
        ("lectrice", f"{address}\n"),
        ("bot:moderation", f"{address}\n"),
        ("Avec Espace", f"{address}\n"),
        ("autre-moderatrice", "pas-une-adresse\n"),
        ("autre-moderatrice", "lectrice@example.org\n"),
        ("moderatrice-exemple", "autre@example.org\n"),
    ):
        refused = add(handle, typed)
        assert refused.exit_code == 1, refused.output
        assert len(refused.stderr.splitlines()) == 1
        assert "@" not in refused.stderr
    assert stored() == created


def test_cli_gives_an_address_to_a_moderator_made_without_one(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    commands_use_test_database.setenv("PAROLES_PII_KEY", PII_KEY)
    with engine.begin() as connection:
        # As S15 made a moderator: no address, so no way to sign in.
        connection.execute(
            text(
                "INSERT INTO app_user (kind, handle, roles)"
                " VALUES ('admin', 'moderateur-ancien', ARRAY['moderator'])"
            )
        )

    given = CliRunner().invoke(
        cli, ["admin", "add-moderator", "moderateur-ancien"], input="ancien@example.org\n"
    )

    assert given.exit_code == 0, given.output
    assert "moderateur-ancien" in given.output
    with engine.connect() as connection:
        account = connection.execute(
            text("SELECT id, email_hash, email_encrypted FROM app_user")
        ).one()
        [event] = connection.execute(
            text("SELECT action, target_id, details FROM audit_event")
        ).all()
    assert account.email_hash == email_lookup_hash("ancien@example.org", key=AUTH_SECRET)
    assert FernetCipher(PII_KEY).decrypt(account.email_encrypted) == "ancien@example.org"
    assert (event.action, event.target_id) == ("app_user.address_set", account.id)
    assert event.details == {"origin": "add-moderator"}


def test_cli_refuses_a_moderator_without_the_key_of_the_addresses(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    commands_use_test_database.delenv("PAROLES_PII_KEY", raising=False)

    refused = CliRunner().invoke(
        cli, ["admin", "add-moderator", "moderatrice-exemple"], input="m@example.org\n"
    )

    assert refused.exit_code == 1, refused.output
    assert "PAROLES_PII_KEY" in refused.stderr
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM app_user")).scalar_one() == 0


def test_fixtures_really_connect_as_the_application_role(
    engine: Engine, owner_engine: Engine, postgres_server: PostgresContainer
) -> None:
    with engine.connect() as connection:
        assert connection.execute(text("SELECT current_user")).scalar_one() == APP_ROLE
    with owner_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT current_user")).scalar_one() == postgres_server.username
        )


async def test_sessions_really_connect_as_the_application_role(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        assert await session.scalar(text("SELECT current_user")) == APP_ROLE


def test_application_role_has_no_elevated_attribute(engine: Engine) -> None:
    with engine.connect() as connection:
        attributes = connection.execute(
            text(
                "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).one()

    assert tuple(attributes) == (False, False, False, False, False)


def test_cli_enables_the_application_role_with_the_configured_password(
    migrated_url: str, postgres_server: PostgresContainer, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_password = "another-test-only-password"
    other_url = as_app_role(migrated_url, other_password)
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", other_url)
    try:
        result = CliRunner().invoke(cli, ["admin", "enable-app-role"])
        again = CliRunner().invoke(cli, ["admin", "enable-app-role"])

        assert result.exit_code == 0, result.output
        assert again.exit_code == 0, again.output
        assert other_password not in result.output
        engine = create_engine(other_url)
        try:
            with engine.connect() as connection:
                assert connection.execute(text("SELECT current_user")).scalar_one() == APP_ROLE
        finally:
            engine.dispose()
        # The former password no longer opens a session.
        former = create_engine(as_app_role(migrated_url))
        try:
            with pytest.raises(OperationalError), former.connect():
                pass
        finally:
            former.dispose()
    finally:
        create_app_role(postgres_server)  # the role is shared by the whole test session


@pytest.mark.parametrize(
    ("app_url", "message"),
    [
        (None, "PAROLES_APP_DATABASE_URL is not set"),
        ("postgresql+psycopg://owner:x@127.0.0.1:1/db", "must connect as the role paroles_app"),
        ("postgresql+psycopg://paroles_app@127.0.0.1:1/db", "has no password"),
    ],
)
def test_cli_refuses_to_enable_the_role_from_a_wrong_setting(
    migrated_url: str, monkeypatch: pytest.MonkeyPatch, app_url: str | None, message: str
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    if app_url is None:
        monkeypatch.delenv("PAROLES_APP_DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)

    result = CliRunner().invoke(cli, ["admin", "enable-app-role"])

    assert result.exit_code == 1
    assert message in result.output


def test_app_role_privileges_are_exactly_the_intended_ones(engine: Engine) -> None:
    """Fails if a migration grants the application role more (or less) than intended."""
    ordinary = {"SELECT", "INSERT", "UPDATE"}
    expected = dict.fromkeys(Base.metadata.tables, ordinary)
    # Append-only: history, audit, and the ledger of LLM spending the monthly budget reads.
    expected |= {key: {"SELECT", "INSERT"} for key in ("revision", "audit_event", "llm_usage")}
    # A search's summary is written once, and deleted only with its search (ON DELETE CASCADE).
    expected["claim_summary"] = {"SELECT", "INSERT"}
    # Each opening of a stream, counted by the rate limit, deleted with its search.
    expected["claim_stream_opening"] = {"SELECT", "INSERT"}
    # A search is recorded and read; the retention purge runs as the owner (migration 0018).
    expected["claim_query"] = {"SELECT", "INSERT"}
    # Feedback on a stance label is written once; it goes with its label or with the purge (0020).
    expected["stance_feedback"] = {"SELECT", "INSERT"}
    expected["pipeline_step"] = ordinary | {"DELETE"}
    # A projection of the person's current revision, replaced when the affiliations change.
    expected["person_affiliation"] = ordinary | {"DELETE"}
    # Derived from the statement's text, replaced when the text or the segmentation rules change;
    # updated only in the columns of PASSAGE_UPDATES (below).
    expected["passage"] = {"SELECT", "INSERT", "DELETE"}
    # A stance label of a passage kept by a new cut: read with neighbours that may have changed.
    expected["stance_judgment"] = ordinary | {"DELETE"}
    # A passage is labelled again when the method of themes changes (0021).
    expected["passage_topic"] = ordinary | {"DELETE"}
    # What a method of theme labels means: written once, never changed.
    expected["topic_method"] = {"SELECT", "INSERT"}
    # A decision of a moderator is written once with its reasons; only the time its author was
    # told may be set later (MODERATION_ACTION_UPDATES, migration 0023).
    expected["moderation_action"] = {"SELECT", "INSERT"}
    # Accounts (S19, migration 0029). A link is written once; only its use and the erasure of what
    # it carried change it (LOGIN_LINK_UPDATES); a session only ends (SESSION_UPDATES). Both are
    # deleted with their account (anonymization, ADR-0032).
    expected["login_link"] = {"SELECT", "INSERT", "DELETE"}
    expected["user_session"] = {"SELECT", "INSERT", "DELETE"}
    # The CGU an account accepted: proof of the licence, written once.
    expected["terms_acceptance"] = {"SELECT", "INSERT"}
    # A contribution changes only in CONTRIBUTION_UPDATES (S20, migration 0033).
    expected["contribution"] = {"SELECT", "INSERT"}
    # S21 (migration 0034, ADR-0034): the checks of a decision are written once, never changed;
    # the handle of a deleted account is retired for good, kept as a fingerprint.
    expected["verification_check"] = {"SELECT", "INSERT"}
    expected["retired_handle"] = {"SELECT", "INSERT"}
    # S21 (migration 0035, ADR-0034 points 8 and 9): the copy of the page a contribution is held
    # for review on is written once; the purge deletes it with its file.
    expected["contribution_evidence"] = {"SELECT", "INSERT", "DELETE"}
    # S25c (migration 0039): an appeal changes only in APPEAL_UPDATES; the review of a feedback is
    # written once and goes with its feedback (ON DELETE CASCADE).
    expected["appeal"] = {"SELECT", "INSERT"}
    expected["stance_feedback_review"] = {"SELECT", "INSERT"}
    # S37 (migration 0040, ADR-0037): the sample of a batch is drawn once, never changed.
    expected["batch_sample"] = {"SELECT", "INSERT"}
    expected["alembic_version"] = {"SELECT"}

    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = :role AND table_schema = 'public'"
            ),
            {"role": APP_ROLE},
        ).all()
        columns = connection.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.role_column_grants "
                "WHERE grantee = :role AND table_schema = 'public' AND privilege_type = 'UPDATE'"
            ),
            {"role": APP_ROLE},
        ).all()
    actual: dict[str, set[str]] = {}
    for table, privilege in rows:
        actual.setdefault(table, set()).add(privilege)
    # A table-wide UPDATE also shows here, one row per column: keep the column-only grants.
    narrow = {
        (table, column) for table, column in columns if "UPDATE" not in actual.get(table, set())
    }

    assert actual == expected
    assert narrow == (
        {("passage", column) for column in PASSAGE_UPDATES}
        | {("moderation_action", column) for column in MODERATION_ACTION_UPDATES}
        | {("login_link", column) for column in LOGIN_LINK_UPDATES}
        | {("user_session", column) for column in SESSION_UPDATES}
        | {("contribution", column) for column in CONTRIBUTION_UPDATES}
        | {("appeal", column) for column in APPEAL_UPDATES}
    )


async def test_repositories_work_as_the_application_role(
    session_factory: async_sessionmaker[AsyncSession], engine: Engine
) -> None:
    """The real write paths (row lock, revision, audit, seed) need no more than the role has."""
    factory = session_factory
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

    with engine.connect() as connection:
        numbers = connection.execute(
            text("SELECT revision FROM revision WHERE entity_id = :id ORDER BY revision"),
            {"id": person.id},
        ).scalars()
        assert list(numbers) == [1, 2]
        labels = connection.execute(text("SELECT org_label FROM person_affiliation")).scalars()
        assert list(labels) == ["Autre Parti"]
