# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accounts (roadmap S19, ADR-0032): sign-up and sign-in by a link sent by mail; the account,
its export and its deletion.

``POST /v1/auth/sign-up`` and ``POST /v1/auth/login-link`` answer the same for every address
(202, the same body): whether an address has an account is never said. The mail leaves after
the answer. Every route that changes something accepts only a request from the site's origin.
No answer is stored by a cache nor indexed.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from paroles.api.deps import (
    get_accounts,
    get_client_fingerprint,
    get_session_token,
    get_settings_of,
    no_index,
    no_store,
)
from paroles.api.errors import FieldConflictError, RetryLaterError, problem_responses
from paroles.api.intake import RAW
from paroles.api.security import require_trusted_origin
from paroles.domain.entities import AppUser
from paroles.domain.enums import (
    AppealStatus,
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DecisionTarget,
    ModerationActionKind,
)
from paroles.domain.errors import (
    AccountGoneError,
    HandleTakenError,
    InvariantViolationError,
    LinkUnusableError,
    NotAContributorError,
    RateLimitedError,
    StaleTermsError,
)
from paroles.domain.moderation import EMAIL_MAX_CHARS
from paroles.domain.public_checks import PublicCheckCode
from paroles.ports.auth import AuthService, PendingMail, SignedIn
from paroles.settings import Settings

# The longest handle (domain.accounts) and the longest version of the CGU that may be sent.
_HANDLE_MAX_CHARS = 31
_TERMS_VERSION_MAX_CHARS = 32
# A token is 43 characters (32 random bytes): anything much longer is not one.
_TOKEN_MAX_CHARS = 128
_TAKEN = "This handle is taken."

auth_router = APIRouter(
    prefix="/v1/auth", tags=["accounts"], dependencies=[Depends(no_index), Depends(no_store)]
)
account_router = APIRouter(
    prefix="/v1/account", tags=["accounts"], dependencies=[Depends(no_index), Depends(no_store)]
)
# The name of the file of an export, as the browser saves it.
EXPORT_FILE = "compte-paroles.json"
EXPORT_FORMAT = "paroles.account-export/1"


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


class TokenIn(BaseModel):
    """The token of a link sent by mail, as the page of the link read it."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=_TOKEN_MAX_CHARS)


class AccountOut(BaseModel):
    """Who is signed in, as every page's header shows it: never the address."""

    handle: str
    roles: list[str]


class SessionOut(BaseModel):
    """The account of the session; null when nobody is signed in."""

    account: AccountOut | None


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


def _account(user: AppUser) -> AccountOut:
    return AccountOut(handle=user.handle, roles=list(user.roles))


def session_cookie(response: Response, settings: Settings, token: str | None) -> None:
    """Set the session cookie, or clear it (``token`` None), with the same attributes either
    way: a browser keeps a cookie cleared with other ones (a ``__Host-`` cookie without
    ``Secure`` is even refused). No script reads it; it goes with the site's own requests and
    its top-level navigations only."""
    attributes: dict[str, Any] = {
        "key": settings.session_cookie_name,
        "path": "/",
        "secure": settings.session_cookie_secure,
        "httponly": True,
        "samesite": "lax",
    }
    if token is None:
        response.delete_cookie(**attributes)
    else:
        response.set_cookie(value=token, max_age=settings.session_ttl_s, **attributes)


