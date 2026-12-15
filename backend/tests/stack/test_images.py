# SPDX-License-Identifier: AGPL-3.0-or-later
"""The production images, built as the server gets them (roadmap S17)."""

import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.network import Network

from .conftest import build, docker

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
