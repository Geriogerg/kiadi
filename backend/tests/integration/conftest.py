# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared Postgres for integration tests: one container per session, one database per test.

Tests connect as the restricted application role ``paroles_app``, like the application does.
The owner is used for what only the owner does: migrations, the seed command, enabling the role.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from sqlalchemy import Engine, create_engine, make_url, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.models import StatementRow
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.sources.an_syceron import SyceronAdapter
from paroles.api.app import create_app
from paroles.application.embed_passages import EmbedPassages
from paroles.application.import_statements import ImportStatements
from paroles.application.seed import seed_bot_users
from paroles.domain.accounts import TERMS_VERSION, email_lookup_hash
from paroles.domain.contribution_entry import PAYLOAD_VERSION, StatementProposal, proposal_entry
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    PersonKind,
    PublisherKind,
    SourceKind,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.eval_set import Hypothesis, Phrasing
from paroles.domain.ids import ContributionId, PersonId, StatementId, UserId, uuid7
from paroles.domain.registry import RegistryPublisher
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

POSTGRES_IMAGE = "pgvector/pgvector:0.8.7-pg18-bookworm"
BACKEND_DIR = Path(__file__).resolve().parents[2]
APP_ROLE = "paroles_app"
APP_PASSWORD = "test-only-not-a-secret"


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = database_url
    config.attributes["configure_logging"] = False
    return config


def create_app_role(server: PostgresContainer, password: str = APP_PASSWORD) -> None:
    """Create the application role with a login, or reset its password.

    Roles belong to the server: the migrations then find the role and only grant it its
    privileges in each new database.
    """
    with psycopg.connect(
        host=server.get_container_host_ip(),
        port=int(server.get_exposed_port(5432)),
        user=server.username,
        password=server.password,
        dbname=server.dbname,
        autocommit=True,
    ) as connection:
        exists = connection.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_ROLE,)
        ).fetchone()
        action = psycopg.sql.SQL("ALTER" if exists else "CREATE")
        connection.execute(
            psycopg.sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                action, psycopg.sql.Identifier(APP_ROLE), psycopg.sql.Literal(password)
            )
        )


# Docker's default shared memory for a container is 64 MiB on a CI machine; Postgres asks for 32 MiB
# segments for a parallel query (a CI run ran out of it, 2026-12-19).
TEST_SERVER_SHARED_MEMORY = "256m"
# Docker's client gives up after 60 seconds: a busy CI machine took longer to remove the server.
DOCKER_TIMEOUT_SECONDS = 300


def postgres_container(image: str = POSTGRES_IMAGE, **kwargs: Any) -> PostgresContainer:
    """A test Postgres server with room for parallel queries, and time to be removed."""
    container = PostgresContainer(
        image, docker_client_kw={"timeout": DOCKER_TIMEOUT_SECONDS}, **kwargs
    )
    return container.with_kwargs(shm_size=TEST_SERVER_SHARED_MEMORY)


def as_app_role(owner_url: str, password: str = APP_PASSWORD) -> str:
    """The same database, reached as the application role."""
    url = make_url(owner_url).set(username=APP_ROLE, password=password)
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[PostgresContainer]:
    with postgres_container(driver="psycopg") as container:
        create_app_role(container)
        yield container


@pytest.fixture
def database_url(postgres_server: PostgresContainer) -> str:
    """Owner URL of a new, empty database."""
    name = f"t_{uuid4().hex}"
    host = postgres_server.get_container_host_ip()
    port = int(postgres_server.get_exposed_port(5432))
    with psycopg.connect(
        host=host,
        port=port,
        user=postgres_server.username,
        password=postgres_server.password,
        dbname=postgres_server.dbname,
        autocommit=True,
    ) as connection:
        connection.execute(f'CREATE DATABASE "{name}"')
    base_url = postgres_server.get_connection_url()
    return f"{base_url.rsplit('/', 1)[0]}/{name}"


@pytest.fixture
def migrated_url(database_url: str) -> str:
    """Owner URL of a new database with every migration applied."""
    command.upgrade(alembic_config(database_url), "head")
    return database_url


@pytest.fixture
def app_url(migrated_url: str) -> str:
    """URL of a migrated database, reached as the application role."""
    return as_app_role(migrated_url)


@pytest.fixture
def engine(app_url: str) -> Iterator[Engine]:
    """Synchronous engine connected as the application role (the default for tests)."""
    engine = create_engine(app_url)
    yield engine
    engine.dispose()


