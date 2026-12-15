# SPDX-License-Identifier: AGPL-3.0-or-later
"""The migrations read the owner's URL from the settings (``migrations/env.py``), and only they
need it: the containers of the application never get it (roadmap S17)."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from paroles.domain.errors import ConfigurationError
from paroles.settings import Settings

BACKEND_DIR = Path(__file__).resolve().parents[2]
APP_URL = "postgresql+psycopg://paroles_app:unused@127.0.0.1:1/db"


def test_alembic_without_the_owner_url_names_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PAROLES_DATABASE_URL", raising=False)
    without_owner = Settings(_env_file=None, app_database_url=APP_URL)  # type: ignore[arg-type]  # parsed
    monkeypatch.setattr("paroles.settings.get_settings", lambda: without_owner)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["configure_logging"] = False

    # Offline (--sql): the URL is read, and no connection is opened.
    with pytest.raises(ConfigurationError, match="PAROLES_DATABASE_URL is not set") as caught:
        command.upgrade(config, "head", sql=True)

    assert "unused" not in str(caught.value)
