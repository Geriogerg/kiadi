# SPDX-License-Identifier: AGPL-3.0-or-later
"""Backups and restore of the database, run in the backup image (roadmap S17, ADR-0029).

``deploy/backup/backup.sh`` dumps the database as the application role, encrypts the dump to a
public age key and uploads it with rclone (here to a local folder, the "remote"), then deletes
the old backups. ``deploy/backup/restore.sh`` rebuilds a database from one. The containers
share the network of the database's container: they reach it at 127.0.0.1:5432.
"""

import re
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer
from tests.integration.conftest import APP_PASSWORD, Sitting, as_app_role, postgres_container
from tests.integration.test_retention_purge import (
    appealed,
    decision,
    feedback,
    refused,
    reply,
    report,
    reviewed,
    search,
)
from tests.unit.test_backup_scripts import reference

from paroles.adapters.db.retention import purge_expired
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.search_passages import SearchPassages
from paroles.domain.search import SearchFilters

pytestmark = [pytest.mark.integration, pytest.mark.slow]

ROOT = Path(__file__).resolve().parents[3]
BACKUP_IMAGE = "paroles-backup:stack-test"
DOCKER = shutil.which("docker")
BACKUP_NAME = re.compile(r"paroles-\d{8}T\d{6}Z\.dump\.age")
# The owner of the new server: not the one of the database that was backed up.
OWNER, OWNER_PASSWORD = "proprietaire", "restore-test-only"


