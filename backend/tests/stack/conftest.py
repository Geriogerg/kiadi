# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers of the tests that build and run the production images (roadmap S17, ``make test-stack``).

The images are built by the Docker CLI (BuildKit): the Dockerfiles use cache mounts and named
contexts, which the builder of testcontainers does not know.
"""

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.network import Network

ROOT = Path(__file__).resolve().parents[3]
POSTGRES_IMAGE = "pgvector/pgvector:0.8.7-pg18-bookworm"
PROD_COMPOSE = ROOT / "docker-compose.prod.yml"
ENV_TEMPLATE = ROOT / "deploy" / "env.example"
PROJECT = "paroles-stack-test"
DOCKER = shutil.which("docker")


def docker(
    *args: str, timeout: float = 1800, shell: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the Docker CLI from the repository root; never raises on a failed command.
    ``shell``: variables of the shell, which compose reads before its env file."""
    assert DOCKER is not None, "the stack tests need the docker command"
    return subprocess.run(  # noqa: S603 (arguments are written by the tests)
        [DOCKER, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=None if shell is None else os.environ | shell,
    )


def build(context: str, tag: str, *extra: str) -> None:
    built = docker("build", "--tag", tag, *extra, context)
    assert built.returncode == 0, (built.stdout + built.stderr)[-4000:]


def env_file(path: Path, **values: str) -> Path:
    """``deploy/env.example`` with test values. Every placeholder must be given one, and every
    value given must be a setting of the template: the server gets this file, nothing else."""
    lines = []
    for line in ENV_TEMPLATE.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            lines.append(line)
            continue
        key, template = line.split("=", 1)
        value = values.pop(key, template)
        assert not re.fullmatch(r"'?<.*>'?", value), f"{key}: the test gives it no value"
        lines.append(f"{key}={value}")
    assert not values, f"not in deploy/env.example: {sorted(values)}"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def production_env(path: Path, **overrides: str) -> Path:
    """The server's ``.env`` with fictional values (example.org, test-only passwords)."""
    values = {
        "PAROLES_VERSION": "stack-test",
        "SITE_PUBLISHER": "Éditeur fictif de test",
        "SITE_PUBLICATION_DIRECTOR": "Directeur fictif",
        "SITE_HOST": "Hébergeur fictif",
        "SITE_CONTACT_EMAIL": "contact@example.org",
        "SITE_DOMAIN": "paroles.localhost",
        "ACME_EMAIL": "operateur@example.org",
        "STAGING_USER": "relecteur",
        # caddy hash-password --plaintext staging-test-only
        "STAGING_PASSWORD_HASH": "'$2a$14$vB5OBJ08.JeXvacs1PnJq.nY6olDJxZKeSTnpC8BlAYeZ6gATFBSi'",
        "POSTGRES_PASSWORD": "stack-test-only",
        "POSTGRES_APP_PASSWORD": "stack-test-app",
        "PAROLES_FINGERPRINT_SALT": "stack-test-salt",
        "PAROLES_PII_KEY": Fernet.generate_key().decode(),
        "PAROLES_SMTP_HOST": "mail.example.org",
        "PAROLES_MAIL_FROM": "paroles@example.org",
        "PAROLES_ALERT_EMAIL": "operateur@example.org",
        "PAROLES_AUTH_SECRET": "stack-test-account-key",
        # Never used to open a backup: a key of the right form, made of one letter.
        "BACKUP_AGE_RECIPIENT": "age1" + "q" * 58,
        "BACKUP_REMOTE": "/backups",
        "BACKUP_RCLONE_CONFIG": str(_empty(path.parent / "rclone.conf")),
    }
    return env_file(path, **(values | overrides))


def _empty(path: Path) -> Path:
    path.touch()
    return path


def compose(
    env: Path, *args: str, timeout: float = 1800, shell: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """``docker compose`` on the production file, with ``env`` as the server's ``.env``."""
    return docker(
        "compose", "--file", str(PROD_COMPOSE), "--env-file", str(env),
        "--project-name", PROJECT, *args, timeout=timeout, shell=shell,
    )  # fmt: skip


# The tag the production file names (PAROLES_VERSION=stack-test): compose uses the image built
# here and pulls nothing.
API_IMAGE = "ghcr.io/geriogerg/paroles-api:stack-test"
BACKUP_IMAGE = "paroles-backup:stack-test"


@pytest.fixture(scope="session")
def api_image() -> str:
    build("backend", API_IMAGE)
    return API_IMAGE


@pytest.fixture(scope="session")
def backup_image() -> str:
    build("deploy/backup", BACKUP_IMAGE)
    return BACKUP_IMAGE


@pytest.fixture(scope="module")
def network() -> Iterator[Network]:
    with Network() as created:
        yield created


@pytest.fixture(scope="module")
def database(network: Network) -> Iterator[PostgresContainer]:
    """An empty PostgreSQL 18 reached as ``db`` on ``network``, owner ``paroles``."""
    container = PostgresContainer(
        POSTGRES_IMAGE, username="paroles", password="stack-test-only", dbname="paroles"
    ).with_kwargs(shm_size="256m")  # room for parallel queries, as tests/integration/conftest.py
    container.with_network(network).with_network_aliases("db")
    with container:
        yield container
