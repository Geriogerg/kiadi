# SPDX-License-Identifier: AGPL-3.0-or-later
"""Claim search ports (roadmap S11): the searches as recorded."""

from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol

from paroles.domain.claims import ClaimQuery
from paroles.domain.ids import ClaimQueryId


class ClaimQueryRepository(Protocol):
    """The searches made (``claim_query``), purged after 12 months (S16)."""

    async def add(self, query: ClaimQuery) -> None: ...

    async def get(self, query_id: ClaimQueryId) -> ClaimQuery | None: ...

    async def lock_client(self, fingerprint: str) -> None:
        """Hold the client's lock until the transaction ends: the searches of one client are
        counted and recorded one at a time, so two at once cannot both pass the limit."""
        ...

    async def recent(self, fingerprint: str, *, since: datetime) -> tuple[int, datetime | None]:
        """How many searches the client made at or after ``since``, and when the oldest was.

        A stream the client opened again counts as one more search (roadmap R07): every
        opening of a search but the first.
        """
        ...

    async def add_opening(self, query_id: ClaimQueryId, fingerprint: str) -> None:
        """Record that the client opened the stream of the search."""
        ...

    async def opened(self, query_id: ClaimQueryId) -> bool:
        """Whether the stream of the search was opened before, by anyone."""
        ...


class StreamLocks(Protocol):
    """One stream at a time pays for a search (roadmap R07): another stream of the same search
    waits, then reads what the first one stored instead of paying for it again."""

    def hold(self, query_id: ClaimQueryId) -> AbstractAsyncContextManager[None]:
        """Hold the lock of the search until the block ends, across processes."""
        ...
