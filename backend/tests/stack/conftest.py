# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers of the tests that build and run the production images (roadmap S17, ``make test-stack``).

The images are built by the Docker CLI (BuildKit): the Dockerfiles use cache mounts and named
contexts, which the builder of testcontainers does not know.
"""

import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.network import Network

ROOT = Path(__file__).resolve().parents[3]
POSTGRES_IMAGE = "pgvector/pgvector:pg18"
PROD_COMPOSE = ROOT / "docker-compose.prod.yml"
ENV_TEMPLATE = ROOT / "deploy" / "env.example"
PROJECT = "paroles-stack-test"
DOCKER = shutil.which("docker")


def docker(*args: str, timeout: float = 1800) -> subprocess.CompletedProcess[str]:
    """Run the Docker CLI from the repository root; never raises on a failed command."""
    assert DOCKER is not None, "the stack tests need the docker command"
    return subprocess.run(  # noqa: S603 (arguments are written by the tests)
        [DOCKER, *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout, check=False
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


def compose(env: Path, *args: str, timeout: float = 1800) -> subprocess.CompletedProcess[str]:
    """``docker compose`` on the production file, with ``env`` as the server's ``.env``."""
    return docker(
        "compose", "--file", str(PROD_COMPOSE), "--env-file", str(env),
        "--project-name", PROJECT, *args, timeout=timeout,
    )  # fmt: skip


@pytest.fixture(scope="module")
def network() -> Iterator[Network]:
    with Network() as created:
        yield created


@pytest.fixture(scope="module")
def database(network: Network) -> Iterator[PostgresContainer]:
    """An empty PostgreSQL 18 reached as ``db`` on ``network``, owner ``paroles``."""
    container = PostgresContainer(
        POSTGRES_IMAGE, username="paroles", password="stack-test-only", dbname="paroles"
    )
    container.with_network(network).with_network_aliases("db")
    with container:
        yield container
