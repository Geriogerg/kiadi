# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stored stance judgments, the ledger of LLM spending (roadmap S10, migrations 0013, 0014) and
readers' feedback on a label (roadmap S12, migration 0020)."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, literal, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db.models import (
    ClaimQueryRow,
    LlmUsageRow,
    PassageRow,
    PersonRow,
    StanceFeedbackReviewRow,
    StanceFeedbackRow,
    StanceJudgmentRow,
)
from paroles.domain.enums import FeedbackOutcome, StanceFlag, StanceLabel
from paroles.domain.errors import NotFoundError
from paroles.domain.feedback import FeedbackCase, FeedbackReview
from paroles.domain.ids import PassageId, StatementId, UserId
from paroles.domain.moderation import DeskCursor
from paroles.domain.stance import JudgmentKey, LlmDayCost, LlmSpending, Span, StanceResult

_KEY = ("passage_id", "hypothesis_hash", "engine", "engine_version", "prompt_version")


def _result(row: StanceJudgmentRow) -> StanceResult:
    start, end = row.evidence_char_start, row.evidence_char_end
    return StanceResult(
        label=row.label,
        flags=tuple(StanceFlag(flag) for flag in row.flags),
        confidence=row.confidence,
        evidence=None if start is None or end is None else Span(start, end),
    )


class SqlStanceJudgmentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_many(
        self, passage_ids: Sequence[PassageId], key: JudgmentKey
    ) -> Mapping[PassageId, StanceResult]:
        if not passage_ids:
            return {}
        rows = await self._session.scalars(
            select(StanceJudgmentRow).where(
                StanceJudgmentRow.passage_id.in_(passage_ids),
                StanceJudgmentRow.hypothesis_hash == key.hypothesis_hash,
                StanceJudgmentRow.engine == key.engine,
                StanceJudgmentRow.engine_version == key.engine_version,
                StanceJudgmentRow.prompt_version == key.prompt_version,
            )
        )
        return {PassageId(row.passage_id): _result(row) for row in rows}

    async def add(self, passage_id: PassageId, key: JudgmentKey, result: StanceResult) -> None:
        """Store a judgment; the first one stays. A passage deleted meanwhile (its statement cut
        again) gets none, without failing the transaction that records what the call cost: the
        lock waits for a deletion in flight, then finds the passage gone."""
        alive = await self._session.scalar(
            select(PassageRow.id)
            .where(PassageRow.id == passage_id)
            .with_for_update(read=True, key_share=True)  # FOR KEY SHARE: only a deletion waits
        )
        if alive is None:
            return
        evidence = result.evidence
        await self._session.execute(
            insert(StanceJudgmentRow)
            .values(
                passage_id=passage_id,
                hypothesis_hash=key.hypothesis_hash,
                engine=key.engine,
                engine_version=key.engine_version,
                prompt_version=key.prompt_version,
                label=result.label,
                flags=[str(flag) for flag in result.flags],
                confidence=result.confidence,
                evidence_char_start=None if evidence is None else evidence.start,
                evidence_char_end=None if evidence is None else evidence.end,
            )
            .on_conflict_do_nothing(index_elements=list(_KEY))
        )


class SqlStanceFeedbackRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_judgment(self, passage_id: PassageId, key: JudgmentKey) -> UUID | None:
        """The judgment's id, locked FOR NO KEY UPDATE: another feedback on the same label
        waits for this transaction, a new feedback row (FOR KEY SHARE on its label) does not."""
        found: UUID | None = await self._session.scalar(
            select(StanceJudgmentRow.id)
            .where(
                StanceJudgmentRow.passage_id == passage_id,
                StanceJudgmentRow.hypothesis_hash == key.hypothesis_hash,
                StanceJudgmentRow.engine == key.engine,
                StanceJudgmentRow.engine_version == key.engine_version,
                StanceJudgmentRow.prompt_version == key.prompt_version,
            )
            .with_for_update(key_share=True)
        )
        return found

    async def count(self, judgment_id: UUID) -> int:
        counted = await self._session.scalar(
            select(func.count())
            .select_from(StanceFeedbackRow)
            .where(StanceFeedbackRow.stance_judgment_id == judgment_id)
        )
        return int(counted or 0)

    async def add(
        self, judgment_id: UUID, suggested_label: StanceLabel, comment: str | None
    ) -> None:
        self._session.add(
            StanceFeedbackRow(
                stance_judgment_id=judgment_id, suggested_label=suggested_label, comment=comment
            )
        )
        await self._session.flush()

    async def page(
        self, *, after: DeskCursor | None, limit: int, outcome: FeedbackOutcome | None
    ) -> Sequence[FeedbackCase]:
        query = _cases()
        reviewed = StanceFeedbackReviewRow
        query = query.where(
            reviewed.feedback_id.is_(None) if outcome is None else reviewed.outcome == outcome
        )
        if after is not None:
            query = query.where(
                tuple_(StanceFeedbackRow.created_at, StanceFeedbackRow.id)
                > tuple_(literal(after.created_at), literal(after.id))
            )
        found = await self._session.execute(
            query.order_by(StanceFeedbackRow.created_at, StanceFeedbackRow.id).limit(limit)
        )
        return [_case(row) for row in found]

    async def review(
        self, feedback_id: UUID, outcome: FeedbackOutcome, reviewer: UserId
    ) -> FeedbackReview | None:
        columns = StanceFeedbackReviewRow.__table__.c
        write = (
            insert(StanceFeedbackReviewRow)
            .from_select(
                ["feedback_id", "outcome", "reviewed_by"],
                select(
                    StanceFeedbackRow.id,
                    literal(outcome, columns.outcome.type),
                    literal(reviewer, columns.reviewed_by.type),
                ).where(StanceFeedbackRow.id == feedback_id),
            )
            .on_conflict_do_nothing(index_elements=["feedback_id"])
            .returning(StanceFeedbackReviewRow.reviewed_at)
        )
        try:
            async with self._session.begin_nested():
                reviewed_at: datetime | None = await self._session.scalar(write)
        except IntegrityError:  # its label went (a new cut) while the review was written
            raise NotFoundError(f"no feedback {feedback_id}") from None
        if reviewed_at is not None:
            return FeedbackReview(outcome, reviewer, reviewed_at)
        if await self._session.get(StanceFeedbackRow, feedback_id) is None:
            raise NotFoundError(f"no feedback {feedback_id}")
        return None

    async def erase_comment(self, feedback_id: UUID) -> bool:
        erased = await self._session.scalar(select(func.erase_feedback_comment(feedback_id)))
        return bool(erased)

    async def count_unreviewed(self) -> int:
        counted = await self._session.scalar(
            select(func.count())
            .select_from(StanceFeedbackRow)
            .outerjoin(
                StanceFeedbackReviewRow,
                StanceFeedbackReviewRow.feedback_id == StanceFeedbackRow.id,
            )
            .where(StanceFeedbackReviewRow.feedback_id.is_(None))
        )
        return int(counted or 0)


