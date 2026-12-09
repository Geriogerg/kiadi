# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stored notices (roadmap S15, migration 0022)."""

from datetime import datetime

from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db.models import ReportRow
from paroles.domain.enums import ReportStatus
from paroles.domain.ids import ReportId
from paroles.domain.moderation import Report


class SqlReportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, report: Report) -> None:
        self._session.add(
            ReportRow(
                id=report.id,
                target_type=report.target_type,
                target_id=report.target_id,
                category=report.category,
                explanation=report.explanation,
                reporter_name=report.reporter_name,
                reporter_email_encrypted=report.reporter_email_encrypted,
                # A Report is built from a cleaned notice: the declaration was made.
                good_faith_declared=True,
                status=report.status,
                client_fingerprint_hash=report.client_fingerprint_hash,
            )
        )
        await self._session.flush()

    async def mark_acknowledged(self, report_id: ReportId, *, at: datetime) -> bool:
        result = await self._session.execute(
            update(ReportRow)
            .where(ReportRow.id == report_id, ReportRow.status == ReportStatus.RECEIVED)
            .values(status=ReportStatus.ACKNOWLEDGED, acknowledged_at=at)
        )
        return isinstance(result, CursorResult) and result.rowcount == 1
