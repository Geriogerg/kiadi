# SPDX-License-Identifier: AGPL-3.0-or-later
"""Locks across processes, on PostgreSQL advisory locks (roadmap R07)."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from paroles.domain.ids import ClaimQueryId

# A transaction-level lock on the 64-bit hash of the search: the prefix keeps it apart from the
# clients' locks (``ClaimQueryRepository.lock_client``).
_TRY = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")


class PgStreamLocks:
    """One holder per search at a time, across every process of the application.

    The lock belongs to a transaction that does nothing else, on a connection of its own: the
    end of the transaction releases it, whatever ends it (the block, a cancellation, a lost
    connection), so a connection never goes back to the pool still holding it. The lock is
    tried every ``poll_s`` rather than waited for in the server (the holder may be another
    process, which no asyncio.Event reaches): a waiter that is cancelled leaves nothing behind.

    A holder keeps its connection while it holds the lock, and does its own work on others: at
    most ``holders`` hold at once in the process (keep it under the pool's size), and a waiter
    takes a connection only for each try. Otherwise a few streams would take every connection
    and wait for one forever (review of R07).
    """

    def __init__(self, engine: AsyncEngine, *, poll_s: float = 0.05, holders: int = 4) -> None:
        self._engine = engine
        self._poll_s = poll_s
        self._holders = asyncio.Semaphore(holders)

    @asynccontextmanager
    async def hold(self, query_id: ClaimQueryId) -> AsyncIterator[None]:
        params = {"key": f"claim_stream:{query_id}"}
        while True:
            async with AsyncExitStack() as held:
                await held.enter_async_context(self._holders)
                connection = await held.enter_async_context(self._engine.begin())
                if (await connection.execute(_TRY, params)).scalar_one():
                    yield
                    return
            # Not this time: the slot and the connection go back until the next try.
            await asyncio.sleep(self._poll_s)
