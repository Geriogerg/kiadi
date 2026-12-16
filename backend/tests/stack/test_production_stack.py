# SPDX-License-Identifier: AGPL-3.0-or-later
"""The production server, run whole (roadmap S17, ``make test-stack``).

``docker-compose.prod.yml`` started as on the server, from ``deploy/env.example``, with the
images built from this repository. Its database comes from a backup, restored by the backup
image: a fictional sitting (``tests/fixtures/search``), embedded by the model of the API image.
Everything is then reached through the proxy, behind the password of the staging.
"""

import asyncio
import json
import re
import ssl
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from alembic.script import ScriptDirectory
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.network import Network
from tests.integration.conftest import _fixture_rows, alembic_config, load_sitting

from paroles.adapters.db.unit_of_work import SqlUnitOfWork

from .conftest import compose, docker, production_env

pytestmark = pytest.mark.stack

OWNER_URL = "postgresql+psycopg://paroles:stack-test-only@db:5432/paroles"
APP_URL = "postgresql+psycopg://paroles_app:stack-test-app@db:5432/paroles"
# The password whose hash production_env gives Caddy (STAGING_PASSWORD_HASH).
STAGING = ("relecteur", "staging-test-only")
# What the shell of the test gives compose: free ports, and Docker's own log driver (a
# development machine may have no journald).
SHELL = {"HTTP_PORT": "0", "HTTPS_PORT": "0", "LOG_DRIVER": "local"}


@dataclass(frozen=True)
class Backup:
    remote: Path
    identity: Path
    person_id: str
    hypothesis: str


def _ok(done: subprocess.CompletedProcess[str]) -> str:
    assert done.returncode == 0, (done.stdout + done.stderr)[-6000:]
    return done.stdout + done.stderr


async def _load(database: PostgresContainer) -> dict[str, str]:
    """The fictional sitting, written as the application does it; the ids of its persons."""
    host, port = database.get_container_host_ip(), database.get_exposed_port(5432)
    engine = create_async_engine(
        f"postgresql+psycopg://paroles_app:stack-test-app@{host}:{port}/paroles"
    )
    try:
        persons = await load_sitting(
            SqlUnitOfWork(async_sessionmaker(engine, expire_on_commit=False))
        )
    finally:
        await engine.dispose()
    return {name: str(person.id) for name, person in persons.items()}


@pytest.fixture(scope="module")
def fictional_backup(
    api_image: str, backup_image: str, network: Network, database: PostgresContainer,
    tmp_path_factory: pytest.TempPathFactory,
) -> Backup:  # fmt: skip
    """A backup of a database migrated, filled and embedded as in production."""
    on_network = ("run", "--rm", "--network", network.name)
    _ok(docker(
        *on_network, "--env", f"PAROLES_DATABASE_URL={OWNER_URL}",
        "--env", f"PAROLES_APP_DATABASE_URL={APP_URL}", api_image, "sh", "-c",
        "alembic upgrade head && paroles admin enable-app-role && paroles admin seed",
    ))  # fmt: skip
    persons = asyncio.run(_load(database))
    # The vectors of the model the API embeds the queries with, from its image.
    _ok(docker(*on_network, "--env", f"PAROLES_APP_DATABASE_URL={APP_URL}", api_image,
               "paroles", "index", "embed"))  # fmt: skip

    folder = tmp_path_factory.mktemp("backup")
    keygen = docker("run", "--rm", "--network", "none", backup_image, "age-keygen")
    _ok(keygen)
    made = keygen.stdout  # the key file; its public key is also printed on the error stream
    identity = folder / "identity.txt"
    identity.write_text(made, encoding="utf-8")
    identity.chmod(0o644)
    recipient = re.search(r"^# public key: (age1\w+)$", made, re.M)
    assert recipient is not None
    remote = folder / "remote"
    remote.mkdir()
    remote.chmod(0o777)
    _ok(docker(
        *on_network, "--read-only", "--tmpfs", "/tmp", "--volume", f"{remote}:/backups",  # noqa: S108
        "--env", f"PAROLES_APP_DATABASE_URL={APP_URL}", "--env", "BACKUP_REMOTE=/backups",
        "--env", f"BACKUP_AGE_RECIPIENT={recipient.group(1)}", backup_image,
    ))  # fmt: skip
    [query] = _fixture_rows("queries.jsonl")[:1]
    return Backup(remote, identity, persons[query["person"]], query["query"])


@dataclass(frozen=True)
class Server:
    env: Path
    url: str
    restored: str


