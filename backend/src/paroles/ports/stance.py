# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stance ports (roadmap S10, docs/02-tech-study.md §2.5): the classifier and what it stores."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from paroles.domain.enums import FeedbackOutcome, StanceLabel
from paroles.domain.feedback import FeedbackCase, FeedbackReview
from paroles.domain.ids import PassageId, UserId
from paroles.domain.moderation import DeskCursor
from paroles.domain.stance import (
    JudgmentKey,
    LlmDayCost,
    LlmSpending,
    StanceInput,
    StanceOutcome,
    StanceResult,
)


class StanceClassifier(Protocol):
    """Labels the relation between one passage and a user's hypothesis, never the person.

    Every judgment it gives is stored with ``engine``, ``engine_version`` and
    ``prompt_version`` (CLAUDE.md, principle 3); they key the cache of ``stance_judgment``.
    """

    @property
    def engine(self) -> str:
        """The family: ``mistral``, ``nli``, ``majority``."""
        ...

    @property
    def engine_version(self) -> str:
        """The exact model: a dated model name, or ``<repository>@<revision>``."""
        ...

    @property
    def prompt_version(self) -> str:
        """``<prompt file>@<short hash>`` of everything that shapes the request."""
        ...

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        """The stance of ``passage`` towards ``hypothesis``: a result or an error code.

        Raises:
            ConfigurationError: If no classification can succeed (a refused key, an unknown
                model): the caller stops instead of failing passage after passage.
        """
        ...

    async def aclose(self) -> None:
        """Release what the classifier holds (connections); nothing for most."""
        ...


class StanceJudgmentRepository(Protocol):
    """The labels already given (``stance_judgment``): a passage is classified once per key."""

    async def get_many(
        self, passage_ids: Sequence[PassageId], key: JudgmentKey
    ) -> Mapping[PassageId, StanceResult]:
        """The judgments of these passages stored under exactly ``key``; the others are absent."""
        ...

    async def add(self, passage_id: PassageId, key: JudgmentKey, result: StanceResult) -> None:
        """Store a judgment. One already stored for the passage under ``key`` is kept; a
        passage that no longer exists gets none, and the transaction goes on."""
        ...


class StanceFeedbackRepository(Protocol):
    """Readers' feedback on stance labels (``stance_feedback``): written once, purged after
    12 months, gone with its label; reviewed once by a moderator (S25c), the review gone with
    it."""

    async def lock_judgment(self, passage_id: PassageId, key: JudgmentKey) -> UUID | None:
        """The id of the passage's judgment under exactly ``key``, or ``None``. Holds its lock
        until the transaction ends: the feedbacks of one label are counted and recorded one at
        a time, so two at once cannot both pass the limit."""
        ...

    async def count(self, judgment_id: UUID) -> int:
        """How much feedback the judgment holds."""
        ...

    async def add(
        self, judgment_id: UUID, suggested_label: StanceLabel, comment: str | None
    ) -> None: ...

    async def page(
        self, *, after: DeskCursor | None, limit: int, outcome: FeedbackOutcome | None
    ) -> Sequence[FeedbackCase]:
        """The feedback not reviewed yet (``outcome`` ``None``), or reviewed so, oldest first,
        from just after ``after``."""
        ...

    async def review(
        self, feedback_id: UUID, outcome: FeedbackOutcome, reviewer: UserId
    ) -> FeedbackReview | None:
        """Record the review of a feedback; ``None`` if it was reviewed already (the first
        review stands).

        Raises:
            NotFoundError: If there is no such feedback (purged, or gone with its label).
        """
        ...

    async def erase_comment(self, feedback_id: UUID) -> bool:
        """Erase the comment of a dismissed feedback (the owner's ``erase_feedback_comment``:
        the application role changes no feedback itself); whether there was one to erase."""
        ...

    async def count_unreviewed(self) -> int:
        """How much feedback no moderator has reviewed yet."""
        ...


class LlmUsageRepository(Protocol):
    """The ledger of paid LLM calls (``llm_usage``): rows are only added, never changed."""

    async def add(self, spending: LlmSpending) -> None: ...

    async def spent_since(self, since: datetime) -> float:
        """Euros of the calls recorded at or after ``since``."""
        ...

    async def by_day(self, since: datetime, until: datetime) -> list[LlmDayCost]:
        """What the calls recorded from ``since`` to before ``until`` cost, by UTC day, purpose
        and model, in that order."""
        ...
