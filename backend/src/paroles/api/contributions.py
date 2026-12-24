# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contributions (roadmap S20, ADR-0033): the account of the session proposes the words of a
person with their source, and follows what becomes of them.

A proposal is stored as an entry of the format (``paroles.statement/1``) and waits for the
checks of S21: nothing is published here. A statement comes with the address of its source,
never with a file. The routes read the session; those that change something accept only a
request from the site's origin. No answer is stored by a cache nor indexed, nor is a refusal,
and no refusal repeats what was sent.
"""

from datetime import date, datetime
from http import HTTPStatus
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from paroles.api.accounts import signed_in
from paroles.api.deps import get_contributions, no_index, no_store
from paroles.api.errors import (
    FieldConflictError,
    FieldRefusedError,
    RetryLaterError,
    problem_responses,
)
from paroles.api.intake import RAW
from paroles.api.security import require_trusted_origin
from paroles.application.contributions import (
    BatchView,
    Contributions,
    ContributionView,
    ContributorDecision,
)
from paroles.domain.appeal import EXPLANATION_MAX_CHARS, Appeal
from paroles.domain.contribution import ContributionCursor
from paroles.domain.contribution_entry import StatementProposal
from paroles.domain.entry_format import DEFAULT_MAX_TEXT_CHARS, Licence, PartialDateText
from paroles.domain.enums import (
    AppealStatus,
    CheckKind,
    CheckResult,
    ContributionStatus,
    SourceKind,
)
from paroles.domain.errors import (
    AccountGoneError,
    AppealRefusedError,
    InvalidCursorError,
    InvalidTransition,
    InvariantViolationError,
    KnownPersonError,
    NotAContributorError,
    NotFoundError,
    OutdatedTermsError,
    ProposalRefusedError,
    RateLimitedError,
)
from paroles.domain.ids import ContributionId, ModerationActionId, PersonId
from paroles.domain.person_proposal import NAME_MAX_CHARS, ROLE_MAX_CHARS, PersonProposal
from paroles.domain.public_checks import PublicCheckCode
from paroles.domain.recordings import MediaSpan
from paroles.ports.auth import SignedIn

# The longest values read before the domain checks them: the format bounds a URL at 2,048
# characters and a language tag at 35 (BCP 47); a quote is bounded by its setting, at most the
# format's own limit, and every body by the request limit.
_RAW_URL_CHARS = RAW * 2_048
_RAW_LANGUAGE_CHARS = RAW * 35

# A page of contributions: as many by default, at most this many.
CONTRIBUTIONS_PAGE = 20
CONTRIBUTIONS_PAGE_MAX = 50

# An account deleted while its change waited: as a session that ended (api/accounts.py).
SIGNED_OUT = "Sign in first."
# The CGU of today are accepted before a contribution (S24): POST /v1/account/terms.
OUTDATED_TERMS = "Accept the CGU of today first."
# One answer for a contribution that does not exist and for another account's.
NO_SUCH_CONTRIBUTION = "No such contribution."

_LOCATION = {
    "Location": {
        "description": "Where the contribution lives.",
        "schema": {"type": "string"},
    }
}

router = APIRouter(
    prefix="/v1/contributions",
    tags=["contributions"],
    dependencies=[Depends(no_index), Depends(no_store)],
)
# A person proposed (S24): a route of the session on the path of the persons, whose reads are
# public; its answers are no more stored than the contributions'.
persons_router = APIRouter(
    prefix="/v1/persons",
    tags=["contributions"],
    dependencies=[Depends(no_index), Depends(no_store)],
)


class ProposedSourceIn(BaseModel):
    """The source of the words: the address of its page, and what it is."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(max_length=_RAW_URL_CHARS)
    kind: SourceKind


class MediaSpanIn(BaseModel):
    """Where the words are in an audio or a video, in milliseconds from its start."""

    model_config = ConfigDict(extra="forbid")

    start_ms: int
    end_ms: int