def docker(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    assert DOCKER is not None, "these tests need the docker command"
    return subprocess.run(  # noqa: S603 (arguments are written by the tests)
        [DOCKER, *args], input=stdin, capture_output=True, timeout=600, check=False
    )


def output(done: subprocess.CompletedProcess[bytes]) -> str:
    return (done.stdout + done.stderr).decode(errors="replace")


@pytest.fixture(scope="module")
def backup_image() -> str:
    built = docker("build", "--tag", BACKUP_IMAGE, str(ROOT / "deploy" / "backup"))
    assert built.returncode == 0, output(built)[-4000:]
    return BACKUP_IMAGE


@dataclass(frozen=True)
class AgeKey:
    public: str
    identity: Path


def _age_key(backup_image: str, folder: Path) -> AgeKey:
    made = docker("run", "--rm", "--network", "none", backup_image, "age-keygen")
    assert made.returncode == 0, output(made)
    identity = folder / "identity.txt"
    identity.write_bytes(made.stdout)
    identity.chmod(0o644)  # read by the user of the image
    public = re.search(r"^# public key: (age1\w+)$", made.stdout.decode(), re.M)
    assert public is not None
    return AgeKey(public.group(1), identity)


@pytest.fixture(scope="module")
def age_key(backup_image: str, tmp_path_factory: pytest.TempPathFactory) -> AgeKey:
    return _age_key(backup_image, tmp_path_factory.mktemp("age"))


def in_network_of(server: PostgresContainer) -> list[str]:
    """``docker run`` options: read-only, in the network of ``server``'s container."""
    container = server.get_wrapped_container().id
    tmp = "/tmp"  # noqa: S108 (a tmpfs inside the container)
    return ["--rm", "--read-only", "--tmpfs", tmp, "--network", f"container:{container}"]


@dataclass(frozen=True)
class Backups:
    """The backup image, its key and the folder that stands for the remote storage."""

    image: str
    key: AgeKey
    remote: Path

    def run(
        self, server: PostgresContainer, owner_url: str, *, database: str | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        """``backup.sh`` as the daily job runs it, as the application role."""
        database = database or make_url(owner_url).database
        url = f"postgresql+psycopg://paroles_app:{APP_PASSWORD}@127.0.0.1:5432/{database}"
        return docker(
            "run", *in_network_of(server),
            "--volume", f"{self.remote}:/backups",
            "--env", f"PAROLES_APP_DATABASE_URL={url}",
            "--env", f"BACKUP_AGE_RECIPIENT={self.key.public}",
            "--env", "BACKUP_REMOTE=/backups",
            self.image,
        )  # fmt: skip

    def names(self) -> list[str]:
        return sorted(path.name for path in self.remote.iterdir())

    def contents(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in self.remote.iterdir()}

    def put(self, names: list[str], content: bytes = b"older") -> None:
        for name in names:
            (self.remote / name).write_bytes(content)

    def restore(
        self, target: PostgresContainer, name: str, *, identity: Path | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        """``backup.sh restore`` on ``target``, as its owner, with the private key."""
        url = f"postgresql+psycopg://{OWNER}:{OWNER_PASSWORD}@127.0.0.1:5432/paroles"
        return docker(
            "run", *in_network_of(target),
            "--volume", f"{self.remote}:/backups:ro",
            "--volume", f"{identity or self.key.identity}:/run/age-identity:ro",
            "--env", f"PAROLES_DATABASE_URL={url}",
            "--env", "BACKUP_REMOTE=/backups",
            self.image, "backup.sh", "restore", name,
        )  # fmt: skip

    def decrypt(self, content: bytes) -> subprocess.CompletedProcess[bytes]:
        return docker(
            "run", "--rm", "-i", "--network", "none",
            "--volume", f"{self.key.identity}:/run/age-identity:ro",
            self.image, "age", "--decrypt", "--identity", "/run/age-identity",
            stdin=content,
        )  # fmt: skip


@pytest.fixture
def backups(backup_image: str, age_key: AgeKey, tmp_path: Path) -> Backups:
    remote = tmp_path / "remote"
    remote.mkdir()
    remote.chmod(0o777)  # the user of the image writes in it
    return Backups(backup_image, age_key, remote)


def _plain_texts(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        passages = connection.execute(text("SELECT text FROM passage ORDER BY id LIMIT 5"))
        names = connection.execute(text("SELECT display_name FROM person"))
        return [row[0] for row in passages] + [row[0] for row in names]


# The dump never touches a disk in plain text: what reaches the remote is encrypted, and only
# the private key, kept off the server, opens it. The dump needs no more than the rights of the
# application.
async def test_a_backup_is_one_encrypted_file_that_holds_no_plain_text(
    sitting: Sitting, owner_engine: Engine, migrated_url: str,
    postgres_server: PostgresContainer, backups: Backups,
) -> None:  # fmt: skip
    done = backups.run(postgres_server, migrated_url)

    assert done.returncode == 0, output(done)
    [(name, content)] = backups.contents().items()
    assert BACKUP_NAME.fullmatch(name), name
    assert content.startswith(b"age-encryption.org/v1\n")
    plain = _plain_texts(owner_engine)
    assert len(plain) > len(sitting.persons)
    for words in plain:
        assert words.encode() not in content, words
    opened = backups.decrypt(content)
    assert opened.returncode == 0, output(opened)
    assert opened.stdout.startswith(b"PGDMP")


def test_a_failed_backup_publishes_nothing_and_keeps_the_older_ones(
    migrated_url: str, postgres_server: PostgresContainer, backups: Backups
) -> None:
    backups.put(["paroles-20261201T021500Z.dump.age"], b"one")
    backups.put(["paroles-20261202T021500Z.dump.age"], b"two")
    before = backups.contents()

    # The image of the database trusts its own loopback: a wrong password would pass there.
    done = backups.run(postgres_server, migrated_url, database="no_such_database")

    assert done.returncode != 0
    assert "nothing was published" in output(done)
    assert backups.contents() == before


def test_the_rotation_runs_on_the_remote(
    migrated_url: str, postgres_server: PostgresContainer, backups: Backups
) -> None:
    older = [f"paroles-202611{day:02d}T021500Z.dump.age" for day in range(1, 31)]
    backups.put([*older, "README"])

    done = backups.run(postgres_server, migrated_url)

    assert done.returncode == 0, output(done)
    [new] = sorted(set(backups.names()) - {*older, "README"})
    everything = [*older, new]
    assert backups.names() == sorted({*everything, "README"} - set(reference(everything)))
    assert len(backups.names()) < len(older)


@pytest.fixture
def new_server() -> Iterator[PostgresContainer]:
    """A new database server, as after the loss of the old one: no paroles_app role yet."""
    server = postgres_container(
        username=OWNER, password=OWNER_PASSWORD, dbname="paroles", driver="psycopg"
    )
    with server:
        yield server


@dataclass(frozen=True)
class Source:
    """The database of the fictional sitting, and its last backup."""

    server: PostgresContainer
    owner_url: str
    sitting: Sitting
    backup: str


@pytest.fixture
def source(
    sitting: Sitting, migrated_url: str, postgres_server: PostgresContainer, backups: Backups
) -> Source:
    done = backups.run(postgres_server, migrated_url)
    assert done.returncode == 0, output(done)
    [name] = backups.names()
    return Source(postgres_server, migrated_url, sitting, name)


# What a restore must give back: the rows, the schema, and the rights of the application.
CATALOG = {
    "tables": "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
    "AND relkind = 'r' ORDER BY 1",
    "columns": "SELECT table_name, column_name, data_type, is_nullable, column_default "
    "FROM information_schema.columns WHERE table_schema = 'public' ORDER BY 1, 2",
    "indexes": "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1",
    "constraints": "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) "
    "FROM pg_constraint WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2",
    "functions": "SELECT proname, prosecdef, pg_get_function_identity_arguments(oid) "
    "FROM pg_proc WHERE pronamespace = 'public'::regnamespace ORDER BY 1, 3",
    "triggers": "SELECT tgrelid::regclass::text, tgname FROM pg_trigger WHERE NOT tgisinternal "
    "ORDER BY 1, 2",
    "extensions": "SELECT extname, extversion FROM pg_extension ORDER BY 1",
    "text search": "SELECT cfgname FROM pg_ts_config ORDER BY 1",
    "rights": "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
    "WHERE grantee = 'paroles_app' ORDER BY 1, 2",
    "routine rights": "SELECT routine_name FROM information_schema.role_routine_grants "
    "WHERE grantee = 'paroles_app' ORDER BY 1",
    "schema usage": "SELECT has_schema_privilege('paroles_app', 'public', 'USAGE')",
}


def _state(engine: Engine) -> dict[str, Any]:
    with engine.connect() as connection:
        state: dict[str, Any] = {
            name: [tuple(row) for row in connection.execute(text(query))]
            for name, query in CATALOG.items()
        }
        # A CHECK read back from a dump groups its ANDs another way: the same condition.
        state["constraints"] = [
            (table, name, re.sub(r"[()]", "", definition))
            for table, name, definition in state["constraints"]
        ]
        state["rows"] = {
            # The names come from the catalog, not from a user.
            table: connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()  # noqa: S608
            for (table,) in state["tables"]
        }
    return state


@contextmanager
def owner_of(server: PostgresContainer) -> Iterator[Engine]:
    engine = create_engine(server.get_connection_url())
    try:
        yield engine
    finally:
        engine.dispose()


def _app_url(server: PostgresContainer) -> str:
    """The new server's database as paroles_app, once the role may log in (the migrate service
    gives it its password after a restore)."""
    with owner_of(server) as engine, engine.begin() as connection:
        connection.execute(text(f"ALTER ROLE paroles_app LOGIN PASSWORD '{APP_PASSWORD}'"))
    return as_app_role(server.get_connection_url())


async def _search(url: str, sitting: Sitting) -> list[list[tuple[Any, float]]]:
    engine = create_async_engine(url)
    try:
        uow = SqlUnitOfWork(async_sessionmaker(engine, expire_on_commit=False))
        search = SearchPassages(lambda: uow, sitting.embedder)
        by_qid = {str(person.wikidata_qid): person for person in sitting.persons.values()}
        results = []
        for hypothesis in sitting.hypotheses(5):
            person = by_qid[hypothesis.person_qid]
            hits = await search.run(person.id, hypothesis.text, SearchFilters(), limit=10)
            results.append([(hit.passage.id, round(hit.score, 6)) for hit in hits])
        return results
    finally:
        await engine.dispose()


def _owners_and_login(engine: Engine) -> tuple[list[str], bool]:
    with engine.connect() as connection:
        owners = connection.execute(
            text("SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public'")
        ).scalars()
        can_login = connection.execute(
            text("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'paroles_app'")
        ).scalar_one()
        return list(owners), bool(can_login)


async def test_a_restore_rebuilds_the_database_under_another_owner(
    source: Source, owner_engine: Engine, backups: Backups, new_server: PostgresContainer
) -> None:
    done = backups.restore(new_server, source.backup)

    assert done.returncode == 0, output(done)
    with owner_of(new_server) as restored:
        before, after = _state(owner_engine), _state(restored)
        owners, can_login = _owners_and_login(restored)
    for part in [*CATALOG, "rows"]:
        assert after[part] == before[part], part
    assert sum(after["rows"].values()) > len(after["rows"])
    assert owners == [OWNER]
    assert can_login is False
    rows = after["rows"]
    assert (
        f"Persons: {rows['person']}, statements: {rows['statement']}, "
        f"passages: {rows['passage']} ({rows['passage']} with a vector)"
    ) in output(done)
    # The application works on it: the daily purge, and the same search gives the same passages.
    app_url = _app_url(new_server)
    engine = create_async_engine(app_url)
    async with engine.begin() as connection:
        session = AsyncSession(bind=connection)
        await purge_expired(session)
    await engine.dispose()
    expected = await _search(as_app_role(source.owner_url), source.sitting)
    assert await _search(app_url, source.sitting) == expected
    assert any(expected)


def _public_tables(server: PostgresContainer) -> list[str]:
    with owner_of(server) as engine, engine.connect() as connection:
        query = "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace"
        return list(connection.execute(text(query)).scalars())


def test_a_restore_refuses_a_database_that_is_not_empty(
    source: Source, backups: Backups, new_server: PostgresContainer
) -> None:
    with owner_of(new_server) as engine, engine.begin() as connection:
        connection.execute(text("CREATE TABLE notes (id int)"))

    done = backups.restore(new_server, source.backup)

    assert done.returncode != 0
    assert "not empty" in output(done)
    assert _public_tables(new_server) == ["notes"]


@pytest.mark.parametrize("damage", ["another key", "cut short"])
def test_a_wrong_key_or_a_truncated_backup_restores_nothing(
    source: Source, backups: Backups, new_server: PostgresContainer, damage: str
) -> None:
    name, identity = source.backup, None
    if damage == "another key":
        identity = _age_key(backups.image, backups.remote.parent).identity
    else:
        content = (backups.remote / source.backup).read_bytes()
        name = "paroles-20991231T235959Z.dump.age"
        backups.put([name], content[: len(content) // 2])

    done = backups.restore(new_server, name, identity=identity)

    assert done.returncode != 0
    assert "Nothing was restored" in output(done)
    # Checked before anything changed: not even the role was created.
    assert _public_tables(new_server) == []
    with owner_of(new_server) as engine, engine.connect() as connection:
        role = connection.execute(text("SELECT 1 FROM pg_roles WHERE rolname = 'paroles_app'"))
        assert role.first() is None


def test_a_restore_says_up_to_when_its_data_goes(
    source: Source, backups: Backups, new_server: PostgresContainer
) -> None:
    backups.put(["paroles-20200101T000000Z.dump.age"], b"older, never opened")

    done = backups.restore(new_server, "latest")

    assert done.returncode == 0, output(done)
    stamp = datetime.strptime(source.backup, "paroles-%Y%m%dT%H%M%SZ.dump.age").replace(tzinfo=UTC)
    assert f"Data up to {stamp:%Y-%m-%d %H:%M:%S} UTC" in output(done)


# --- The demo dump (S17, docs/ops/demo.md): public data only, made as the application role ---

DEMO_TABLES = ROOT / "deploy" / "backup" / "demo-tables.txt"
# What a reader or a moderator left: never in a dump anyone may download.
CLIENT_TABLES = (
    "claim_query",
    "claim_stream_opening",
    "claim_summary",
    "stance_judgment",
    "stance_feedback",
    "report",
    "moderation_action",
    "right_of_reply",
    "appeal",  # S25c: the words of whoever contests a decision
    "stance_feedback_review",
)
# Accounts (S19): links, sessions and accepted CGU. They belong to persons' accounts, which the
# dump refuses outright (below): they are never among the tables it may hold.
ACCOUNT_TABLES = ("login_link", "user_session", "terms_acceptance")


def _table_data(listing: str) -> set[str]:
    """The tables whose rows a dump holds, from ``pg_restore --list``."""
    found = re.findall(r"^\d+; \d+ \d+ TABLE DATA public (\w+) ", listing, re.M)
    return set(found)


def _counts(engine: Engine, tables: tuple[str, ...]) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608 (constants)
            for table in tables
        }


def test_the_demo_dump_holds_no_trace_of_clients_costs_or_moderation(
    source: Source, engine: Engine, backups: Backups, new_server: PostgresContainer
) -> None:
    person = next(iter(source.sitting.persons.values())).id
    with engine.connect() as connection:
        statement = connection.execute(text("SELECT id FROM statement LIMIT 1")).scalar_one()
    search(engine, person, "1 day", summary=True)
    sent = feedback(engine, "1 day")
    decision(engine, report(engine, "1 day", statement=statement), statement)
    reply(engine, person, "1 day")
    # The dump refuses any account of a person: an import bot appeals and reviews here.
    with engine.connect() as connection:
        bot = connection.execute(
            text("SELECT id FROM app_user WHERE kind = 'bot' LIMIT 1")
        ).scalar()
    appealed(engine, refused(engine, bot), bot)
    reviewed(engine, sent, bot, "kept")
    kept = ("person", "statement", "passage", "revision")
    before = _counts(engine, kept + CLIENT_TABLES)
    database = make_url(source.owner_url).database
    url = f"postgresql+psycopg://paroles_app:{APP_PASSWORD}@127.0.0.1:5432/{database}"

    dumped = docker(
        "run", *in_network_of(source.server), "--env", f"PAROLES_APP_DATABASE_URL={url}",
        backups.image, "backup.sh", "demo-dump",
    )  # fmt: skip

    assert dumped.returncode == 0, dumped.stderr.decode(errors="replace")
    listing = docker("run", "--rm", "-i", "--network", "none", backups.image,
                     "pg_restore", "--list", stdin=dumped.stdout)  # fmt: skip
    lines = DEMO_TABLES.read_text(encoding="utf-8").splitlines()
    allowed = {line for line in lines if line and not line.startswith("#")}
    assert "passage" in _table_data(output(listing))
    assert _table_data(output(listing)) <= allowed
    assert not allowed & set(CLIENT_TABLES + ACCOUNT_TABLES)
    # Restored as the demo restores it: the same public data, nothing of the clients.
    with owner_of(new_server) as restored:
        with restored.begin() as connection:
            connection.execute(text("CREATE ROLE paroles_app NOLOGIN"))
        loaded = docker(
            "run", "--rm", "-i", "--network", f"container:{new_server.get_wrapped_container().id}",
            backups.image, "pg_restore", "--no-owner", "--single-transaction", "--exit-on-error",
            "--dbname", f"postgresql://{OWNER}:{OWNER_PASSWORD}@127.0.0.1:5432/paroles",
            stdin=dumped.stdout,
        )  # fmt: skip
        assert loaded.returncode == 0, output(loaded)
        after = _counts(restored, kept + CLIENT_TABLES)
    assert all(before[table] > 0 for table in kept + CLIENT_TABLES), before
    assert {table: after[table] for table in kept} == {table: before[table] for table in kept}
    assert {table: after[table] for table in CLIENT_TABLES} == dict.fromkeys(CLIENT_TABLES, 0)


# The dump of the demo is published: it is made from a database built for it (docs/ops/demo.md),
# never from one that holds a hidden statement, or the account (and e-mail) of a moderator.
def test_the_demo_dump_refuses_data_that_is_not_public_and_the_accounts_of_persons(
    source: Source, owner_engine: Engine, backups: Backups
) -> None:
    database = make_url(source.owner_url).database
    url = f"postgresql+psycopg://paroles_app:{APP_PASSWORD}@127.0.0.1:5432/{database}"

    def demo_dump() -> subprocess.CompletedProcess[bytes]:
        return docker(
            "run", *in_network_of(source.server), "--env", f"PAROLES_APP_DATABASE_URL={url}",
            backups.image, "backup.sh", "demo-dump",
        )  # fmt: skip

    with owner_engine.begin() as connection:
        statement = connection.execute(
            text(
                "UPDATE statement SET visibility = 'hidden_moderated'"
                " WHERE id = (SELECT id FROM statement ORDER BY id LIMIT 1) RETURNING id"
            )
        ).scalar_one()
        # Its passages follow it (a key ON UPDATE CASCADE).
        passages = connection.execute(
            text("SELECT count(*) FROM passage WHERE statement_id = :id"), {"id": statement}
        ).scalar_one()
    try:
        hidden = demo_dump()
    finally:
        with owner_engine.begin() as connection:
            connection.execute(
                text("UPDATE statement SET visibility = 'public' WHERE id = :id"),
                {"id": statement},
            )
    with owner_engine.begin() as connection:
        account = connection.execute(
            text(
                # A moderator's account is an administrator's (migration 0040): its address is
                # what the dump refuses.
                "INSERT INTO app_user (kind, handle, email_hash, email_encrypted, roles)"
                " VALUES ('admin', 'moderatrice-exemple', 'empreinte', 'chiffré', '{moderator}')"
                " RETURNING id"
            )
        ).scalar_one()
    try:
        moderator = demo_dump()
    finally:
        with owner_engine.begin() as connection:
            connection.execute(text("DELETE FROM app_user WHERE id = :id"), {"id": account})

    assert (hidden.returncode, hidden.stdout) == (1, b""), output(hidden)
    assert f"not public, statements: 1, passages: {passages};" in output(hidden)
    assert (moderator.returncode, moderator.stdout) == (1, b""), output(moderator)
    assert "accounts of persons or with an e-mail: 1;" in output(moderator)
    assert demo_dump().returncode == 0  # the same database, public and without accounts
