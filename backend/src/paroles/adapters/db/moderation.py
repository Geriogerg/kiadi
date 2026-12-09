# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stored notices and decisions of moderators (roadmap S15, migrations 0022 to 0024)."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import case, func, select, text, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db.models import (
    ModerationActionRow,
    PassageRow,
    ReportRow,
    StatementRow,
)
from paroles.domain.enums import ReportCategory, ReportStatus, ReportTargetType
from paroles.domain.ids import ReportId, StatementId
from paroles.domain.moderation import (
    OPEN_STATUSES,
    PRIORITY_CATEGORIES,
    ModerationAction,
    Report,
)


def _report(row: ReportRow) -> Report:
    return Report(
        id=ReportId(row.id),
        target_type=row.target_type,
        target_id=row.target_id,
        statement_id=None if row.statement_id is None else StatementId(row.statement_id),
        category=row.category,
        explanation=row.explanation,
        reporter_name=row.reporter_name,
        reporter_email_encrypted=row.reporter_email_encrypted,
        status=row.status,
        client_fingerprint_hash=row.client_fingerprint_hash,
        created_at=row.created_at,
        acknowledged_at=row.acknowledged_at,
        decided_at=row.decided_at,
    )


class SqlReportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, report: Report) -> None:
        self._session.add(
            ReportRow(
                id=report.id,
                target_type=report.target_type,
                target_id=report.target_id,
                statement_id=report.statement_id,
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

    async def lock(self, report_id: ReportId) -> Report | None:
        row = await self._session.get(
            ReportRow, report_id, with_for_update=True, populate_existing=True
        )
        return None if row is None else _report(row)

    async def set_status(
        self, report_id: ReportId, status: ReportStatus, *, decided_at: datetime | None = None
    ) -> None:
        values: dict[str, object] = {"status": status}
        if decided_at is not None:
            values["decided_at"] = decided_at
        await self._session.execute(
            update(ReportRow).where(ReportRow.id == report_id).values(**values)
        )

    async def queue(
        self, *, status: ReportStatus | None = None, category: ReportCategory | None = None
    ) -> Sequence[Report]:
        statuses = OPEN_STATUSES if status is None else (status,)
        query = select(ReportRow).where(ReportRow.status.in_(statuses))
        if category is not None:
            query = query.where(ReportRow.category == category)
        priority = case((ReportRow.category.in_(PRIORITY_CATEGORIES), 0), else_=1)
        rows = await self._session.scalars(
            query.order_by(priority, ReportRow.created_at, ReportRow.id)
        )
        return [_report(row) for row in rows]

    async def lock_client(self, fingerprint: str) -> None:
        # A transaction-level advisory lock, as the one of searches (adapters/db/claims.py)
        # with another seed: a client's notices do not wait for its searches.
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:fingerprint, 1))"),
            {"fingerprint": fingerprint},
        )

    async def recent(self, fingerprint: str, *, since: datetime) -> tuple[int, datetime | None]:
        count, oldest = (
            await self._session.execute(
                select(func.count(), func.min(ReportRow.created_at)).where(
                    ReportRow.client_fingerprint_hash == fingerprint,
                    ReportRow.created_at >= since,
                )
            )
        ).one()
        return int(count), oldest

    async def mark_acknowledged(self, report_id: ReportId, *, at: datetime) -> bool:
        marked = await self._session.execute(
            update(ReportRow)
            .where(ReportRow.id == report_id, ReportRow.acknowledged_at.is_(None))
            .values(acknowledged_at=at)
        )
        # The status follows the review: only a report nobody opened yet becomes acknowledged.
        await self._session.execute(
            update(ReportRow)
            .where(ReportRow.id == report_id, ReportRow.status == ReportStatus.RECEIVED)
            .values(status=ReportStatus.ACKNOWLEDGED)
        )
        return isinstance(marked, CursorResult) and marked.rowcount == 1

    async def pending_acknowledgment(self) -> Sequence[Report]:
        rows = await self._session.scalars(
            select(ReportRow)
            .where(
                ReportRow.acknowledged_at.is_(None),
                ReportRow.status != ReportStatus.ACKNOWLEDGED,
                ReportRow.reporter_email_encrypted.is_not(None),
            )
            .order_by(ReportRow.created_at, ReportRow.id)
        )
        return [_report(row) for row in rows]

    async def target_statement(self, report: Report) -> StatementId | None:
        if report.statement_id is not None:
            return report.statement_id
        if report.target_type is ReportTargetType.PASSAGE:
            query = select(PassageRow.statement_id).where(PassageRow.id == report.target_id)
        else:
            query = select(StatementRow.id).where(StatementRow.id == report.target_id)
        found = await self._session.scalar(query)
        return None if found is None else StatementId(found)


class SqlModerationActionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, action: ModerationAction) -> None:
        self._session.add(
            ModerationActionRow(
                id=action.id,
                report_id=action.report_id,
                # A decision is about a whole statement: its passages follow it.
                target_type=ReportTargetType.STATEMENT.value,
                target_id=action.statement_id,
                action=action.action,
                facts_and_circumstances=action.facts_and_circumstances,
                legal_or_policy_ground=action.legal_or_policy_ground,
                automated=action.automated,
                decided_by=action.decided_by,
            )
        )
        await self._session.flush()
