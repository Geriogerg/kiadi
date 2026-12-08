# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stream locks on PostgreSQL (roadmap R07): one holder per search, across processes.

Each holder takes its own connection, as two processes would. No sleep orders the holders: they
signal with events; a short wait only checks that something did NOT happen.
"""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from paroles.adapters.db.locks import PgStreamLocks
from paroles.domain.ids import ClaimQueryId

pytestmark = pytest.mark.integration

# How long a holder that should wait is watched: it must not get in meanwhile.
STILL_WAITING_S = 0.3
# How long a holder that should get in may take: generous, it is not a latency measure.
GETS_IN_S = 5.0


@pytest.fixture
async def async_engine(app_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(app_url)
    yield engine
    await engine.dispose()


class Holder:
    """Holds the lock of a search until told to let go; says when it got in."""

    def __init__(self, locks: PgStreamLocks, query_id: ClaimQueryId) -> None:
        self.locks = locks
        self.query_id = query_id
        self.inside = asyncio.Event()
        self.release = asyncio.Event()
        self.task = asyncio.create_task(self._hold())

    async def _hold(self) -> None:
        async with self.locks.hold(self.query_id):
            self.inside.set()
            await self.release.wait()

    async def gets_in(self) -> bool:
        try:
            await asyncio.wait_for(asyncio.shield(self.inside.wait()), GETS_IN_S)
        except TimeoutError:
            return False
        return True

    async def still_waits(self) -> bool:
        try:
            await asyncio.wait_for(asyncio.shield(self.inside.wait()), STILL_WAITING_S)
        except TimeoutError:
            return True
        return False

    async def let_go(self) -> None:
        self.release.set()
        await self.task


def search_id() -> ClaimQueryId:
    return ClaimQueryId(uuid4())


async def test_a_second_holder_of_a_search_waits_for_the_first(
    async_engine: AsyncEngine,
) -> None:
    locks = PgStreamLocks(async_engine, poll_s=0.01)
    query_id = search_id()
    first = Holder(locks, query_id)
    assert await first.gets_in()

    second = Holder(locks, query_id)

    assert await second.still_waits()
    await first.let_go()
    assert await second.gets_in()
    await second.let_go()


async def test_two_searches_do_not_wait_for_each_other(async_engine: AsyncEngine) -> None:
    locks = PgStreamLocks(async_engine, poll_s=0.01)
    first = Holder(locks, search_id())
    assert await first.gets_in()

    other = Holder(locks, search_id())

    assert await other.gets_in()
    await other.let_go()
    await first.let_go()


async def test_a_cancelled_holder_or_waiter_leaves_the_search_free(
    async_engine: AsyncEngine,
) -> None:
    # A stream closed by its client is cancelled, inside the lock or waiting for it: neither
    # may leave the lock taken, on a connection back in the pool.
    locks = PgStreamLocks(async_engine, poll_s=0.01)
    query_id = search_id()
    holder = Holder(locks, query_id)
    assert await holder.gets_in()
    waiter = Holder(locks, query_id)
    assert await waiter.still_waits()

    waiter.task.cancel()
    holder.task.cancel()
    await asyncio.gather(waiter.task, holder.task, return_exceptions=True)

    after = Holder(locks, query_id)
    assert await after.gets_in()
    await after.let_go()


@pytest.fixture
async def small_pool(app_url: str) -> AsyncIterator[AsyncEngine]:
    """Two connections, and a short wait for one: a starved pool fails fast."""
    engine = create_async_engine(app_url, pool_size=2, max_overflow=0, pool_timeout=2)
    yield engine
    await engine.dispose()


async def work(engine: AsyncEngine) -> None:
    """What a stream does with the database while it holds the lock (cache, ledger)."""
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


# Review of R07 (M1): every holder and every waiter kept a connection of the pool, so a few streams
# took them all and none could do its own work.
async def test_a_waiter_keeps_no_connection_between_its_tries(small_pool: AsyncEngine) -> None:
    locks = PgStreamLocks(small_pool, poll_s=0.01, holders=2)
    query_id = search_id()
    holder = Holder(locks, query_id)
    assert await holder.gets_in()
    waiter = Holder(locks, query_id)
    assert await waiter.still_waits()

    await work(small_pool)  # the holder's work finds a connection

    await holder.let_go()
    assert await waiter.gets_in()
    await waiter.let_go()


async def test_holders_never_take_every_connection_of_the_pool(small_pool: AsyncEngine) -> None:
    locks = PgStreamLocks(small_pool, poll_s=0.01, holders=1)

    async def stream() -> None:
        async with locks.hold(search_id()):
            await work(small_pool)

    await asyncio.wait_for(asyncio.gather(*(stream() for _ in range(3))), GETS_IN_S * 2)
