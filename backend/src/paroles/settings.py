# SPDX-License-Identifier: AGPL-3.0-or-later
"""Application configuration, the only place where environment variables are read."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["dev", "test", "prod"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """Typed settings loaded from ``PAROLES_*`` environment variables, then from a ``.env`` file.

    The ``.env`` file lives at the repository root; it is looked up from the current directory
    and from its parent, so commands work from both the root and ``backend/``.
    """

    model_config = SettingsConfigDict(
        env_prefix="PAROLES_",
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Environment = "dev"
    database_url: SecretStr
    # Optional connection as the restricted `paroles_app` role, used by the API and the
    # worker. Migrations and admin commands always use `database_url` (the owner).
    app_database_url: SecretStr | None = None
    log_level: LogLevel = "INFO"
    api_cors_origins: list[str] = []


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, built once."""
    return Settings()
