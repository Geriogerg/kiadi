# SPDX-License-Identifier: AGPL-3.0-or-later
"""The person a statement is attributed to asks for a right of reply (roadmap S15).

``POST /v1/replies`` records the request and sends its acknowledgment. Nothing is shown until a
moderator checked who asks and published the reply: it then comes with its statement
(``GET /v1/statements/{id}``). What is written (name, address, text) is never echoed in an
error and never logged.
"""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from paroles.api.deps import get_client_fingerprint, get_request_reply, no_index
from paroles.api.intake import INTAKE_ERRORS, RAW, ReceiptOut, intake_refusals
from paroles.application.request_reply import RequestReply
from paroles.domain.enums import ReplyCapacity
from paroles.domain.ids import StatementId
from paroles.domain.moderation import EMAIL_MAX_CHARS, NAME_MAX_CHARS, REPLY_MAX_CHARS_LIMIT

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1/replies", tags=["replies"], dependencies=[Depends(no_index)])


class ReplyIn(BaseModel):
    """A request for a right of reply to a statement, by the person it is attributed to
    (``person``) or by someone who acts for them (``representative``)."""

    model_config = ConfigDict(extra="forbid")

    statement_id: UUID
    requester_name: str = Field(max_length=RAW * NAME_MAX_CHARS)
    requester_capacity: ReplyCapacity
    requester_email: str = Field(max_length=RAW * EMAIL_MAX_CHARS)
    # The bound once trimmed is the server's (5 000 characters unless it says otherwise).
    text: str = Field(max_length=RAW * REPLY_MAX_CHARS_LIMIT)


@router.post("", status_code=HTTPStatus.CREATED, responses=INTAKE_ERRORS)
async def send_reply_request(
    body: ReplyIn,
    replies: Annotated[RequestReply, Depends(get_request_reply)],
    fingerprint: Annotated[str, Depends(get_client_fingerprint)],
) -> ReceiptOut:
    """Record the request and acknowledge it. Nothing is shown until a moderator checked who
    asks and published the reply."""
    with intake_refusals(
        limited="Too many requests for a right of reply from this address: try again later.",
        not_found="No such public statement.",
    ):
        receipt = await replies.run(
            statement_id=StatementId(body.statement_id),
            requester_name=body.requester_name,
            requester_capacity=body.requester_capacity,
            requester_email=body.requester_email,
            text=body.text,
            fingerprint=fingerprint,
        )
    if not receipt.acknowledged:
        # The request is recorded, and a moderator reads its address. The reference only:
        # never the address.
        logger.warning("reply_acknowledgment_failed", reference=receipt.reference)
    return ReceiptOut(reference=receipt.reference, acknowledged=receipt.acknowledged)
