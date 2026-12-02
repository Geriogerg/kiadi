# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import sys
from collections.abc import Callable, Mapping

import pytest
import structlog

from paroles.settings import get_settings


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
    """psycopg's async mode cannot run on Windows' default ProactorEventLoop."""
    if sys.platform == "win32":
        return {"selector": asyncio.SelectorEventLoop}
    return {"default": asyncio.new_event_loop}


@pytest.fixture(autouse=True)
def _isolate_global_state():
    """Each test starts with fresh cached settings and unconfigured logging."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