@pytest.fixture(scope="module")
def server(fictional_backup: Backup, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    """The production file, started as on a new server: the database, its restore, the rest."""
    env = production_env(tmp_path_factory.mktemp("server") / ".env", SITE_DOMAIN="localhost")
    _ok(compose(env, "build", "web", "backup", shell=SHELL))
    try:
        _ok(compose(env, "up", "--detach", "--wait", "db", shell=SHELL))
        restored = _ok(compose(
            env, "run", "--rm", "-T",
            "--env", f"PAROLES_DATABASE_URL={OWNER_URL}", "--env", "BACKUP_REMOTE=/backups",
            "--volume", f"{fictional_backup.remote}:/backups:ro",
            "--volume", f"{fictional_backup.identity}:/run/age-identity:ro",
            "backup", "backup.sh", "restore", "latest", shell=SHELL,
        ))  # fmt: skip
        _ok(compose(env, "up", "--detach", "--wait", "--wait-timeout", "600", shell=SHELL))
        address = _ok(compose(env, "port", "caddy", "443", shell=SHELL)).strip()
        yield Server(env, f"https://localhost:{address.rsplit(':', 1)[1]}", restored)
    finally:
        logs = compose(env, "logs", "--no-color", "--tail", "40", shell=SHELL)
        print(logs.stdout[-8000:])  # noqa: T201 (shown when a test of the module failed)
        compose(env, "down", "--volumes", "--remove-orphans", shell=SHELL)


def _client(server: Server, *, password: bool = True) -> httpx.Client:
    # The certificate of `localhost` comes from Caddy's own authority: not one to check.
    unchecked = ssl.create_default_context()
    unchecked.check_hostname = False
    unchecked.verify_mode = ssl.CERT_NONE
    auth = STAGING if password else None
    return httpx.Client(base_url=server.url, verify=unchecked, auth=auth, timeout=60)


def test_the_staging_opens_with_its_password_only(server: Server) -> None:
    with _client(server, password=False) as anonymous, _client(server) as reader:
        health = anonymous.get("/healthz")
        closed = anonymous.get("/")
        page = reader.get("/")

    assert health.status_code == 200, health.text
    assert closed.status_code == 401
    assert page.status_code == 200
    # The headers the score of the Mozilla Observatory was computed from (ADR-0029): measured
    # at the public launch, when no password stands in front of the pages.
    assert {name: page.headers.get(name) for name in (
        "strict-transport-security", "x-content-type-options", "x-frame-options",
        "referrer-policy", "cross-origin-opener-policy",
    )} == {
        "strict-transport-security": "max-age=63072000",
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "strict-origin-when-cross-origin",
        "cross-origin-opener-policy": "same-origin",
    }  # fmt: skip
    policy = dict(
        part.strip().split(" ", 1) for part in page.headers["content-security-policy"].split(";")
    )
    assert policy["connect-src"] == "'self'"
    assert policy["script-src"] == "'self' 'unsafe-inline'"


def test_the_production_stack_serves_a_search_through_the_proxy(
    server: Server, fictional_backup: Backup
) -> None:
    with _client(server) as reader:
        started = reader.post(
            "/v1/claims/search",
            json={
                "person_id": fictional_backup.person_id,
                "hypothesis": fictional_backup.hypothesis,
            },
        )
        assert started.status_code == 202, started.text
        events = []
        with reader.stream("GET", started.json()["stream_url"]) as stream:
            assert stream.status_code == 200
            for line in stream.iter_lines():
                if line.startswith("event: "):
                    events.append(line.removeprefix("event: "))
                if events[-1:] == ["done"]:
                    break
        person = reader.get(f"/personne/{fictional_backup.person_id}")
        metrics = reader.get("/metrics")

    # No key of the LLM on this server: the passages come unclassified, then the end.
    assert "passage_classified" in events
    assert events[-1] == "done"
    assert person.status_code == 200
    assert "Personne A" in person.text
    assert metrics.status_code == 404


def test_the_restored_database_is_at_the_last_migration(
    server: Server, fictional_backup: Backup
) -> None:
    current = _ok(compose(
        server.env, "exec", "-T", "db", "psql", "-U", "paroles", "-d", "paroles", "-tAc",
        "SELECT version_num FROM alembic_version", shell=SHELL,
    )).strip()  # fmt: skip

    assert current == ScriptDirectory.from_config(alembic_config("unused")).get_current_head()
    assert "Data up to " in server.restored
    assert "Persons: 2," in server.restored


# The API holds the model of the queries and, since S32, the NLI model in memory: what it takes,
# once a search has loaded them, goes into the sizing of the server (docs/ops/deploy.md). Measured:
# 2.9 GiB with the embedder alone (S17), 3.6 GiB with the NLI model (S32).
def test_the_api_stays_under_its_memory_limit(server: Server) -> None:
    container = _ok(compose(server.env, "ps", "--quiet", "api", shell=SHELL)).strip()
    stats = _ok(docker("stats", "--no-stream", "--format", "{{json .}}", container))
    usage = json.loads(stats)["MemUsage"]
    print(f"API memory after a search: {usage}")  # noqa: T201 (recorded in the output of the run)

    used, limit = (_gib(part) for part in usage.split(" / "))
    assert limit == 5
    assert used < 0.9 * limit


def _gib(size: str) -> float:
    number, unit = re.fullmatch(r"([\d.]+)(\w+)", size.strip()).groups()  # type: ignore[union-attr]  # docker's format
    return float(number) * {"KiB": 1 / 1024**2, "MiB": 1 / 1024, "GiB": 1.0}[unit]
