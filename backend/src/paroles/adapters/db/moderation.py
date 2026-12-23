# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stored notices, decisions of moderators and requests for a right of reply (roadmap S15,
migrations 0022 to 0025)."""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, func, literal, or_, select, text, tuple_, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from paroles.adapters.db.models import (
    AppealRow,
    AppUserRow,
    ContributionRow,
    ModerationActionRow,
    PassageRow,
    ReportRow,
    RightOfReplyRow,
    StatementRow,
)
from paroles.domain.appeal import Appeal
from paroles.domain.enums import (
    AppealStatus,
    Attestation,
    DecisionTarget,
    ReplyStatus,
    ReportCategory,
    ReportStatus,
    ReportTargetType,
    UserKind,
)
from paroles.domain.errors import AppealRefusal, AppealRefusedError
from paroles.domain.ids import (
    AppealId,
    ContributionId,
    ModerationActionId,
    PersonId,
    ReplyId,
    ReportId,
    StatementId,
    UserId,
)
from paroles.domain.moderation import (
    OPEN_STATUSES,
    PRIORITY_CATEGORIES,
    REPLY_OPEN_STATUSES,
    DeskCursor,
    IdentityCheck,
    ModerationAction,
    PublishedReply,
    Reply,
    Report,
)


class _SqlClientLog:
    """What one client sent through a form, in the table of the form: found by the keyed hash
    of its address and the time it was received."""

    # The two columns, in this order (a pair: a column alone would bind to the repository).
    _client: ClassVar[tuple[InstrumentedAttribute[Any], InstrumentedAttribute[Any]]]
    # The seed of the client's lock: a form does not wait for another, nor for the searches.
    _lock_seed: ClassVar[int]
    # The id of a row and the encrypted address of who sent it (a pair, as above).
    _address: ClassVar[tuple[InstrumentedAttribute[Any], InstrumentedAttribute[Any]]]

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_client(self, fingerprint: str) -> None:
        # A transaction-level advisory lock, as the one of searches (adapters/db/claims.py)
        # with another seed.
        await self._session.execute(
            text(
                "SELECT pg_advisory_xact_lock("
                "hashtextextended(:fingerprint, CAST(:seed AS bigint)))"
            ),
            {"fingerprint": fingerprint, "seed": self._lock_seed},
        )

    async def recent(self, fingerprint: str, *, since: datetime) -> tuple[int, datetime | None]:
        hashed, received = self._client
        count, oldest = (
            await self._session.execute(
                select(func.count(), func.min(received)).where(
                    hashed == fingerprint, received >= since
                )
            )
        ).one()
        return int(count), oldest

    async def encrypted_addresses(self, *, lock: bool) -> Sequence[tuple[UUID, bytes]]:
        row_id, address = self._address
        query = select(row_id, address).where(address.is_not(None)).order_by(row_id)
        rows = await self._session.execute(query.with_for_update() if lock else query)
        return [(found, bytes(stored)) for found, stored in rows]

    async def set_encrypted_address(self, row_id: UUID, stored: bytes) -> None:
        key, address = self._address
        await self._session.execute(
            update(key.class_).where(key == row_id).values({address.key: stored})
        )


def _about(*statement_ids: StatementId) -> ColumnElement[bool]:
    """The reports about these statements or one of their passages; one received before its
    statement was kept is found by what it names."""
    ids = list(statement_ids)
    passages = select(PassageRow.id).where(PassageRow.statement_id.in_(ids))
    return or_(
        ReportRow.statement_id.in_(ids),
        and_(
            ReportRow.statement_id.is_(None),
            or_(
                and_(
                    ReportRow.target_type == ReportTargetType.STATEMENT,
                    ReportRow.target_id.in_(ids),
                ),
                and_(
                    ReportRow.target_type == ReportTargetType.PASSAGE,
                    ReportRow.target_id.in_(passages),
                ),
            ),
        ),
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
        decision_id=None if row.decision_id is None else ModerationActionId(row.decision_id),
        decision_sent_at=row.decision_sent_at,
    )


class SqlReportRepository(_SqlClientLog):
    _client = (ReportRow.client_fingerprint_hash, ReportRow.created_at)
    _lock_seed = 1
    _address = (ReportRow.id, ReportRow.reporter_email_encrypted)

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

    async def get(self, report_id: ReportId) -> Report | None:
        row = await self._session.scalar(
            select(ReportRow)
            .where(ReportRow.id == report_id)
            .execution_options(populate_existing=True)
        )
        return None if row is None else _report(row)

    async def lock_for_decision(
        self,
        statement_id: StatementId,
        *,
        open_ones: bool,
        closed_by: ModerationActionId | None = None,
    ) -> Sequence[Report]:
        return await self.lock_for_statements(
            [statement_id], open_ones=open_ones, closed_by=closed_by
        )

    async def lock_for_statements(
        self,
        statement_ids: Collection[StatementId],
        *,
        open_ones: bool,
        closed_by: ModerationActionId | None = None,
    ) -> Sequence[Report]:
        answered = []
        if open_ones and statement_ids:
            answered.append(and_(ReportRow.status.in_(OPEN_STATUSES), _about(*statement_ids)))
        if closed_by is not None:
            answered.append(ReportRow.decision_id == closed_by)
        if not answered:
            return []
        rows = await self._session.scalars(
            select(ReportRow)
            .where(or_(*answered))
            .order_by(ReportRow.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return [_report(row) for row in rows]

    async def about_statement(self, statement_id: StatementId) -> Sequence[Report]:
        return await self.about_statements((statement_id,))

    async def about_statements(self, statement_ids: Collection[StatementId]) -> Sequence[Report]:
        if not statement_ids:
            return []
        rows = await self._session.scalars(
            select(ReportRow)
            .where(_about(*statement_ids))
            .order_by(ReportRow.id)
            .execution_options(populate_existing=True)
        )
        return [_report(row) for row in rows]

    async def close(
        self,
        report_ids: Sequence[ReportId],
        status: ReportStatus,
        *,
        decision_id: ModerationActionId,
        decided_at: datetime,
    ) -> None:
        if not report_ids:
            return
        await self._session.execute(
            update(ReportRow)
            .where(ReportRow.id.in_(report_ids))
            .values(
                status=status,
                decided_at=decided_at,
                decision_id=decision_id,
                decision_sent_at=None,
            )
        )

    async def closed_by(self, decision_id: ModerationActionId) -> Sequence[ReportId]:
        found = await self._session.scalars(
            select(ReportRow.id).where(ReportRow.decision_id == decision_id).order_by(ReportRow.id)
        )
        return [ReportId(each) for each in found]

    async def hold_untold_decision(self, report_id: ReportId) -> Report | None:
        # SKIP LOCKED: whoever holds it tells it, the other moves on.
        row = await self._session.scalar(
            select(ReportRow)
            .where(
                ReportRow.id == report_id,
                ReportRow.decision_id.is_not(None),
                ReportRow.decision_sent_at.is_(None),
            )
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        return None if row is None else _report(row)

    async def mark_decision_sent(self, report_id: ReportId, *, at: datetime) -> bool:
        marked = await self._session.scalar(
            update(ReportRow)
            .where(
                ReportRow.id == report_id,
                ReportRow.decision_id.is_not(None),
                ReportRow.decision_sent_at.is_(None),
            )
            .values(decision_sent_at=at)
            .returning(ReportRow.id)
        )
        return marked is not None

    async def pending_decision_mail(self) -> Sequence[ReportId]:
        found = await self._session.scalars(
            select(ReportRow.id)
            .where(
                ReportRow.decision_id.is_not(None),
                ReportRow.decision_sent_at.is_(None),
                ReportRow.reporter_email_encrypted.is_not(None),
            )
            .order_by(ReportRow.decided_at, ReportRow.id)
        )
        return [ReportId(each) for each in found]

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

    async def count_open(self) -> tuple[int, int]:
        priority = ReportRow.category.in_(PRIORITY_CATEGORIES)
        found = (
            await self._session.execute(
                select(func.count(), func.count().filter(priority)).where(
                    ReportRow.status.in_(OPEN_STATUSES)
                )
            )
        ).one()
        return int(found[0]), int(found[1])

    async def open_page(self, *, after: DeskCursor | None, limit: int) -> Sequence[Report]:
        rank = case((ReportRow.category.in_(PRIORITY_CATEGORIES), 0), else_=1)
        query = select(ReportRow).where(ReportRow.status.in_(OPEN_STATUSES))
        if after is not None:
            query = query.where(
                tuple_(rank, ReportRow.created_at, ReportRow.id)
                > tuple_(literal(after.rank), literal(after.created_at), literal(after.id))
            )
        rows = await self._session.scalars(
            query.order_by(rank, ReportRow.created_at, ReportRow.id).limit(limit)
        )
        return [_report(row) for row in rows]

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
                # A decision is about a whole statement (its passages follow it), a
                # contribution or a report.
                target_type=action.target_type,
                target_id=action.target_id,
                action=action.action,
                facts_and_circumstances=action.facts_and_circumstances,
                legal_or_policy_ground=action.legal_or_policy_ground,
                sent_to_author=action.sent_to_author,
                attestations=sorted(action.attestations),
                automated=action.automated,
                decided_by=action.decided_by,
            )
        )
        await self._session.flush()

    async def get(self, action_id: ModerationActionId) -> ModerationAction | None:
        row = await self._session.get(ModerationActionRow, action_id, populate_existing=True)
        return None if row is None else _decision(row)

    async def hold_untold(self, action_id: ModerationActionId) -> bool:
        # A row lock needs the UPDATE privilege on one column: the role has it on notified_at
        # (migration 0023). SKIP LOCKED: whoever holds it tells it, the other moves on.
        held = await self._session.scalar(
            select(ModerationActionRow.id)
            .where(ModerationActionRow.id == action_id, ModerationActionRow.notified_at.is_(None))
            .with_for_update(skip_locked=True)
        )
        return held is not None

    async def mark_notified(self, action_id: ModerationActionId, *, at: datetime) -> bool:
        # The application role may set this column only (migration 0023).
        marked = await self._session.scalar(
            update(ModerationActionRow)
            .where(ModerationActionRow.id == action_id, ModerationActionRow.notified_at.is_(None))
            .values(notified_at=at)
            .returning(ModerationActionRow.id)
        )
        return marked is not None

    async def pending_notification(self) -> Sequence[ModerationActionId]:
        # The author of a contribution decided, or of the statement a decision is about (S25c).
        found = await self._session.scalars(
            select(ModerationActionRow.id)
            .outerjoin(
                ContributionRow,
                and_(
                    ModerationActionRow.target_type == DecisionTarget.CONTRIBUTION,
                    ContributionRow.id == ModerationActionRow.target_id,
                ),
            )
            .outerjoin(
                StatementRow,
                and_(
                    ModerationActionRow.target_type == DecisionTarget.STATEMENT,
                    StatementRow.id == ModerationActionRow.target_id,
                ),
            )
            .join(
                AppUserRow,
                AppUserRow.id
                == func.coalesce(ContributionRow.contributor_id, StatementRow.contributor_id),
            )
            .where(
                ModerationActionRow.sent_to_author.is_(True),
                ModerationActionRow.notified_at.is_(None),
                AppUserRow.kind == UserKind.HUMAN,
                AppUserRow.deleted_at.is_(None),
                AppUserRow.email_encrypted.is_not(None),
            )
            .order_by(ModerationActionRow.created_at, ModerationActionRow.id)
        )
        return [ModerationActionId(each) for each in found]

    async def on_target(
        self, target_type: DecisionTarget, target_id: UUID
    ) -> Sequence[ModerationAction]:
        rows = await self._session.scalars(
            select(ModerationActionRow)
            .where(
                ModerationActionRow.target_type == target_type,
                ModerationActionRow.target_id == target_id,
            )
            .order_by(ModerationActionRow.created_at, ModerationActionRow.id)
        )
        return [_decision(row) for row in rows]


class SqlAppealRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, appeal: Appeal) -> None:
        row = AppealRow(
            id=appeal.id,
            decision_id=appeal.decision_id,
            contribution_id=appeal.contribution_id,
            appellant_id=appeal.appellant_id,
            explanation=appeal.explanation,
        )
        try:
            # A savepoint: a refused row leaves the rest of the transaction as it was.
            async with self._session.begin_nested():
                self._session.add(row)
        except IntegrityError as error:
            # One appeal per decision, one open per contribution (migration 0039): the lock
            # rule makes the second one wait and see the first, this is only the last guard.
            raise AppealRefusedError(AppealRefusal.ALREADY_APPEALED) from error

    async def of_decision(self, decision_id: ModerationActionId) -> Appeal | None:
        row = await self._session.scalar(
            select(AppealRow).where(AppealRow.decision_id == decision_id)
        )
        return None if row is None else _appeal(row)

    async def answers_an_appeal(self, decision_id: ModerationActionId) -> bool:
        found = await self._session.scalar(
            select(AppealRow.id).where(AppealRow.outcome_id == decision_id)
        )
        return found is not None

    async def latest_of(
        self, contribution_ids: Sequence[ContributionId]
    ) -> Mapping[ContributionId, Appeal]:
        if not contribution_ids:
            return {}
        rows = await self._session.scalars(
            select(AppealRow)
            .where(AppealRow.contribution_id.in_(contribution_ids))
            .order_by(AppealRow.contribution_id, AppealRow.created_at, AppealRow.id)
        )
        return {ContributionId(row.contribution_id): _appeal(row) for row in rows}

    async def lock_open(self, contribution_id: ContributionId) -> Appeal | None:
        row = await self._session.scalar(
            select(AppealRow)
            .where(
                AppealRow.contribution_id == contribution_id,
                AppealRow.status == AppealStatus.OPEN,
            )
            .with_for_update()
        )
        return None if row is None else _appeal(row)

    async def get(self, appeal_id: AppealId) -> Appeal | None:
        row = await self._session.scalar(
            select(AppealRow)
            .where(AppealRow.id == appeal_id)
            .execution_options(populate_existing=True)
        )
        return None if row is None else _appeal(row)

    async def of_appellant(self, appellant_id: UserId) -> Sequence[Appeal]:
        rows = await self._session.scalars(
            select(AppealRow)
            .where(AppealRow.appellant_id == appellant_id)
            .order_by(AppealRow.created_at, AppealRow.id)
        )
        return [_appeal(row) for row in rows]

    async def lock_open_of_appellant(self, appellant_id: UserId) -> Sequence[Appeal]:
        rows = await self._session.scalars(
            select(AppealRow)
            .where(AppealRow.appellant_id == appellant_id, AppealRow.status == AppealStatus.OPEN)
            .order_by(AppealRow.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return [_appeal(row) for row in rows]

    async def count_open_on_statements(self) -> int:
        counted = await self._session.scalar(
            select(func.count())
            .select_from(AppealRow)
            .join(ModerationActionRow, ModerationActionRow.id == AppealRow.decision_id)
            .where(
                AppealRow.status == AppealStatus.OPEN,
                ModerationActionRow.target_type == DecisionTarget.STATEMENT,
            )
        )
        return int(counted or 0)

    async def open_on_statements(self, *, after: DeskCursor | None, limit: int) -> Sequence[Appeal]:
        query = (
            select(AppealRow)
            .join(ModerationActionRow, ModerationActionRow.id == AppealRow.decision_id)
            .where(
                AppealRow.status == AppealStatus.OPEN,
                ModerationActionRow.target_type == DecisionTarget.STATEMENT,
            )
        )
        if after is not None:
            query = query.where(
                tuple_(AppealRow.created_at, AppealRow.id)
                > tuple_(literal(after.created_at), literal(after.id))
            )
        rows = await self._session.scalars(
            query.order_by(AppealRow.created_at, AppealRow.id).limit(limit)
        )
        return [_appeal(row) for row in rows]

    async def save(self, appeal: Appeal) -> None:
        # The application role may change these three columns only (migration 0039).
        await self._session.execute(
            update(AppealRow)
            .where(AppealRow.id == appeal.id)
            .values(
                status=appeal.status, decided_at=appeal.decided_at, outcome_id=appeal.outcome_id
            )
        )


def _appeal(row: AppealRow) -> Appeal:
    return Appeal(
        id=AppealId(row.id),
        decision_id=ModerationActionId(row.decision_id),
        contribution_id=ContributionId(row.contribution_id),
        appellant_id=UserId(row.appellant_id),
        explanation=row.explanation,
        status=row.status,
        created_at=row.created_at,
        decided_at=row.decided_at,
        outcome_id=None if row.outcome_id is None else ModerationActionId(row.outcome_id),
    )


def _decision(row: ModerationActionRow) -> ModerationAction:
    if row.decided_by is None:  # every decision names its moderator (S15)
        raise LookupError("a decision without its moderator")
    return ModerationAction(
        id=ModerationActionId(row.id),
        target_type=row.target_type,
        target_id=row.target_id,
        action=row.action,
        facts_and_circumstances=row.facts_and_circumstances,
        legal_or_policy_ground=row.legal_or_policy_ground,
        decided_by=UserId(row.decided_by),
        report_id=None if row.report_id is None else ReportId(row.report_id),
        sent_to_author=row.sent_to_author,
        attestations=frozenset(Attestation(each) for each in row.attestations),
        automated=row.automated,
        created_at=row.created_at,
        notified_at=row.notified_at,
    )


def _check_to_json(check: IdentityCheck | None) -> dict[str, Any]:
    if check is None:
        return {}
    return {
        "means": check.means,
        "verified_by": str(check.verified_by),
        "verified_at": check.verified_at.isoformat(),
    }


def _check_from_json(stored: dict[str, Any]) -> IdentityCheck | None:
    if not stored:
        return None
    return IdentityCheck(
        means=stored["means"],
        verified_by=UserId(UUID(stored["verified_by"])),
        verified_at=datetime.fromisoformat(stored["verified_at"]),
    )


def _reply(row: RightOfReplyRow) -> Reply:
    if row.target_id is None:  # refused by the database (ck_right_of_reply_target_is_statement)
        raise ValueError(f"the reply {row.id} names no statement")
    return Reply(
        id=ReplyId(row.id),
        statement_id=StatementId(row.target_id),
        person_id=PersonId(row.person_id),
        requester_name=row.requester_name,
        requester_capacity=row.requester_capacity,
        requester_email_encrypted=row.requester_email_encrypted,
        text=row.text,
        status=row.status,
        identity_check=_check_from_json(row.identity_check),
        client_fingerprint_hash=row.client_fingerprint_hash,
        received_at=row.received_at,
        published_at=row.published_at,
        refusal_reason=row.refusal_reason,
        decided_at=row.decided_at,
    )


class SqlReplyRepository(_SqlClientLog):
    _client = (RightOfReplyRow.client_fingerprint_hash, RightOfReplyRow.received_at)
    _lock_seed = 2
    _address = (RightOfReplyRow.id, RightOfReplyRow.requester_email_encrypted)

    async def add(self, reply: Reply) -> None:
        self._session.add(
            RightOfReplyRow(
                id=reply.id,
                person_id=reply.person_id,
                # A reply answers a whole statement.
                target_type=ReportTargetType.STATEMENT.value,
                target_id=reply.statement_id,
                requester_name=reply.requester_name,
                requester_capacity=reply.requester_capacity,
                requester_email_encrypted=reply.requester_email_encrypted,
                text=reply.text,
                status=reply.status,
                client_fingerprint_hash=reply.client_fingerprint_hash,
            )
        )
        await self._session.flush()

    async def lock(self, reply_id: ReplyId) -> Reply | None:
        row = await self._session.get(
            RightOfReplyRow, reply_id, with_for_update=True, populate_existing=True
        )
        return None if row is None else _reply(row)

    async def save(self, reply: Reply) -> None:
        await self._session.execute(
            update(RightOfReplyRow)
            .where(RightOfReplyRow.id == reply.id)
            .values(
                status=reply.status,
                identity_check=_check_to_json(reply.identity_check),
                published_at=reply.published_at,
                refusal_reason=reply.refusal_reason,
                decided_at=reply.decided_at,
            )
        )

    async def count_waiting(self) -> int:
        counted = await self._session.scalar(
            select(func.count())
            .select_from(RightOfReplyRow)
            .where(RightOfReplyRow.status.in_(REPLY_OPEN_STATUSES))
        )
        return int(counted or 0)

    async def queue(self) -> Sequence[Reply]:
        rows = await self._session.scalars(
            select(RightOfReplyRow)
            .where(RightOfReplyRow.status.in_(REPLY_OPEN_STATUSES))
            .order_by(RightOfReplyRow.received_at, RightOfReplyRow.id)
        )
        return [_reply(row) for row in rows]

    async def published_for(self, statement_id: StatementId) -> Sequence[PublishedReply]:
        rows = await self._session.execute(
            select(
                RightOfReplyRow.text,
                RightOfReplyRow.requester_capacity,
                RightOfReplyRow.published_at,
            )
            .where(
                RightOfReplyRow.target_type == ReportTargetType.STATEMENT.value,
                RightOfReplyRow.target_id == statement_id,
                RightOfReplyRow.status == ReplyStatus.PUBLISHED,
            )
            .order_by(RightOfReplyRow.published_at, RightOfReplyRow.id)
        )
        return [
            PublishedReply(text=reply, capacity=capacity, published_at=published_at)
            for reply, capacity, published_at in rows
            if published_at is not None  # always, for a published reply (a CHECK of the table)
        ]
