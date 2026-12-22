# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reader's feedback on a stance label: "Ce classement me semble faux" (roadmap S12).

The reader suggests another label and may add a comment. The comment is free text: it is kept
12 months, never public and never logged (docs/legal/retention.md). Since S25c the moderators
read each feedback and review it once (ADR-0036): kept for the evaluation, or dismissed, which
erases its comment at once.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from paroles.domain.enums import FeedbackOutcome, StanceLabel, Visibility
from paroles.domain.errors import InvariantViolationError
from paroles.domain.hypothesis import has_hidden_characters
from paroles.domain.ids import PassageId, StatementId, UserId

# The longest comment, in characters once trimmed.
COMMENT_MAX_CHARS = 500


def clean_comment(comment: str | None) -> str | None:
    """The comment as stored: trimmed, ``None`` when nothing is left.

    Raises:
        InvariantViolationError: If it is longer than ``COMMENT_MAX_CHARS`` or holds a character
            nobody sees. The message never holds the comment.
    """
    if comment is None:
        return None
    if has_hidden_characters(comment):
        raise InvariantViolationError("The comment holds invisible or unassigned characters.")
    trimmed = comment.strip()
    if len(trimmed) > COMMENT_MAX_CHARS:
        raise InvariantViolationError(
            f"The comment must hold at most {COMMENT_MAX_CHARS} characters."
        )
    return trimmed or None


@dataclass(frozen=True, slots=True)
class FeedbackReview:
    """What a moderator made of a feedback, once (S25c)."""

    outcome: FeedbackOutcome
    reviewed_by: UserId
    reviewed_at: datetime


@dataclass(frozen=True, slots=True)
class FeedbackCase:
    """A feedback as the moderators read it (S25c): the label shown and the method that gave it,
    what the reader suggested and wrote, the passage and who spoke, and the hypothesis while a
    search of it is still stored (its normalized form; ``None`` once the searches are purged).
    The passage may be hidden since: a moderator reads it all the same."""

    id: UUID
    created_at: datetime
    shown: StanceLabel
    engine: str
    engine_version: str
    prompt_version: str
    suggested: StanceLabel | None
    comment: str | None
    passage_id: PassageId
    passage_text: str
    language: str
    visibility: Visibility
    statement_id: StatementId
    person_name: str
    hypothesis: str | None
    review: FeedbackReview | None
