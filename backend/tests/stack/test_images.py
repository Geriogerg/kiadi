# SPDX-License-Identifier: AGPL-3.0-or-later
"""The production images, built as the server gets them (roadmap S17)."""

import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.network import Network

from .conftest import build, compose, docker, env_file

pytestmark = pytest.mark.stack

API_IMAGE = "paroles-api:stack-test"
OWNER_URL = "postgresql+psycopg://paroles:stack-test-only@db:5432/paroles"
APP_URL = "postgresql+psycopg://paroles_app:stack-test-app@db:5432/paroles"


@pytest.fixture(scope="module")
def api_image() -> str:
    build("backend", API_IMAGE)
    return API_IMAGE


# The migrate service runs these three commands; the API then needs its model with no network
# (the server runs offline, HF_HUB_OFFLINE=1) and runs as a user that is not root.
def test_the_backend_image_migrates_and_embeds_offline_as_its_own_user(
    api_image: str, network: Network, database: PostgresContainer
) -> None:
    migrate = docker(
        "run", "--rm", "--network", network.name,
        "--env", f"PAROLES_DATABASE_URL={OWNER_URL}",
        "--env", f"PAROLES_APP_DATABASE_URL={APP_URL}",
        api_image, "sh", "-c",
        "alembic upgrade head && paroles admin enable-app-role && paroles admin seed",
    )  # fmt: skip
    assert migrate.returncode == 0, (migrate.stdout + migrate.stderr)[-4000:]

    warm = docker("run", "--rm", "--network", "none", api_image, "paroles", "index", "warm-up")
    assert warm.returncode == 0, (warm.stdout + warm.stderr)[-4000:]
    assert "Embedder ready: " in warm.stdout

    user = docker("run", "--rm", "--network", "none", api_image, "id", "-u")
    assert user.stdout.strip() == "10001"


# The site calls the API on its own origin, through the proxy: built with an API address, its
# policy would refuse the calls and its code would call the reader's own machine.
def test_the_web_image_calls_the_api_on_its_own_origin(tmp_path: Path) -> None:
    env = env_file(
        tmp_path / "prod.env",
        PAROLES_VERSION="stack-test",
        SITE_PUBLISHER="Éditeur fictif de test",
        SITE_PUBLICATION_DIRECTOR="Directeur fictif",
        SITE_HOST="Hébergeur fictif",
        SITE_CONTACT_EMAIL="contact@example.org",
    )
    built = compose(env, "build", "web")
    assert built.returncode == 0, (built.stdout + built.stderr)[-4000:]

    name = f"paroles-web-stack-test-{uuid4().hex[:8]}"
    started = docker("run", "--detach", "--rm", "--name", name, "--publish", "127.0.0.1::3000",
                     "paroles-web:stack-test")  # fmt: skip
    assert started.returncode == 0, started.stderr
    try:
        port = docker("port", name, "3000").stdout.strip().rsplit(":", 1)[1]
        page = _first_answer(f"http://127.0.0.1:{port}/mentions-legales")
        policy = dict(
            directive.strip().split(" ", 1)
            for directive in page.headers["content-security-policy"].split(";")
        )
        assert policy["connect-src"] == "'self'"
        assert "Éditeur fictif de test" in page.text
        found = docker("exec", name, "grep", "-rl", "127.0.0.1:8000", "/app")
        assert found.stdout == "", found.stdout
    finally:
        docker("stop", name)


def _first_answer(url: str) -> httpx.Response:
    for _ in range(120):
        try:
            return httpx.get(url, timeout=5)
        except httpx.TransportError:
            time.sleep(0.5)
    pytest.fail(f"{url} never answered")