class ContributionIn(BaseModel):
    """A proposed statement: the words of one person, verbatim, their language and their
    source; when they were said, if the source says so; their moment, in an audio or a video.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["add_statement"]
    version: Literal[1]
    person_id: UUID
    text: str = Field(max_length=DEFAULT_MAX_TEXT_CHARS)
    language: str = Field(max_length=_RAW_LANGUAGE_CHARS)
    spoken_at: PartialDateText | None = None
    source: ProposedSourceIn
    timestamp: MediaSpanIn | None = None


class ProposedPageIn(BaseModel):
    """A page that shows who a proposed person is."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(max_length=_RAW_URL_CHARS)


class PersonProposalIn(BaseModel):
    """A person the site does not show: who they are, why they are a public figure, a public
    page that shows it, and their Wikidata ID if it is known."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=RAW * NAME_MAX_CHARS)
    public_role: str = Field(max_length=RAW * ROLE_MAX_CHARS)
    source: ProposedPageIn
    wikidata_qid: str | None = Field(default=None, max_length=RAW * 16)


class ContributionPersonOut(BaseModel):
    id: UUID
    name: str


class ProposedSourceOut(BaseModel):
    url: str  # as it is kept: the address of the page, without what says who shared it
    kind: SourceKind


class MediaSpanOut(BaseModel):
    start_ms: int
    end_ms: int


class CheckOut(BaseModel):
    """A check of the last decision: what it looked at, what it found, and why, in a fixed
    word (null when it is not one a contributor reads)."""

    kind: CheckKind
    result: CheckResult
    code: PublicCheckCode | None


class DecisionOut(BaseModel):
    """A moderator's decision on the contribution (S25), or on the statement it published
    (S25c): what it did, the facts written for its contributor (null when none were), the
    ground, when, and that a person took it. ``appealable_until``: the last day it may be
    appealed, while it may (null otherwise); ``final``: it answers an appeal."""

    id: UUID
    action: Literal["approve", "reject", "hide", "restore", "remove_legal", "uphold"]
    facts: str | None
    ground: str
    decided_at: datetime
    automated: bool
    appealable_until: date | None
    final: bool


def _decision_out(decision: ContributorDecision | None) -> DecisionOut | None:
    if decision is None:
        return None
    action = decision.action.value
    if action not in ("approve", "reject", "hide", "restore", "remove_legal", "uphold"):
        raise ValueError(action)  # what a contributor may be told of
    return DecisionOut(
        id=decision.id,
        action=action,
        facts=decision.facts,
        ground=decision.ground,
        decided_at=decision.decided_at,
        automated=decision.automated,
        appealable_until=decision.appealable_until,
        final=decision.final,
    )


class ContributionAppealOut(BaseModel):
    """The contributor's appeal of a decision (S25c): what it contests, what it wrote, and
    where it stands (open until a moderator answers it; reversed or upheld then)."""

    decision_id: UUID
    explanation: str
    status: AppealStatus
    created_at: datetime
    decided_at: datetime | None


def _appeal_out(appeal: Appeal | None) -> ContributionAppealOut | None:
    if appeal is None:
        return None
    if appeal.created_at is None:  # read from the database: set
        raise LookupError("an appeal without its time")
    return ContributionAppealOut(
        decision_id=appeal.decision_id,
        explanation=appeal.explanation,
        status=appeal.status,
        created_at=appeal.created_at,
        decided_at=appeal.decided_at,
    )


class AppealIn(BaseModel):
    """An appeal of the decision the contribution's page shows, and why."""

    model_config = ConfigDict(extra="forbid")

    decision_id: UUID
    explanation: str = Field(max_length=RAW * EXPLANATION_MAX_CHARS)


class StatementContributionOut(BaseModel):
    """A proposed statement, as its contributor sees it: what it proposes, and where it
    stands."""

    id: UUID
    kind: Literal["add_statement"]
    version: int
    status: ContributionStatus
    created_at: datetime
    decided_at: datetime | None
    person: ContributionPersonOut | None  # null if the person is no longer known
    text: str
    language: str
    spoken_at: str | None  # YYYY, YYYY-MM or YYYY-MM-DD: as much as the source says
    source: ProposedSourceOut
    timestamp: MediaSpanOut | None
    attempts: int | None  # while it waits for its checks: how many times they were tried
    checks: list[CheckOut]  # those of its last decision; none before it
    statement_id: UUID | None  # the statement it published
    decision: DecisionOut | None  # a moderator's, if one decided it (S25)
    appeal: ContributionAppealOut | None  # its contributor's, if they appealed (S25c)
    batch_id: UUID | None  # the batch whose acceptance published it (S37)