@auth_router.post(
    "/session",
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(
        HTTPStatus.FORBIDDEN,
        HTTPStatus.CONFLICT,
        HTTPStatus.GONE,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def open_session(
    body: TokenIn,
    accounts: Annotated[AuthService, Depends(get_accounts)],
    settings: Annotated[Settings, Depends(get_settings_of)],
    response: Response,
) -> SessionOut:
    """Open the link sent by mail: the session cookie is set, and a sign-up link creates its
    account first. Sent by the page of the link when its button is pressed, never on load."""
    try:
        opened = await accounts.open_session(body.token)
    except LinkUnusableError:
        raise HTTPException(
            HTTPStatus.GONE, detail="This link is unknown, used or expired."
        ) from None
    except HandleTakenError:
        raise FieldConflictError(_TAKEN, field="handle", reason="taken") from None
    session_cookie(response, settings, opened.token)
    return SessionOut(account=_account(opened.user))


@auth_router.get("/session", responses=problem_responses(HTTPStatus.SERVICE_UNAVAILABLE))
async def get_session(
    accounts: Annotated[AuthService, Depends(get_accounts)],
    settings: Annotated[Settings, Depends(get_settings_of)],
    token: Annotated[str | None, Depends(get_session_token)],
    response: Response,
) -> SessionOut:
    """Who is signed in: the handle and the roles, or nobody."""
    signed_in = None if token is None else await accounts.signed_in(token)
    if signed_in is None:
        if token is not None:
            session_cookie(response, settings, None)  # a cookie of no session: forgotten
        return SessionOut(account=None)
    return SessionOut(account=_account(signed_in.user))


@auth_router.post(
    "/logout",
    status_code=HTTPStatus.NO_CONTENT,
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(HTTPStatus.FORBIDDEN, HTTPStatus.SERVICE_UNAVAILABLE),
)
async def close_session(
    accounts: Annotated[AuthService, Depends(get_accounts)],
    settings: Annotated[Settings, Depends(get_settings_of)],
    token: Annotated[str | None, Depends(get_session_token)],
    response: Response,
) -> None:
    """Sign out: the session ends on the server, and the cookie is cleared."""
    if token is not None:
        await accounts.close_session(token)
    session_cookie(response, settings, None)


# --- The account of the session ---


async def signed_in(
    accounts: Annotated[AuthService, Depends(get_accounts)],
    token: Annotated[str | None, Depends(get_session_token)],
) -> SignedIn:
    """The account of the session.

    Raises:
        HTTPException: 401 without an active session.
    """
    found = None if token is None else await accounts.signed_in(token)
    if found is None:
        raise HTTPException(HTTPStatus.UNAUTHORIZED, detail="Sign in first.")
    return found


class AccountDetailsOut(BaseModel):
    """The account, as its own page shows it: with its address."""

    handle: str
    email: str | None
    created_at: datetime
    roles: list[str]
    terms_version: str | None  # the last version of the CGU it accepted
    public_profile: bool  # its page and its published contributions shown under its handle


class ExportedAccountOut(BaseModel):
    id: UUID
    handle: str
    email: str | None
    kind: str
    roles: list[str]
    public_profile: bool
    created_at: datetime


class ExportedTermsOut(BaseModel):
    version: str
    accepted_at: datetime


class ExportedSessionOut(BaseModel):
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None


class ExportedLinkOut(BaseModel):
    purpose: str
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None


class ExportedEventOut(BaseModel):
    action: str
    created_at: datetime
    target_type: str | None
    target_id: UUID | None
    details: dict[str, Any]


class ExportedCheckOut(BaseModel):
    kind: CheckKind
    result: CheckResult
    code: PublicCheckCode | None


class ExportedContributionOut(BaseModel):
    """A contribution of the account (S24): what it proposed, as it was kept (an entry of the
    format, or a person), where it stands, and the checks of its last decision."""

    id: UUID
    kind: ContributionKind
    version: int
    status: ContributionStatus
    created_at: datetime
    decided_at: datetime | None
    payload: dict[str, Any]
    checks: list[ExportedCheckOut]  # none for a batch: those of its sample (S37)
    batch_id: UUID | None  # the batch whose acceptance published it (S37)


class ExportedDecisionOut(BaseModel):
    """A decision of the moderation on a contribution of the account or on the statement it
    published (S25c): its facts if they were written for the account, its ground; never who
    took it."""

    id: UUID
    about: DecisionTarget
    target_id: UUID
    action: ModerationActionKind
    facts: str | None
    ground: str
    decided_at: datetime | None


class ExportedAppealOut(BaseModel):
    """An appeal the account sent (S25c): what it contests, what it wrote, where it stands."""

    id: UUID
    decision_id: UUID
    contribution_id: UUID
    explanation: str
    status: AppealStatus
    created_at: datetime | None
    decided_at: datetime | None
    outcome_id: UUID | None


class AccountExportOut(BaseModel):
    """All an account holds (RGPD art. 15 and 20): never a token, nor a hash; its
    contributions, oldest first (S24); the decisions on them and its appeals (S25c). The
    events of an administrator account come without their details."""

    format: str
    account: ExportedAccountOut
    terms: list[ExportedTermsOut]
    sessions: list[ExportedSessionOut]
    links: list[ExportedLinkOut]
    audit: list[ExportedEventOut]
    contributions: list[ExportedContributionOut]
    decisions: list[ExportedDecisionOut]
    appeals: list[ExportedAppealOut]


class TermsIn(BaseModel):
    """The version of the CGU the page showed and the person accepted."""

    model_config = ConfigDict(extra="forbid")

    terms_version: str = Field(max_length=_TERMS_VERSION_MAX_CHARS)


class ProfileIn(BaseModel):
    """Whether the account's public profile is shown (S25)."""

    model_config = ConfigDict(extra="forbid")

    public_profile: StrictBool


class DeletionIn(BaseModel):
    """The handle of the account, typed again to confirm its deletion."""

    model_config = ConfigDict(extra="forbid")

    handle: str = Field(max_length=RAW * _HANDLE_MAX_CHARS)


_ACCOUNT_ERRORS = (HTTPStatus.UNAUTHORIZED, HTTPStatus.SERVICE_UNAVAILABLE)


@account_router.get("", responses=problem_responses(*_ACCOUNT_ERRORS))
async def get_account(
    accounts: Annotated[AuthService, Depends(get_accounts)],
    session: Annotated[SignedIn, Depends(signed_in)],
) -> AccountDetailsOut:
    """The account of the session, with its address."""
    view = await accounts.account(session.user)
    return AccountDetailsOut(
        handle=view.user.handle,
        email=view.email,
        created_at=view.user.created_at,
        roles=list(view.user.roles),
        terms_version=view.terms_version,
        public_profile=view.user.public_profile,
    )


@account_router.post(
    "/profile",
    status_code=HTTPStatus.NO_CONTENT,
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(
        HTTPStatus.FORBIDDEN, HTTPStatus.UNPROCESSABLE_ENTITY, *_ACCOUNT_ERRORS
    ),
)
async def set_public_profile(
    body: ProfileIn,
    accounts: Annotated[AuthService, Depends(get_accounts)],
    session: Annotated[SignedIn, Depends(signed_in)],
) -> None:
    """Show or hide the account's public profile (S25): the page of its handle answers as an
    unknown handle's while it is hidden. Its contributions stay public, signed by its handle."""
    try:
        await accounts.set_public_profile(session.user, public=body.public_profile)
    except NotAContributorError as refused:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=str(refused)) from None
    except AccountGoneError:
        raise HTTPException(HTTPStatus.UNAUTHORIZED, detail="Sign in first.") from None


@account_router.post(
    "/terms",
    status_code=HTTPStatus.NO_CONTENT,
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(
        HTTPStatus.FORBIDDEN, HTTPStatus.CONFLICT, HTTPStatus.UNPROCESSABLE_ENTITY, *_ACCOUNT_ERRORS
    ),
)
async def accept_terms(
    body: TermsIn,
    accounts: Annotated[AuthService, Depends(get_accounts)],
    session: Annotated[SignedIn, Depends(signed_in)],
) -> None:
    """Accept the CGU of today (S24): an account accepts them before it contributes, once they
    changed. The versions it accepted before stay, as the proof of what it agreed to then."""
    try:
        await accounts.accept_terms(session.user, version=body.terms_version)
    except StaleTermsError:
        raise FieldConflictError(
            "The CGU changed: read them again.", field="terms_version", reason="stale"
        ) from None
    except NotAContributorError as refused:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=str(refused)) from None
    except AccountGoneError:
        raise HTTPException(HTTPStatus.UNAUTHORIZED, detail="Sign in first.") from None


