# SPDX-License-Identifier: AGPL-3.0-or-later
"""Application configuration, the only place where environment variables are read."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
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
    # The database owner: migrations, `paroles admin seed` and `paroles admin enable-app-role`.
    database_url: SecretStr
    # The restricted role `paroles_app`: the API, the worker and the imports. Needed by all of
    # them (there is no fallback to the owner); not needed to migrate or to validate files.
    app_database_url: SecretStr | None = None
    log_level: LogLevel = "INFO"
    api_cors_origins: list[str] = []
    # Folder of persons.yaml and publishers.yaml, relative to the current directory (backend/).
    registry_dir: Path = Path("../data/registry")
    # Raw responses of external services (Wikidata), relative to the current directory.
    cache_dir: Path = Path("../data/cache")
    # Public page where an external service can reach the maintainers; sent in the User-Agent
    # of outgoing requests. Never an e-mail address: the repository is public.
    contact_url: str = "https://github.com/Geriogerg/kiadi"
    wikidata_endpoint: str = "https://query.wikidata.org/sparql"
    # A cached Wikidata response is reused for this long; 0 always asks Wikidata.
    wikidata_cache_ttl_hours: int = Field(default=24, ge=0)
    # Limits of an entry file read by `paroles import` (docs/11-format-entree.md §11.2).
    import_max_line_bytes: int = Field(default=1_000_000, ge=1)
    import_max_text_chars: int = Field(default=100_000, ge=1)
    import_max_depth: int = Field(default=5, ge=2)
    import_max_file_bytes: int = Field(default=2 * 1024**3, ge=1)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, built once."""
    return Settings()
