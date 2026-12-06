# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests that load a real embedding model (``ml``): run locally with ``uv run pytest -m ml``."""

from typing import Any

import pytest

from paroles.adapters.ml.embedders import load_embedder
from paroles.settings import Settings

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"


def real_embedder(name: str, device: str = "cpu") -> Any:
    """An embedder at the pinned revision of the settings' defaults, never of a ``.env``."""
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]
    return load_embedder(settings, name=name, device=device)


@pytest.fixture(scope="session")
def embedder_named() -> Any:
    return real_embedder
