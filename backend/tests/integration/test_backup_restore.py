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
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import make_url, text
from sqlalchemy.engine import Engine
from testcontainers.community.postgres import PostgresContainer
from tests.integration.conftest import APP_PASSWORD, Sitting
from tests.unit.test_backup_scripts import reference

pytestmark = [pytest.mark.integration, pytest.mark.slow]

ROOT = Path(__file__).resolve().parents[3]
BACKUP_IMAGE = "paroles-backup:stack-test"
DOCKER = shutil.which("docker")
BACKUP_NAME = re.compile(r"paroles-\d{8}T\d{6}Z\.dump\.age")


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