@pytest.fixture
def owner_engine(migrated_url: str) -> Iterator[Engine]:
    """Synchronous engine connected as the owner, for what the application role may not do."""
    engine = create_engine(migrated_url)
    yield engine
    engine.dispose()


@pytest.fixture
async def session_factory(app_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Async sessions connected as the application role."""
    engine = create_async_engine(app_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


# --- The synthetic corpus of tests/fixtures/search as one sitting (S08 pool, S09 evaluation) ---

SEARCH_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "search"
SITTING_URL = "https://exemple.example/seance/1"
MERGED = 3  # the first statements of A, said as one long statement: several passages


def _fixture_rows(name: str) -> list[dict[str, Any]]:
    lines = (SEARCH_FIXTURES / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


async def load_sitting(
    uow: SqlUnitOfWork, spoken_at: Callable[[int], datetime | None] | None = None
) -> dict[str, Person]:
    """The corpus as one sitting, statements in file order, a second each, one after the other.

    ``spoken_at`` gives the day of the statement at each position (None: no date); without it
    no statement has a date.
    """
    rows = _fixture_rows("corpus.jsonl")
    first_of_a = [i for i, row in enumerate(rows) if row["person"] == "A"][:MERGED]
    merged = " ".join(rows[i]["text"] for i in first_of_a)
    rows = [{"person": "A", "text": merged}] + [
        row for i, row in enumerate(rows) if i not in first_of_a
    ]
    now = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    author = AppUser(id=uuid7(), kind=UserKind.BOT, handle="bot:exemple", created_at=now)
    context = ChangeContext(author_id=author.id, reason="test")
    persons: dict[str, Person] = {}
    async with uow:
        await uow.users.add(author)
        for name in sorted({row["person"] for row in rows}):
            person = Person(
                id=PersonId(uuid7()),
                display_name=f"Personne {name}",
                kind=PersonKind.POLITICIAN,
                layer=DataLayer.CURATED,
                wikidata_qid=f"Q{uuid7().int % 10**9 + 1}",
            )
            await uow.persons.add(person, context)
            persons[name] = person
        source = Source(
            id=uuid7(),
            kind=SourceKind.PARLIAMENT_RECORD,
            canonical_url=SITTING_URL,
            layer=DataLayer.CURATED,
            origin=OriginKind.BULK_IMPORT,
            external_id="seance-1",
            license="etalab-2.0",
        )
        contribution = Contribution(
            id=uuid7(),
            contributor_id=author.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={},
            created_at=now,
            status=ContributionStatus.PUBLISHED,
        )
        await uow.sources.add(source, context)
        await uow.contributions.add(contribution)
        for second, row in enumerate(rows):
            when = None if spoken_at is None else spoken_at(second)
            statement = await uow.statements.add(
                Statement(
                    id=StatementId(uuid7()),
                    source_id=source.id,
                    person_id=persons[row["person"]].id,
                    text=row["text"],
                    language="fr",
                    layer=DataLayer.CURATED,
                    verification_level=VerificationLevel.OFFICIAL,
                    visibility=Visibility.PUBLIC,
                    contribution_id=contribution.id,
                    # Each statement ends where the next begins: nothing lies between them.
                    start_ms=second * 1000,
                    end_ms=(second + 1) * 1000,
                    spoken_at=when,
                    spoken_at_precision=None if when is None else DatePrecision.DAY,
                ),
                context,
            )
            await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    return persons


# --- The synthetic AN sitting of tests/fixtures/an, through the adapter and the import ---

AN_SITTING = Path(__file__).resolve().parents[1] / "fixtures" / "an" / "CRSANR5L17S9999O1N001.xml"
AN_NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
AN_ACTORS = {"PA000001": "Q100000001", "PA000002": "Q100000002", "PA000003": "Q100000003"}
AN_NAMES = {
    "Q100000001": "Alice Exemple",
    "Q100000002": "Bruno Exemple",
    "Q100000003": "Denis Horsregistre",  # as the sitting names him: registered here
}
AN_PUBLISHERS = {
    "assemblee-nationale.fr": RegistryPublisher(
        domain="assemblee-nationale.fr",
        name="Assemblée nationale",
        kind=PublisherKind.PARLIAMENT,
        trust_tier=TrustTier.OFFICIAL,
        license="etalab-2.0",
    )
}


async def load_an_sitting(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
    """Import the AN fixture sitting; return the IDs of its statements by record ID."""
    uow = SqlUnitOfWork(session_factory)
    await seed_bot_users(uow, lambda: AN_NOW)
    async with uow:
        registry = await uow.users.get_by_handle("bot:registry")
        assert registry is not None
        for actor, qid in AN_ACTORS.items():
            await uow.persons.add(
                Person(
                    id=uuid7(),
                    display_name=AN_NAMES[qid],
                    kind=PersonKind.POLITICIAN,
                    layer=DataLayer.CURATED,
                    wikidata_qid=qid,
                    an_actor_ref=actor,
                ),
                ChangeContext(author_id=registry.id, reason="registry sync"),
            )
        await uow.commit()
    async with uow:
        speakers = await uow.persons.by_actor_ref()
    entries = SyceronAdapter(speakers, retrieved_at=AN_NOW).sitting(AN_SITTING.read_bytes())
    importer = ImportStatements(
        lambda: SqlUnitOfWork(session_factory),
        publishers=AN_PUBLISHERS,
        now=lambda: AN_NOW,
        engine_version="test",
    )
    await importer.run(list(enumerate(entries, start=1)), contributor_handle="bot:an")
    async with session_factory() as session:
        rows = await session.execute(select(StatementRow.source_record_id, StatementRow.id))
        return {row.source_record_id: row.id for row in rows}


# --- The forms of the site: notices and requests for a right of reply (S15) ---

# The key of the addresses, generated for the run: never a real one.
PII_KEY = Fernet.generate_key().decode("ascii")


def intake_api(
    migrated_url: str, app_url: str, mailer: Any
) -> Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]:
    """``api(**settings)`` opens a client of an app that takes notices and requests for a right
    of reply, with ``mailer`` in place of a mail server; ``client_address`` is where the
    requests come from."""

    @asynccontextmanager
    async def open_api(
        client_address: str = "127.0.0.1", **overrides: Any
    ) -> AsyncIterator[httpx.AsyncClient]:
        options: dict[str, Any] = {
            "env": "test",
            "database_url": migrated_url,
            "app_database_url": app_url,
            "fingerprint_salt": "not-a-real-salt",
            "pii_key": PII_KEY,
        }
        settings = Settings(_env_file=None, **(options | overrides))
        app = create_app(settings, mailer=mailer)
        transport = httpx.ASGITransport(app=app, client=(client_address, 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
        await app.state.engine.dispose()

    return open_api


async def passages_of(
    session_factory: async_sessionmaker[AsyncSession], statement_id: Any
) -> list[Any]:
    """The IDs of the passages of a statement, in its order."""
    async with session_factory() as session:
        found = await session.scalars(
            text("SELECT id FROM passage WHERE statement_id = :id ORDER BY ordinal"),
            {"id": statement_id},
        )
        return list(found)


async def change_statement(
    session_factory: async_sessionmaker[AsyncSession], statement_id: Any, **changes: Any
) -> None:
    """Change fields of a statement of the AN sitting (its visibility), as its import bot."""
    async with SqlUnitOfWork(session_factory) as uow:
        bot = await uow.users.get_by_handle("bot:an")
        statement = await uow.statements.get(statement_id)
        assert bot is not None
        assert statement is not None
        await uow.statements.update(
            replace(statement, **changes), ChangeContext(author_id=bot.id, reason="test")
        )
        await uow.commit()


async def as_recording(
    session_factory: async_sessionmaker[AsyncSession],
    statement_id: Any,
    *,
    moment: tuple[int, int] | None = None,
) -> None:
    """Make the source of a statement a video (S22), and give the statement ``moment`` (start
    and end, in milliseconds) if set; as the account of its contribution."""
    async with SqlUnitOfWork(session_factory) as uow:
        statement = await uow.statements.get(statement_id)
        assert statement is not None
        assert statement.contribution_id is not None
        contribution = await uow.contributions.get(statement.contribution_id)
        source = await uow.sources.get(statement.source_id)
        assert contribution is not None
        assert source is not None
        context = ChangeContext(author_id=contribution.contributor_id, reason="test")
        await uow.sources.update(replace(source, kind=SourceKind.VIDEO), context)
        if moment is not None:
            start_ms, end_ms = moment
            await uow.statements.update(
                replace(statement, start_ms=start_ms, end_ms=end_ms), context
            )
        await uow.commit()


@dataclass(frozen=True)
class Sitting:
    """The fictional persons of the sitting and the fake embedder that filled the index."""

    persons: dict[str, Person]
    embedder: Any

    def hypotheses(self, count: int | None = None, *, kind: str | None = None) -> list[Hypothesis]:
        """The queries of the fixture as hypotheses ``v1-000``…, in file order."""
        queries = _fixture_rows("queries.jsonl")
        return [
            Hypothesis(
                id=f"v1-{n:03d}",
                person_qid=str(self.persons[query["person"]].wikidata_qid),
                text=query["query"],
                sensitive=False,
                expected_in_corpus=True,
                phrasing=Phrasing.AFFIRMATIVE,
            )
            for n, query in enumerate(queries[:count])
            if kind is None or query["kind"] == kind
        ]


@pytest.fixture
def uow_factory(session_factory: async_sessionmaker[AsyncSession]) -> Any:
    return lambda: SqlUnitOfWork(session_factory)


@pytest.fixture
async def sitting(uow_factory: Any, hashing_embedder: Any) -> Sitting:
    persons = await load_sitting(uow_factory())
    embedder = hashing_embedder()
    await EmbedPassages(uow_factory, embedder).run()
    return Sitting(persons, embedder)


@pytest.fixture
def commands_use_test_database(
    migrated_url: str, app_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> pytest.MonkeyPatch:
    """Commands run by CliRunner connect to the test database, and keep the copies of pages
    in a folder of the test: a purge never reaches a developer's own (S21)."""
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    # A deletion and a new moderator need the accounts' secret: retired handles (S21).
    monkeypatch.setenv("PAROLES_AUTH_SECRET", AUTH_SECRET)
    monkeypatch.setenv("PAROLES_SNAPSHOT_DIR", str(tmp_path / "snapshots-of-the-test"))
    return monkeypatch


# --- Accounts (S19): an app with accounts, a signed-in client, an account made directly ---

SITE = "http://localhost:3000"
AUTH_SECRET = "not-a-real-account-key"
EMAIL = "camille.temoin@example.org"
HANDLE = "camille-temoin"
# The link of a mail, on the site the settings name.
LINK = re.compile(r"https?://[^/\s]+/connexion/lien#([A-Za-z0-9_-]{43})")

Api = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]


