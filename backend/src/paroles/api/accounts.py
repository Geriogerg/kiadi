# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accounts (roadmap S19, ADR-0032): sign-up and sign-in by a link sent by mail.

``POST /v1/auth/sign-up`` and ``POST /v1/auth/login-link`` answer the same for every address
(202, the same body): whether an address has an account is never said. The mail leaves after
the answer. Every route that changes something accepts only a request from the site's origin.
No answer is stored by a cache nor indexed.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from paroles.api.deps import get_accounts, get_client_fingerprint, no_index, no_store
from paroles.api.errors import FieldConflictError, RetryLaterError, problem_responses
from paroles.api.intake import RAW
from paroles.api.security import require_trusted_origin
from paroles.domain.errors import (
    HandleTakenError,
    InvariantViolationError,
    RateLimitedError,
    StaleTermsError,
)
from paroles.domain.moderation import EMAIL_MAX_CHARS
from paroles.ports.auth import AuthService, PendingMail

# The longest handle (domain.accounts) and the longest version of the CGU that may be sent.
_HANDLE_MAX_CHARS = 31
_TERMS_VERSION_MAX_CHARS = 32

auth_router = APIRouter(
    prefix="/v1/auth", tags=["accounts"], dependencies=[Depends(no_index), Depends(no_store)]
)


class SignUpIn(BaseModel):
    """A sign-up: the address the link goes to, the handle chosen, and the version of the CGU
    the form showed and the person accepted."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=RAW * EMAIL_MAX_CHARS)
    handle: str = Field(max_length=RAW * _HANDLE_MAX_CHARS)
    terms_version: str = Field(max_length=_TERMS_VERSION_MAX_CHARS)


class LoginLinkIn(BaseModel):
    """A request for a sign-in link."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=RAW * EMAIL_MAX_CHARS)


class LinkSentOut(BaseModel):
    """The same answer for every address: how long a link sent stays valid."""

    valid_for_s: int


@contextmanager
def _link_refusals() -> Iterator[None]:
    """Turn what a request for a link refuses into the answer of its route; nothing sent is
    echoed."""
    try:
        yield
    except HandleTakenError:
        raise FieldConflictError("This handle is taken.", field="handle", reason="taken") from None
    except StaleTermsError:
        raise FieldConflictError(
            "The CGU changed: read them again.", field="terms_version", reason="stale"
        ) from None
    except InvariantViolationError as refused:
        # The domain's message names the rule, never what was sent.
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, detail=str(refused)) from None
    except RateLimitedError as over:
        raise RetryLaterError(
            "Too many sign-in links were asked for: try again later.", over.retry_after_s
        ) from None


def _send_after(
    background: BackgroundTasks, accounts: AuthService, mail: PendingMail | None
) -> None:
    """Send the mail once the answer is gone: its time says nothing about the address."""
    if mail is not None:
        background.add_task(accounts.deliver, mail)


@auth_router.post(
    "/sign-up",
    status_code=HTTPStatus.ACCEPTED,
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(
        HTTPStatus.FORBIDDEN,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def request_sign_up(
    body: SignUpIn,
    accounts: Annotated[AuthService, Depends(get_accounts)],
    fingerprint: Annotated[str, Depends(get_client_fingerprint)],
    background: BackgroundTasks,
) -> LinkSentOut:
    """Send the link that creates the account (or, for an address that has one, a sign-in
    link to its owner). The account exists once the link is opened."""
    with _link_refusals():
        mail = await accounts.request_sign_up(
            email=body.email,
            handle=body.handle,
            terms_version=body.terms_version,
            fingerprint=fingerprint,
        )
    _send_after(background, accounts, mail)
    return LinkSentOut(valid_for_s=accounts.link_ttl_s)


@auth_router.post(
    "/login-link",
    status_code=HTTPStatus.ACCEPTED,
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(
        HTTPStatus.FORBIDDEN,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def request_login_link(
    body: LoginLinkIn,
    accounts: Annotated[AuthService, Depends(get_accounts)],
    fingerprint: Annotated[str, Depends(get_client_fingerprint)],
    background: BackgroundTasks,
) -> LinkSentOut:
    """Send a sign-in link to the address, if it has an account; nothing otherwise, and the
    answer is the same."""
    with _link_refusals():
        mail = await accounts.request_login_link(email=body.email, fingerprint=fingerprint)
    _send_after(background, accounts, mail)
    return LinkSentOut(valid_for_s=accounts.link_ttl_s)
