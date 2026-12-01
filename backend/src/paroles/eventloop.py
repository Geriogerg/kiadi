# SPDX-License-Identifier: AGPL-3.0-or-later
"""Event loop selection for code that starts its own loop (CLI, migrations)."""

import asyncio
import sys
from collections.abc import Coroutine
from typing import Any


def new_event_loop() -> asyncio.AbstractEventLoop:
    """Return a loop that async psycopg can use.

    On Windows the default ``ProactorEventLoop`` is not supported by psycopg's async mode.
    """
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else asyncio.new_event_loop
    return factory()


def run[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """Run ``coroutine`` to completion on a suitable event loop, like ``asyncio.run``."""
    return asyncio.run(coroutine, loop_factory=new_event_loop)