class ProposedPersonOut(BaseModel):
    name: str
    public_role: str  # why they are a public figure
    source_url: str  # a public page that shows it
    wikidata_qid: str | None


class PersonContributionOut(BaseModel):
    """A proposed person, as its contributor sees it (S24): it waits for a moderator, who
    accepts or refuses it (S25)."""

    id: UUID
    kind: Literal["add_person"]
    version: int
    status: ContributionStatus
    created_at: datetime
    decided_at: datetime | None
    proposed_person: ProposedPersonOut
    person: ContributionPersonOut | None  # the person an acceptance wrote
    decision: DecisionOut | None  # the moderator's (S25)
    appeal: ContributionAppealOut | None  # its contributor's, if they appealed (S25c)


class BatchContributionOut(BaseModel):
    """A batch of entries, as its importer sees it (S37, ADR-0037): its licence, the lines it
    keeps and those left out as already public, and once accepted how many it published; never
    its sample nor what the checks of its sample found."""

    id: UUID
    kind: Literal["import_batch"]
    version: int
    status: ContributionStatus
    created_at: datetime
    decided_at: datetime | None
    licence: Licence
    entries: int  # the lines it keeps, to be decided
    skipped: list[int]  # the lines left out at its upload: their words were already public
    published: int | None  # the lines its acceptance published; null while it is not accepted
    decision: DecisionOut | None  # the moderator's
    appeal: ContributionAppealOut | None  # its importer's, if they appealed


# A contribution of the account: proposed words, a proposed person, or a batch of entries;
# ``kind`` tells which.
ContributionOut = Annotated[
    StatementContributionOut | PersonContributionOut | BatchContributionOut,
    Field(discriminator="kind"),
]


class ContributionsOut(BaseModel):
    """A page of the account's contributions, newest first."""

    items: list[ContributionOut]
    next_cursor: str | None  # the cursor of the next page; null on the last one


def _out(
    view: ContributionView,
) -> StatementContributionOut | PersonContributionOut | BatchContributionOut:
    """A contribution of the account: proposed words, a proposed person, or a batch."""
    if view.batch is not None:
        return _batch_out(view, view.batch)
    proposed = view.proposed_person
    if proposed is None:
        return _statement_out(view)
    contribution = view.contribution
    return PersonContributionOut(
        id=contribution.id,
        kind="add_person",
        version=contribution.payload_schema_version,
        status=contribution.status,
        created_at=contribution.created_at,
        decided_at=contribution.decided_at,
        proposed_person=ProposedPersonOut(
            name=proposed.name,
            public_role=proposed.public_role,
            source_url=proposed.source_url,
            wikidata_qid=proposed.wikidata_qid,
        ),
        person=None
        if view.person is None
        else ContributionPersonOut(id=view.person.id, name=view.person.display_name),
        decision=_decision_out(view.decision),
        appeal=_appeal_out(view.appeal),
    )


def _batch_out(view: ContributionView, batch: BatchView) -> BatchContributionOut:
    contribution = view.contribution
    return BatchContributionOut(
        id=contribution.id,
        kind="import_batch",
        version=contribution.payload_schema_version,
        status=contribution.status,
        created_at=contribution.created_at,
        decided_at=contribution.decided_at,
        licence=batch.header.licence,
        entries=batch.header.entries,
        skipped=list(batch.header.skipped),
        published=batch.published,
        decision=_decision_out(view.decision),
        appeal=_appeal_out(view.appeal),
    )


