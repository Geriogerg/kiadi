# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import sys
from collections.abc import Callable, Iterator, Mapping

import pytest
import structlog

from paroles.settings import Settings, get_settings


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
    """psycopg's async mode cannot run on Windows' default ProactorEventLoop."""
    if sys.platform == "win32":
        return {"selector": asyncio.SelectorEventLoop}
    return {"default": asyncio.new_event_loop}


@pytest.fixture(scope="session", autouse=True)
def _ignore_dotenv_files() -> Iterator[None]:
    """Settings never read a .env file during tests, only the variables a test sets.

    A developer's .env (database addresses, the paroles_app password) would otherwise leak into
    the tests, including the commands they run (``paroles registry sync``, Alembic). Session-wide
    and autouse, so it is in place before any other fixture.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(Settings.model_config, "env_file", None)
        yield


@pytest.fixture(autouse=True)
def _isolate_global_state():
    """Each test starts with fresh cached settings and unconfigured logging."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
