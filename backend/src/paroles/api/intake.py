# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the routes of the forms share (roadmap S15): a notice (``POST /v1/reports``) and a
request for a right of reply (``POST /v1/replies``) are answered with the same receipt and
refused the same way. What a sender writes is never echoed in an error."""

from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus

from fastapi import HTTPException
from pydantic import BaseModel

from paroles.api.errors import RetryLaterError, problem_responses
from paroles.domain.errors import InvariantViolationError, NotFoundError, RateLimitedError

# The longest texts accepted before they are trimmed, in times their bound once trimmed:
# bounds the work of cleaning them. It does not bound the size of a request: the body is
# read whole before this check, and a refused request is not counted by the rate limit. The
# proxy in front of the API bounds the body (roadmap S16).
RAW = 4

# The errors a form answers: unknown or hidden content, a broken rule, too many from one
# client, a server without the key of the addresses.
INTAKE_ERRORS = problem_responses(
    HTTPStatus.NOT_FOUND,
    HTTPStatus.UNPROCESSABLE_ENTITY,
    HTTPStatus.TOO_MANY_REQUESTS,
    HTTPStatus.SERVICE_UNAVAILABLE,
)


class ReceiptOut(BaseModel):
    reference: str  # to quote in any later exchange about what was sent
    acknowledged: bool  # whether an acknowledgment left for the address given


@contextmanager
def intake_refusals(*, limited: str, not_found: str) -> Iterator[None]:
    """Turn what a use case of a form refuses into the answer of its route.

    ``limited`` is said to a client over its limit; ``not_found`` is the one answer for
    unknown and for hidden content: the form tells nothing about either.
    """
    try:
        yield
    except InvariantViolationError as refused:
        # The domain's message names the rule, never what was sent.
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, detail=str(refused)) from None
    except RateLimitedError as over:
        raise RetryLaterError(limited, over.retry_after_s) from None
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=not_found) from None
