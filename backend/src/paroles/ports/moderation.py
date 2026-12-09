# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persistence of notices (roadmap S15). A notice holds personal data: nothing here is a
public read."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from paroles.domain.ids import ReportId
from paroles.domain.moderation import Report


class ReportRepository(Protocol):
    async def add(self, report: Report) -> None: ...

    async def mark_acknowledged(self, report_id: ReportId, *, at: datetime) -> bool:
        """Record that the acknowledgment of a ``received`` report was sent at ``at``.

        False, and nothing written, if the report is not ``received`` (any more).
        """
        ...

    async def pending_acknowledgment(self) -> Sequence[Report]:
        """The ``received`` reports that hold an address, oldest first: their acknowledgment
        did not leave yet."""
        ...
