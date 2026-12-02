# SPDX-License-Identifier: AGPL-3.0-or-later
"""Database liveness check."""

import asyncio

import structlog
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

logger = structlog.get_logger(__name__)

_MAX_ERROR_CHARS = 300


async def database_is_up(engine: AsyncEngine, timeout_s: float = 3.0) -> bool:
    """Return True when a real ``SELECT 1`` succeeds within ``timeout_s`` seconds."""
    try:
        async with asyncio.timeout(timeout_s), engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        logger.warning(
            "database_ping_failed",
            error_type=type(exc).__name__,
            error=str(exc)[:_MAX_ERROR_CHARS],
        )
        return False
    return True