def _cases() -> Select[Any]:
    """Each feedback with its label, the passage and who spoke, its review if any, and the
    normalized hypothesis of a stored search of that person under the label's hash (every
    search under one hash has the same normalized form)."""
    stored = (
        select(ClaimQueryRow.hypothesis_norm)
        .where(
            ClaimQueryRow.person_id == PassageRow.person_id,
            ClaimQueryRow.hypothesis_hash == StanceJudgmentRow.hypothesis_hash,
        )
        .limit(1)
        .scalar_subquery()
    )
    return (
        select(
            StanceFeedbackRow,
            StanceJudgmentRow,
            PassageRow.text,
            PassageRow.language,
            PassageRow.visibility,
            PassageRow.statement_id,
            PersonRow.display_name,
            stored.label("hypothesis"),
            StanceFeedbackReviewRow,
        )
        .join(StanceJudgmentRow, StanceJudgmentRow.id == StanceFeedbackRow.stance_judgment_id)
        .join(PassageRow, PassageRow.id == StanceJudgmentRow.passage_id)
        .join(PersonRow, PersonRow.id == PassageRow.person_id)
        .outerjoin(
            StanceFeedbackReviewRow, StanceFeedbackReviewRow.feedback_id == StanceFeedbackRow.id
        )
    )


def _case(row: Sequence[Any]) -> FeedbackCase:
    """A row of ``_cases()``, in its order."""
    feedback, judgment, text, language, visibility, statement_id, name, stored, review = row
    return FeedbackCase(
        id=feedback.id,
        created_at=feedback.created_at,
        shown=judgment.label,
        engine=judgment.engine,
        engine_version=judgment.engine_version,
        prompt_version=judgment.prompt_version,
        suggested=feedback.suggested_label,
        comment=feedback.comment,
        passage_id=PassageId(judgment.passage_id),
        passage_text=text,
        language=language,
        visibility=visibility,
        statement_id=StatementId(statement_id),
        person_name=name,
        hypothesis=stored,
        review=None
        if review is None
        else FeedbackReview(review.outcome, UserId(review.reviewed_by), review.reviewed_at),
    )


class SqlLlmUsageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, spending: LlmSpending) -> None:
        usage = spending.usage
        self._session.add(
            LlmUsageRow(
                purpose=spending.purpose,
                engine=spending.engine,
                engine_version=spending.engine_version,
                prompt_version=spending.prompt_version,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                attempts=usage.attempts,
                cost_eur=Decimal(str(usage.cost_eur)),
                outcome=spending.outcome,
            )
        )
        await self._session.flush()

    async def spent_since(self, since: datetime) -> float:
        # created_at is now(), the start of the writing transaction: each call is recorded in a
        # transaction of its own, so a row lands in the month its call ended in.
        total = await self._session.scalar(
            select(func.coalesce(func.sum(LlmUsageRow.cost_eur), 0)).where(
                LlmUsageRow.created_at >= since
            )
        )
        return float(total or 0)

    async def by_day(self, since: datetime, until: datetime) -> list[LlmDayCost]:
        day = func.date(func.timezone("UTC", LlmUsageRow.created_at))
        rows = await self._session.execute(
            select(
                day,
                LlmUsageRow.purpose,
                LlmUsageRow.engine_version,
                func.count(),
                func.sum(LlmUsageRow.input_tokens),
                func.sum(LlmUsageRow.output_tokens),
                func.sum(LlmUsageRow.cost_eur),
            )
            .where(LlmUsageRow.created_at >= since, LlmUsageRow.created_at < until)
            .group_by(day, LlmUsageRow.purpose, LlmUsageRow.engine_version)
            .order_by(day, LlmUsageRow.purpose, LlmUsageRow.engine_version)
        )
        return [
            LlmDayCost(
                day=found,
                purpose=purpose,
                model=model,
                calls=calls,
                input_tokens=int(tokens_in),
                output_tokens=int(tokens_out),
                cost_eur=float(euros),
            )
            for found, purpose, model, calls, tokens_in, tokens_out, euros in rows
        ]
