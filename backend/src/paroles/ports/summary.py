# SPDX-License-Identifier: AGPL-3.0-or-later
"""Summary ports (roadmap S11, ADR-0010): the writer and the stored summaries."""

from collections.abc import Sequence
from typing import Protocol

from paroles.domain.ids import ClaimQueryId
from paroles.domain.summary import StoredSummary, SummaryOutcome, SummaryPassage


class SummaryWriter(Protocol):
    """Writes what the person said on the subject, from the given passages only.

    Every summary it writes is stored with ``engine``, ``engine_version`` and
    ``prompt_version`` (CLAUDE.md, principle 3).
    """

    @property
    def engine(self) -> str: ...

    @property
    def engine_version(self) -> str: ...

    @property
    def prompt_version(self) -> str: ...

    async def write(self, hypothesis: str, passages: Sequence[SummaryPassage]) -> SummaryOutcome:
        """A summary of ``passages`` on ``hypothesis``, checked against them, or an error code.

        Raises:
            ConfigurationError: If no summary can succeed (a refused key, an unknown model).
        """
        ...

    async def aclose(self) -> None:
        """Release what the writer holds (connections)."""
        ...


class ClaimSummaryRepository(Protocol):
    """The summaries of searches (``claim_summary``), one per search, purged with it."""

    async def get(self, query_id: ClaimQueryId) -> StoredSummary | None: ...

    async def find(self, key: str) -> StoredSummary | None:
        """A summary of any search stored under ``key``; None if there is none."""
        ...

    async def add(self, query_id: ClaimQueryId, stored: StoredSummary) -> None:
        """Store the summary of a search; one already stored for it is kept."""
        ...