def settings_of(migrated_url: str, app_url: str, **overrides: Any) -> Settings:
    """The settings of an app with accounts, on the test database."""
    options: dict[str, Any] = {
        "env": "test",
        "database_url": migrated_url,
        "app_database_url": app_url,
        "fingerprint_salt": "not-a-real-salt",
        "pii_key": PII_KEY,
        "auth_secret": AUTH_SECRET,
        "api_cors_origins": [SITE],
        "public_site_url": SITE,
    }
    return Settings(_env_file=None, **(options | overrides))


def account_api(migrated_url: str, app_url: str, mailer: Any) -> Api:
    """``api(**settings)`` opens a client of an app with accounts, ``mailer`` in place of a mail
    server. It sends the Origin of the site, as the browser does on the site's own requests;
    ``client_address`` is where the requests come from; ``directory``: the app's Wikidata
    (S25: never the real one in a test)."""

    @asynccontextmanager
    async def open_api(
        client_address: str = "127.0.0.1", directory: Any = None, **overrides: Any
    ) -> AsyncIterator[httpx.AsyncClient]:
        app = create_app(
            settings_of(migrated_url, app_url, **overrides), mailer=mailer, directory=directory
        )
        transport = httpx.ASGITransport(app=app, client=(client_address, 50000))
        try:
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test", headers={"Origin": SITE}
            ) as client:
                yield client
        finally:
            # Also when the test fails inside: a connection left open would fail another.
            await app.state.engine.dispose()

    return open_api