def _statement_out(view: ContributionView) -> StatementContributionOut:
    contribution, entry, person = view.contribution, view.entry, view.person
    if entry is None:  # an account proposes words or a person, nothing else
        raise TypeError(contribution.kind)
    locator = entry.locator
    moment = (
        None
        if locator is None or locator.start_ms is None or locator.end_ms is None
        else MediaSpanOut(start_ms=locator.start_ms, end_ms=locator.end_ms)
    )
    return StatementContributionOut(
        id=contribution.id,
        kind="add_statement",
        version=contribution.payload_schema_version,
        status=contribution.status,
        created_at=contribution.created_at,
        decided_at=contribution.decided_at,
        person=None
        if person is None
        else ContributionPersonOut(id=person.id, name=person.display_name),
        text=entry.text,
        language=entry.language,
        spoken_at=None if entry.spoken_at is None else entry.spoken_at.written(),
        source=ProposedSourceOut(url=entry.source.url, kind=entry.source.kind),
        timestamp=moment,
        attempts=view.attempts,
        checks=[
            CheckOut(kind=check.kind, result=check.result, code=check.code) for check in view.checks
        ],
        statement_id=view.statement_id,
        decision=_decision_out(view.decision),
        appeal=_appeal_out(view.appeal),
        batch_id=contribution.batch_id,
    )


@router.post(
    "",
    status_code=HTTPStatus.CREATED,
    dependencies=[Depends(require_trusted_origin)],
    responses={
        HTTPStatus.CREATED: {"headers": _LOCATION},
        **problem_responses(
            HTTPStatus.UNAUTHORIZED,
            HTTPStatus.FORBIDDEN,
            HTTPStatus.CONFLICT,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            HTTPStatus.TOO_MANY_REQUESTS,
            HTTPStatus.SERVICE_UNAVAILABLE,
        ),
    },
)
async def submit_contribution(
    body: ContributionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    contributions: Annotated[Contributions, Depends(get_contributions)],
    response: Response,
) -> StatementContributionOut:
    """Propose the words of a person, with the address of their source: they wait for their
    checks, and are published only once checked."""
    span = body.timestamp
    proposal = StatementProposal(
        text=body.text,
        language=body.language,
        source_url=body.source.url,
        source_kind=body.source.kind,
        spoken_at=body.spoken_at,
        timestamp=None if span is None else MediaSpan(start_ms=span.start_ms, end_ms=span.end_ms),
    )
    try:
        view = await contributions.submit(
            session.user, person_id=PersonId(body.person_id), proposal=proposal
        )
    except ProposalRefusedError as refused:
        # The domain's message names the rule, never what was sent.
        raise FieldRefusedError(
            field=refused.field, rule=str(refused), reason=refused.reason.value
        ) from None
    except RateLimitedError as over:
        raise RetryLaterError(
            "Too many contributions were sent: try again later.", over.retry_after_s
        ) from None
    except NotAContributorError as refused:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=str(refused)) from None
    except AccountGoneError:
        raise HTTPException(HTTPStatus.UNAUTHORIZED, detail=SIGNED_OUT) from None
    except OutdatedTermsError:
        raise FieldConflictError(OUTDATED_TERMS, field="terms_version", reason="outdated") from None
    response.headers["Location"] = f"{router.prefix}/{view.contribution.id}"
    return _statement_out(view)


@router.get(
    "",
    responses=problem_responses(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.SERVICE_UNAVAILABLE
    ),
)
async def list_contributions(
    session: Annotated[SignedIn, Depends(signed_in)],
    contributions: Annotated[Contributions, Depends(get_contributions)],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=CONTRIBUTIONS_PAGE_MAX)] = CONTRIBUTIONS_PAGE,
) -> ContributionsOut:
    """The contributions of the account, newest first; ``cursor`` is the ``next_cursor`` of the
    page before."""
    try:
        after = None if cursor is None else ContributionCursor.decode(cursor)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    page = await contributions.list(session.user, after=after, limit=limit)
    return ContributionsOut(
        items=[_out(view) for view in page.views],
        next_cursor=None if page.next_cursor is None else page.next_cursor.encode(),
    )


@router.get(
    "/{contribution_id}",
    responses=problem_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def get_contribution(
    contribution_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    contributions: Annotated[Contributions, Depends(get_contributions)],
) -> ContributionOut:
    """A contribution of the account. Another account's is answered as one that does not
    exist."""
    try:
        view = await contributions.get(session.user, ContributionId(contribution_id))
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_SUCH_CONTRIBUTION) from None
    return _out(view)


