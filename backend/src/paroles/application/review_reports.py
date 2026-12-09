# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a moderator reads of the notices (roadmap S15)."""

from collections.abc import Callable, Sequence

from paroles.domain.enums import ReportCategory, ReportStatus
from paroles.domain.moderation import Report
from paroles.ports.repositories import UnitOfWork


class ReportQueue:
    """The notices to examine. What their senders wrote and who they are is for the reader
    of one notice, not for a list: the caller shows neither."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def run(
        self, *, status: ReportStatus | None = None, category: ReportCategory | None = None
    ) -> Sequence[Report]:
        """The open reports (or those in ``status``), of ``category`` if given: priority
        categories first, then oldest first."""
        async with self._uow_factory() as uow:
            return await uow.reports.queue(status=status, category=category)