def sign_up(email: str = EMAIL, handle: str = HANDLE, **changes: Any) -> dict[str, Any]:
    return {"email": email, "handle": handle, "terms_version": TERMS_VERSION} | changes


def token_of(mail: Any) -> str:
    """The token of the link a mail carries."""
    found = LINK.search(mail.body)
    assert found is not None, "the mail carries no sign-in link"
    return found.group(1)


COOKIE = "paroles_session"  # over plain http; __Host-paroles_session behind https


async def link_for(client: httpx.AsyncClient, mailer: Any, path: str, body: Any) -> str:
    """Ask for a link; the token of the mail it sends."""
    answer = await client.post(path, json=body)
    assert answer.status_code == 202, answer.text
    return token_of(mailer.sent[-1])


async def signed_up(client: httpx.AsyncClient, mailer: Any, **changes: Any) -> httpx.Response:
    """Sign up and open the link: the client holds the session cookie."""
    token = await link_for(client, mailer, "/v1/auth/sign-up", sign_up(**changes))
    opened = await client.post("/v1/auth/session", json={"token": token})
    assert opened.status_code == 200, opened.text
    return opened


async def an_account(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    email: str = EMAIL,
    handle: str = HANDLE,
) -> AppUser:
    """An account made as the opening of its sign-up link makes it."""
    user = AppUser(
        id=UserId(uuid7()), kind=UserKind.HUMAN, handle=handle, created_at=datetime.now(UTC)
    )
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add_with_address(
            user,
            email_hash=email_lookup_hash(email, key=AUTH_SECRET),
            email_encrypted=FernetCipher(PII_KEY).encrypt(email),
        )
        await uow.terms.accept(user.id, TERMS_VERSION, at=user.created_at)
        await uow.commit()
    return user


