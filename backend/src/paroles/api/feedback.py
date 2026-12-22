# SPDX-License-Identifier: AGPL-3.0-or-later
"""Feedback on a stance label: "Ce classement me semble faux" (roadmap S12).

``POST /v1/stance-feedback`` names a search and one of its passages; the label is the one that
search shows. The comment is never echoed in an error and never logged.
"""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from paroles.api.deps import get_send_feedback, no_index
from paroles.api.errors import problem_responses
from paroles.application.send_stance_feedback import SendStanceFeedback
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import (
    ConflictError,
    FeedbackLimitError,
    InvariantViolationError,
    NotFoundError,
)
from paroles.domain.feedback import COMMENT_MAX_CHARS
from paroles.domain.ids import ClaimQueryId, PassageId

# The longest comment accepted before it is trimmed: bounds the work of reading it.
_RAW_MAX_CHARS = 4 * COMMENT_MAX_CHARS

router = APIRouter(
    prefix="/v1/stance-feedback", tags=["feedback"], dependencies=[Depends(no_index)]
)


class StanceFeedbackIn(BaseModel):
    """A reader finds the label of a passage of a search wrong, and suggests another."""

    model_config = ConfigDict(extra="forbid")

    query_id: UUID
    passage_id: UUID
    suggested_label: StanceLabel
    comment: str | None = Field(default=None, max_length=_RAW_MAX_CHARS)  # 500 once trimmed


@router.post(
    "",
    status_code=HTTPStatus.NO_CONTENT,
    responses=problem_responses(
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.TOO_MANY_REQUESTS,
        retry_after=False,  # the limit is the label's: waiting does not lift it
    ),
)
async def send_stance_feedback(
    body: StanceFeedbackIn, feedback: Annotated[SendStanceFeedback, Depends(get_send_feedback)]
) -> None:
    """Record the feedback. It is kept 12 months and never public: the moderators read it, and
    a dismissed one loses its comment at once (S25c)."""
    try:
        await feedback.run(
            ClaimQueryId(body.query_id),
            PassageId(body.passage_id),
            suggested_label=body.suggested_label,
            comment=body.comment,
        )
    except InvariantViolationError as refused:
        # The domain's message names the rule, never the comment.
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, detail=str(refused)) from None
    except NotFoundError:
        raise HTTPException(
            HTTPStatus.NOT_FOUND, detail="No such passage in this search."
        ) from None
    except ConflictError:
        raise HTTPException(
            HTTPStatus.CONFLICT, detail="This search shows no label for this passage."
        ) from None
    except FeedbackLimitError:
        raise HTTPException(
            HTTPStatus.TOO_MANY_REQUESTS, detail="This label already received enough feedback."
        ) from None