@account_router.post(
    "/export",
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(HTTPStatus.FORBIDDEN, *_ACCOUNT_ERRORS),
)
async def export_account(
    accounts: Annotated[AuthService, Depends(get_accounts)],
    session: Annotated[SignedIn, Depends(signed_in)],
    response: Response,
) -> AccountExportOut:
    """All the account holds, as a JSON file to save. A POST: the export is recorded."""
    exported = await accounts.export(session.user)
    response.headers["Content-Disposition"] = f'attachment; filename="{EXPORT_FILE}"'
    user = exported.user
    return AccountExportOut(
        format=EXPORT_FORMAT,
        account=ExportedAccountOut(
            id=user.id,
            handle=user.handle,
            email=exported.email,
            kind=user.kind.value,
            roles=list(user.roles),
            public_profile=user.public_profile,
            created_at=user.created_at,
        ),
        terms=[ExportedTermsOut(version=version, accepted_at=at) for version, at in exported.terms],
        sessions=[
            ExportedSessionOut(
                created_at=kept.created_at, expires_at=kept.expires_at, revoked_at=kept.revoked_at
            )
            for kept in exported.sessions
        ],
        links=[
            ExportedLinkOut(
                purpose=link.purpose.value,
                created_at=link.created_at,
                expires_at=link.expires_at,
                used_at=link.used_at,
            )
            for link in exported.links
        ],
        audit=[
            ExportedEventOut(
                action=event.action,
                created_at=event.created_at,
                target_type=event.target_type,
                target_id=event.target_id,
                details=dict(event.details),
            )
            for event in exported.events
        ],
        contributions=[
            ExportedContributionOut(
                id=kept.contribution.id,
                kind=kept.contribution.kind,
                version=kept.contribution.payload_schema_version,
                status=kept.contribution.status,
                created_at=kept.contribution.created_at,
                decided_at=kept.contribution.decided_at,
                payload=dict(kept.contribution.payload),
                checks=[
                    ExportedCheckOut(kind=check.kind, result=check.result, code=check.code)
                    for check in kept.checks
                ],
                batch_id=kept.contribution.batch_id,
            )
            for kept in exported.contributions
        ],
        decisions=[
            ExportedDecisionOut(
                id=decision.id,
                about=decision.target_type,
                target_id=decision.target_id,
                action=decision.action,
                facts=decision.facts_and_circumstances if decision.sent_to_author else None,
                ground=decision.legal_or_policy_ground,
                decided_at=decision.created_at,
            )
            for decision in exported.decisions
        ],
        appeals=[
            ExportedAppealOut(
                id=appeal.id,
                decision_id=appeal.decision_id,
                contribution_id=appeal.contribution_id,
                explanation=appeal.explanation,
                status=appeal.status,
                created_at=appeal.created_at,
                decided_at=appeal.decided_at,
                outcome_id=appeal.outcome_id,
            )
            for appeal in exported.appeals
        ],
    )


@account_router.post(
    "/deletion",
    status_code=HTTPStatus.NO_CONTENT,
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def delete_account(
    body: DeletionIn,
    accounts: Annotated[AuthService, Depends(get_accounts)],
    session: Annotated[SignedIn, Depends(signed_in)],
    settings: Annotated[Settings, Depends(get_settings_of)],
    response: Response,
) -> None:
    """Delete the account: it is anonymized, its sessions end, its address is forgotten. Its
    contributions stay, under a random handle."""
    try:
        await accounts.delete(session.user, handle_typed=body.handle)
    except InvariantViolationError as refused:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, detail=str(refused)) from None
    session_cookie(response, settings, None)
