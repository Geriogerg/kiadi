# SPDX-License-Identifier: AGPL-3.0-or-later
"""The desk of the entries of an import that wait (roadmap S35b, ADR-0041): a moderator lists
them, reads one (what is there, what the entry says) and approves or refuses it.

As every route of moderation: only a moderator's session (401 without one, 403 for another
account), a decision only from the site's origin, no answer stored by a cache nor indexed, and
no refusal repeats what was sent.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from paroles.api.accounts import signed_in
from paroles.api.contributions import CONTRIBUTIONS_PAGE_MAX
from paroles.api.deps import get_review_imports, no_index, no_store
from paroles.api.errors import problem_responses
from paroles.api.moderation import (
    NOT_A_MODERATOR,
    RejectionIn,
    ReviewDecisionOut,
    ReviewedPersonOut,
    _decision,
)
from paroles.api.security import require_trusted_origin
from paroles.application.review_imports import (
    ImportDecision,
    ImportSheet,
    ReviewImports,
)
from paroles.domain.entities import Person, Source, Statement
from paroles.domain.enums import Attestation, ContributionStatus, Visibility
from paroles.domain.errors import (
    AttestationMissingError,
    ChangedSincePreviewError,
    InvalidCursorError,
    InvalidTransition,
    InvariantViolationError,
    ModerationRefusedError,
    NotApprovableError,
    NotFoundError,
)
from paroles.domain.held_entries import Compared, HeldFor, HeldKind, HeldRefusal
from paroles.domain.ids import ContributionId
from paroles.ports.auth import SignedIn

IMPORTS = "/v1/moderation/imports"

router = APIRouter(
    prefix=IMPORTS,
    tags=["moderation"],
    dependencies=[Depends(no_index), Depends(no_store)],
)

_READ = problem_responses(
    HTTPStatus.UNAUTHORIZED,
    HTTPStatus.FORBIDDEN,
    HTTPStatus.NOT_FOUND,
    HTTPStatus.UNPROCESSABLE_ENTITY,
    HTTPStatus.SERVICE_UNAVAILABLE,
)
_DECIDE = problem_responses(
    HTTPStatus.UNAUTHORIZED,
    HTTPStatus.FORBIDDEN,
    HTTPStatus.NOT_FOUND,
    HTTPStatus.CONFLICT,
    HTTPStatus.UNPROCESSABLE_ENTITY,
    HTTPStatus.SERVICE_UNAVAILABLE,
)

# What a moderator may not do now, in fixed words; a subclass before its parent.
_REFUSED: tuple[tuple[type[Exception], HTTPStatus, str], ...] = (
    (ModerationRefusedError, HTTPStatus.FORBIDDEN, NOT_A_MODERATOR),
    (NotFoundError, HTTPStatus.NOT_FOUND, "No such entry of an import."),
    (InvalidTransition, HTTPStatus.CONFLICT, "The entry no longer waits for a moderator."),
    (
        ChangedSincePreviewError,
        HTTPStatus.CONFLICT,
        "The statement or its source changed since it was read.",
    ),
    (NotApprovableError, HTTPStatus.CONFLICT, "The entry can only be refused."),
    (AttestationMissingError, HTTPStatus.UNPROCESSABLE_ENTITY, "Attest what the words need."),
    (InvariantViolationError, HTTPStatus.UNPROCESSABLE_ENTITY, "Write the facts and the ground."),
)
_REFUSALS: tuple[type[Exception], ...] = tuple(kind for kind, _, _ in _REFUSED)


def _refused(error: Exception) -> HTTPException:
    for kind, status, detail in _REFUSED:
        if isinstance(error, kind):
            return HTTPException(status, detail=detail)
    raise error


class ImportItemOut(BaseModel):
    """An entry that waits: what an approval would do, why the import held it, and its words."""

    id: UUID
    created_at: datetime
    bot_handle: str
    kind: HeldKind
    held_for: HeldFor
    person: ReviewedPersonOut
    text: str
    source_url: str


class ImportItemsOut(BaseModel):
    """A page of the entries that wait, oldest first."""

    items: list[ImportItemOut]
    next_cursor: str | None


class ImportSideOut(BaseModel):
    """A statement and its source, as the site has them or as the entry says; a date is as
    precise as it is known."""

    person: ReviewedPersonOut
    text: str
    language: str
    spoken_at: str | None
    start_ms: int | None
    end_ms: int | None
    source_url: str
    source_title: str | None
    source_published_at: str | None
    source_publisher: str | None  # null: none the registry knows
    source_licence: str | None


class ImportSheetOut(BaseModel):
    """An entry of an import as a moderator reads it. ``changed`` names what differs between
    ``before`` and ``after``: for a statement that was never public, only of its source."""

    id: UUID
    status: ContributionStatus
    created_at: datetime
    bot_handle: str
    kind: HeldKind
    held_for: HeldFor
    statement_id: UUID
    hidden: bool  # by a moderator: an approval keeps the statement hidden
    before: ImportSideOut
    after: ImportSideOut
    changed: list[Compared]
    shared_by: int  # the public statements that show the source
    refusal: HeldRefusal | None  # why it can only be refused
    needs: list[Attestation]
    seen: str  # what was read, sent back with an approval
    decisions: list[ReviewDecisionOut]


class ImportApprovalIn(RejectionIn):
    """An approval: both reasons, the ``seen`` of the sheet, and what the moderator attests."""

    seen: str = Field(pattern=r"^[0-9a-f]{64}$", max_length=64)
    attestations: list[Attestation] = Field(max_length=len(Attestation))


class ImportDecidedOut(BaseModel):
    contribution_id: UUID
    status: ContributionStatus
    statement_id: UUID
    decision_id: UUID


def _person(person: Person) -> ReviewedPersonOut:
    return ReviewedPersonOut(id=person.id, name=person.display_name)


def _side(
    statement: Statement, source: Source, person: Person, publisher: str | None
) -> ImportSideOut:
    return ImportSideOut(
        person=_person(person),
        text=statement.text,
        language=statement.language,
        spoken_at=statement.spoken_display(),
        start_ms=statement.start_ms,
        end_ms=statement.end_ms,
        source_url=source.canonical_url,
        source_title=source.title,
        source_published_at=source.published_display(),
        source_publisher=publisher,
        source_licence=source.license,
    )


def _sheet(sheet: ImportSheet) -> ImportSheetOut:
    asked = sheet.asked
    return ImportSheetOut(
        id=sheet.contribution.id,
        status=sheet.contribution.status,
        created_at=sheet.contribution.created_at,
        bot_handle=sheet.bot_handle,
        kind=asked.kind,
        held_for=sheet.held_for,
        statement_id=asked.statement.id,
        hidden=asked.statement.visibility is Visibility.HIDDEN_MODERATED,
        before=_side(asked.statement, asked.source, sheet.person, sheet.publisher),
        after=_side(asked.wanted, asked.wanted_source, sheet.wanted_person, sheet.wanted_publisher),
        changed=list(asked.changed),
        shared_by=sheet.shared_by,
        refusal=sheet.refusal,
        needs=sorted(sheet.needs),
        seen=sheet.seen,
        decisions=[_decision(decision) for decision in sheet.decisions],
    )


def _decided(decided: ImportDecision) -> ImportDecidedOut:
    return ImportDecidedOut(
        contribution_id=decided.contribution.id,
        status=decided.contribution.status,
        statement_id=decided.statement_id,
        decision_id=decided.action.id,
    )


@router.get("", responses=_READ)
async def held_imports(
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewImports, Depends(get_review_imports)],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=CONTRIBUTIONS_PAGE_MAX)] = CONTRIBUTIONS_PAGE_MAX,
) -> ImportItemsOut:
    """The entries of the imports that wait for a moderator, oldest first; ``cursor`` is the
    ``next_cursor`` of the page before."""
    try:
        queue = await desk.queue(session.user, cursor=cursor, limit=limit)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    except _REFUSALS as error:
        raise _refused(error) from None
    return ImportItemsOut(
        items=[
            ImportItemOut(
                id=item.contribution.id,
                created_at=item.contribution.created_at,
                bot_handle=item.bot_handle,
                kind=item.kind,
                held_for=item.held_for,
                person=_person(item.person),
                text=item.entry.text,
                source_url=item.entry.source.url,
            )
            for item in queue.items
        ],
        next_cursor=queue.next_cursor,
    )


@router.get("/{contribution_id}", responses=_READ)
async def held_import(
    contribution_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewImports, Depends(get_review_imports)],
) -> ImportSheetOut:
    """An entry of an import as a moderator reads it: the statement and its source as they are
    and as the entry says, and the decisions already taken."""
    try:
        return _sheet(await desk.sheet(session.user, ContributionId(contribution_id)))
    except _REFUSALS as error:
        raise _refused(error) from None


@router.post(
    "/{contribution_id}/approval",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def approve_import(
    contribution_id: UUID,
    body: ImportApprovalIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewImports, Depends(get_review_imports)],
) -> ImportDecidedOut:
    """Write what the entry says, human verified, once the moderator attests what its words
    need (422 otherwise); 409 if the statement or its source changed since it was read."""
    try:
        decided = await desk.approve(
            session.user,
            ContributionId(contribution_id),
            facts=body.facts,
            ground=body.ground,
            seen=body.seen,
            attestations=frozenset(body.attestations),
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)


@router.post(
    "/{contribution_id}/rejection",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def reject_import(
    contribution_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewImports, Depends(get_review_imports)],
) -> ImportDecidedOut:
    """Refuse the entry with both reasons: what is public stays as it is, and the same entry
    never waits again."""
    try:
        decided = await desk.reject(
            session.user, ContributionId(contribution_id), facts=body.facts, ground=body.ground
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)