@router.post(
    "/{contribution_id}/withdrawal",
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def withdraw_contribution(
    contribution_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    contributions: Annotated[Contributions, Depends(get_contributions)],
) -> ContributionOut:
    """Withdraw a contribution of the account while it waits for its checks or for a
    moderator; while its checks run, once decided, or reopened by its appeal, it stays as it
    is (409)."""
    try:
        view = await contributions.withdraw(session.user, ContributionId(contribution_id))
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_SUCH_CONTRIBUTION) from None
    except InvalidTransition:
        raise HTTPException(
            HTTPStatus.CONFLICT, detail="Only a contribution that waits is withdrawn."
        ) from None
    except AccountGoneError:
        raise HTTPException(HTTPStatus.UNAUTHORIZED, detail=SIGNED_OUT) from None
    return _out(view)


@router.post(
    "/{contribution_id}/appeal",
    dependencies=[Depends(require_trusted_origin)],
    responses=problem_responses(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def appeal_contribution(
    contribution_id: UUID,
    body: AppealIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    contributions: Annotated[Contributions, Depends(get_contributions)],
) -> ContributionOut:
    """Appeal the decision the contribution's page shows (``decision_id``), once, within its
    window: the contribution waits for a moderator again. Answered 409 with a fixed word when
    it cannot be (``not_appealable``, ``too_late``, ``already_appealed``, ``final``,
    ``changed``: another decision came since the page was read)."""
    try:
        view = await contributions.appeal(
            session.user,
            ContributionId(contribution_id),
            decision_id=ModerationActionId(body.decision_id),
            explanation=body.explanation,
        )
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_SUCH_CONTRIBUTION) from None
    except AppealRefusedError as refused:
        raise FieldConflictError(
            "The decision cannot be appealed.", field="decision_id", reason=refused.code.value
        ) from None
    except InvariantViolationError as refused:
        # The domain's message names the rule, never what was written.
        raise FieldRefusedError(
            field=("explanation",), rule=str(refused), reason="invalid_explanation"
        ) from None
    except NotAContributorError as refused:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=str(refused)) from None
    except AccountGoneError:
        raise HTTPException(HTTPStatus.UNAUTHORIZED, detail=SIGNED_OUT) from None
    return _out(view)


@persons_router.post(
    "",
    status_code=HTTPStatus.CREATED,
    dependencies=[Depends(require_trusted_origin)],
    responses={
        HTTPStatus.CREATED: {"headers": _LOCATION},
        **problem_responses(
            HTTPStatus.UNAUTHORIZED,
            HTTPStatus.FORBIDDEN,
            HTTPStatus.CONFLICT,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            HTTPStatus.TOO_MANY_REQUESTS,
            HTTPStatus.SERVICE_UNAVAILABLE,
        ),
    },
)
async def propose_person(
    body: PersonProposalIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    contributions: Annotated[Contributions, Depends(get_contributions)],
    response: Response,
) -> PersonContributionOut:
    """Propose a person the site does not show: a moderator checks that they are a public
    figure before anything about them is written (S25). A person the site shows is answered
    409, with their ID (``existing_id``)."""
    proposal = PersonProposal(
        name=body.name,
        public_role=body.public_role,
        source_url=body.source.url,
        wikidata_qid=body.wikidata_qid,
    )
    try:
        view = await contributions.propose_person(session.user, proposal)
    except ProposalRefusedError as refused:
        raise FieldRefusedError(
            field=refused.field, rule=str(refused), reason=refused.reason.value
        ) from None
    except KnownPersonError as known:
        raise FieldConflictError(
            "This person is on the site.",
            field="wikidata_qid",
            reason="known",
            existing_id=known.person_id,
        ) from None
    except RateLimitedError as over:
        raise RetryLaterError(
            "Too many contributions were sent: try again later.", over.retry_after_s
        ) from None
    except NotAContributorError as refused:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=str(refused)) from None
    except AccountGoneError:
        raise HTTPException(HTTPStatus.UNAUTHORIZED, detail=SIGNED_OUT) from None
    except OutdatedTermsError:
        raise FieldConflictError(OUTDATED_TERMS, field="terms_version", reason="outdated") from None
    response.headers["Location"] = f"{router.prefix}/{view.contribution.id}"
    out = _out(view)
    if not isinstance(out, PersonContributionOut):  # what a person proposal makes
        raise TypeError(view.contribution.kind)
    return out