class Paused(SqlUnitOfWork):
    """A unit of work that stops at one point (``after_use``: once its link is locked;
    otherwise: before it commits) until the test lets it go on."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        reached: asyncio.Event,
        go: asyncio.Event,
        after_use: bool = False,
    ) -> None:
        super().__init__(session_factory)
        self._reached, self._go, self._after_use = reached, go, after_use

    async def _stop(self) -> None:
        self._reached.set()
        await self._go.wait()

    async def __aenter__(self) -> "Paused":
        await super().__aenter__()
        if self._after_use:
            use = self.login_links.use

            async def used(*arguments: Any, **named: Any) -> Any:
                found = await use(*arguments, **named)
                await self._stop()
                return found

            self.login_links.use = used  # type: ignore[method-assign]  # the pause point
        return self

    async def commit(self) -> None:
        if not self._after_use:
            await self._stop()
        await super().commit()


def paused(
    session_factory: async_sessionmaker[AsyncSession], *, after_use: bool = False
) -> tuple[Callable[[], SqlUnitOfWork], asyncio.Event, asyncio.Event]:
    reached, go = asyncio.Event(), asyncio.Event()
    return (
        lambda: Paused(session_factory, reached=reached, go=go, after_use=after_use),
        reached,
        go,
    )


LOCK_WAIT_S = 10  # how long a change may take to reach the lock it waits for


async def waiting_for_the_account(
    session_factory: async_sessionmaker[AsyncSession],
    count: int,
    *,
    lock: str = "FOR NO KEY UPDATE",
) -> None:
    """Return once ``count`` sessions wait to hold an account (``users.hold``, the first lock of
    a change to its contributions, ADR-0033; ``lock="FOR UPDATE"``: to lock it, as its deletion
    does); fail after LOCK_WAIT_S.

    A test of the lock rule waits on this, not on a delay, nor on any lock: a change that never
    reached the account, or that waits on something it locked before it, fails here, whatever
    the speed of the machine.
    """
    waiting = 0
    try:
        async with asyncio.timeout(LOCK_WAIT_S):
            while waiting < count:
                await asyncio.sleep(0.02)
                async with session_factory() as session:
                    waiting = (
                        await session.scalar(
                            text(
                                "SELECT count(*) FROM pg_stat_activity"
                                " WHERE datname = current_database()"
                                " AND wait_event_type = 'Lock'"
                                " AND query LIKE :query"
                            ),
                            {"query": f"%FROM app_user%{lock}%"},
                        )
                        or 0
                    )
    except TimeoutError:
        raise AssertionError(f"{waiting} of {count} sessions wait for the account") from None


async def sent_before_s21(
    session_factory: async_sessionmaker[AsyncSession],
    account: AppUser,
    person: Person,
    url: str,
    *,
    said: str,
    at: datetime,
    kind: SourceKind = SourceKind.PRESS_ARTICLE,
) -> ContributionId:
    """A contribution S20 took and S21 refuses when it is sent (an address of X that is no
    tweet's, ADR-0034 point 13), stored as S20 stored it: waiting for its checks."""
    assert person.wikidata_qid is not None
    entry = proposal_entry(
        StatementProposal(
            text=said,
            language="fr",
            source_url="https://journal-fictif.fr/remplace",
            source_kind=kind,
        ),
        wikidata_qid=person.wikidata_qid,
        submitted_at=at,
        max_quote_chars=3000,
    )
    payload = entry.to_json_dict()
    payload["source"]["url"] = url
    contribution = Contribution(
        id=ContributionId(uuid7()),
        contributor_id=account.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload=payload,
        created_at=at,
        payload_schema_version=PAYLOAD_VERSION,
    )
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.contributions.add(contribution)
        await uow.commit()
    return contribution.id
