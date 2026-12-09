# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reader reports a statement or a passage (roadmap S15).

``POST /v1/reports`` records the notice and sends its acknowledgment. What the reader writes
(explanation, name, address) is never echoed in an error and never logged.
"""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from paroles.api.deps import get_client_fingerprint, get_send_report, no_index
from paroles.api.errors import RetryLaterError, problem_responses
from paroles.application.send_report import SendReport
from paroles.domain.enums import ReportCategory, ReportTargetType
from paroles.domain.errors import InvariantViolationError, NotFoundError, RateLimitedError
from paroles.domain.moderation import EMAIL_MAX_CHARS, EXPLANATION_MAX_CHARS, NAME_MAX_CHARS

# The longest texts accepted before they are trimmed: bounds the work of reading them.
_RAW = 4

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1/reports", tags=["reports"], dependencies=[Depends(no_index)])


class ReportIn(BaseModel):
    """A notice about a statement or one of its passages.

    A notice of illegal content (defamation, privacy, private person, copyright, fake, other
    illegal content) needs the name and the e-mail address of its sender.
    """

    model_config = ConfigDict(extra="forbid")

    target_type: ReportTargetType
    target_id: UUID
    category: ReportCategory
    explanation: str = Field(max_length=_RAW * EXPLANATION_MAX_CHARS)  # 20 to 5 000 once trimmed
    reporter_name: str | None = Field(default=None, max_length=_RAW * NAME_MAX_CHARS)
    reporter_email: str | None = Field(default=None, max_length=_RAW * EMAIL_MAX_CHARS)
    good_faith: StrictBool  # the sender declares the notice accurate and made in good faith


class ReportReceiptOut(BaseModel):
    reference: str  # to quote in any later exchange about the notice
    acknowledged: bool  # whether an acknowledgment left for the address given


@router.post(
    "",
    status_code=HTTPStatus.CREATED,
    responses=problem_responses(
        HTTPStatus.NOT_FOUND,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def send_report(
    body: ReportIn,
    reports: Annotated[SendReport, Depends(get_send_report)],
    fingerprint: Annotated[str, Depends(get_client_fingerprint)],
) -> ReportReceiptOut:
    """Record the notice and acknowledge it. It is never shown."""
    try:
        receipt = await reports.run(
            target_type=body.target_type,
            target_id=body.target_id,
            category=body.category,
            explanation=body.explanation,
            reporter_name=body.reporter_name,
            reporter_email=body.reporter_email,
            good_faith=body.good_faith,
            fingerprint=fingerprint,
        )
    except InvariantViolationError as refused:
        # The domain's message names the rule, never what was sent.
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, detail=str(refused)) from None
    except RateLimitedError as limited:
        raise RetryLaterError(
            "Too many reports from this address: try again later.", limited.retry_after_s
        ) from None
    except NotFoundError:
        # One answer for unknown and for hidden content: the form tells nothing about either.
        raise HTTPException(
            HTTPStatus.NOT_FOUND, detail="No such public statement or passage."
        ) from None
    if not receipt.acknowledged and (body.reporter_email or "").strip():
        # The notice is recorded; `paroles moderation acknowledge-pending` sends the message
        # later. The reference only: never the address.
        logger.warning("report_acknowledgment_failed", reference=receipt.reference)
    return ReportReceiptOut(reference=receipt.reference, acknowledged=receipt.acknowledged)
