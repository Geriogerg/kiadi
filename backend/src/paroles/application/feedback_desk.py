# SPDX-License-Identifier: AGPL-3.0-or-later
"""The moderators' desk of readers' feedback on stance labels (roadmap S25c, ADR-0036).

A reader who finds a label wrong says so ("Ce classement me semble faux", S12), anonymously. A
moderator reads each feedback with the label it disagrees with, and reviews it once: kept for
the evaluation (the maintainer may make a case of the passage and a corrected label, never of
the reader's words), or dismissed, which erases its comment at once. Nobody is told: the reader
left no address. A review is no moderation decision: it changes nothing anyone reads.
"""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from paroles.application.review_contributions import QUEUE_PAGE, current_moderator
from paroles.domain.entities import AppUser
from paroles.domain.enums import FeedbackOutcome
from paroles.domain.errors import ConflictError
from paroles.domain.feedback import FeedbackCase, FeedbackReview
from paroles.domain.moderation import DeskCursor
from paroles.ports.repositories import UnitOfWork

# The audit log names the feedback, never what its reader wrote.
AUDIT_TARGET = "stance_feedback"


@dataclass(frozen=True, slots=True)
class FeedbackPage:
    """A page of the desk; where the next one starts."""

    items: tuple[FeedbackCase, ...]
    next_cursor: str | None


class FeedbackDesk:
    """Readers' feedback, as the moderators read and review it on the site (S25c)."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def page(
        self,
        moderator: AppUser,
        *,
        outcome: FeedbackOutcome | None = None,
        cursor: str | None = None,
        limit: int = QUEUE_PAGE,
    ) -> FeedbackPage:
        """The feedback no moderator reviewed yet (``outcome`` ``None``), or the feedback
        reviewed so, oldest first, from ``cursor``.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            InvalidCursorError: If ``cursor`` is not one this server wrote.
        """
        after = None if cursor is None else DeskCursor.decode(cursor)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await uow.stance_feedback.page(after=after, limit=limit + 1, outcome=outcome)
        shown = tuple(found[:limit])
        last = shown[-1] if len(found) > limit else None
        return FeedbackPage(
            shown,
            None if last is None else DeskCursor(0, last.created_at, last.id).encode(),
        )

    async def review(
        self, moderator: AppUser, feedback_id: UUID, outcome: FeedbackOutcome
    ) -> FeedbackReview:
        """Review the feedback once; a dismissed one loses its comment in the same transaction.
        Both are recorded in the audit log, with the outcome and never the comment.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such feedback (purged, or gone with its label).
            ConflictError: If it was reviewed already.
        """
        async with self._uow_factory() as uow:
            reviewer = await current_moderator(uow, moderator)
            review = await uow.stance_feedback.review(feedback_id, outcome, reviewer.id)
            if review is None:
                raise ConflictError(f"the feedback {feedback_id} is reviewed already")
            await uow.audit.record(
                "feedback.reviewed",
                actor_id=reviewer.id,
                target_type=AUDIT_TARGET,
                target_id=feedback_id,
                details={"outcome": outcome.value},
            )
            if outcome is FeedbackOutcome.DISMISSED and await uow.stance_feedback.erase_comment(
                feedback_id
            ):
                await uow.audit.record(
                    "feedback.comment_erased",
                    actor_id=reviewer.id,
                    target_type=AUDIT_TARGET,
                    target_id=feedback_id,
                )
            await uow.commit()
        return review
