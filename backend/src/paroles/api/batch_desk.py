# SPDX-License-Identifier: AGPL-3.0-or-later
"""The desk of the batches of entries (roadmap S37, ADR-0037): a moderator lists the batches
that wait for a decision, reads one (its sampled lines with what the checks found, its entries
page by page, the importer's earlier batches) and accepts, refuses, withdraws, restores or
upholds it.

As every route of moderation: only a moderator's session (401 without one, 403 for another
account), a decision only from the site's origin, no answer stored by a cache nor indexed, and
no refusal repeats what was sent.
"""

from collections.abc import Mapping
from datetime import datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from paroles.api.accounts import signed_in
from paroles.api.contributions import CONTRIBUTIONS_PAGE_MAX
from paroles.api.deps import get_review_batches, no_index, no_store
from paroles.api.errors import FieldRefusedError, problem_responses
from paroles.api.moderation import (
    NOT_A_MODERATOR,
    EntryOut,
    ModerationAppealOut,
    RejectionIn,
    ReviewCheckOut,
    ReviewDecisionOut,
    _appeal,
    _check,
    _decision,
)
from paroles.api.security import require_trusted_origin
from paroles.application.review_batches import (
    ENTRIES_PAGE,
    BatchDecision,
    BatchSheet,
    ReviewBatches,
)
from paroles.domain.entities import Person
from paroles.domain.entry_format import EntryV1, Licence
from paroles.domain.enums import ContributionStatus, PersonStatus
from paroles.domain.errors import (
    AccountGoneError,
    ConflictError,
    InvalidCursorError,
    InvalidTransition,
    InvariantViolationError,
    ModerationRefusedError,
    NotFoundError,
    ReasonsNameANotifierError,
)
from paroles.domain.ids import ContributionId
from paroles.domain.import_batch import SampleVerdict
from paroles.ports.auth import SignedIn

BATCHES = "/v1/moderation/batches"
ENTRIES_PAGE_MAX = 500

router = APIRouter(
    prefix=BATCHES,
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
    (NotFoundError, HTTPStatus.NOT_FOUND, "No such batch."),
    (InvalidTransition, HTTPStatus.CONFLICT, "The batch is not open to this decision."),
    (AccountGoneError, HTTPStatus.CONFLICT, "Its account was deleted."),
    (ConflictError, HTTPStatus.CONFLICT, "No appeal of the withdrawal of this batch waits."),
    (InvariantViolationError, HTTPStatus.UNPROCESSABLE_ENTITY, "Write the facts and the ground."),
)
_REFUSALS: tuple[type[Exception], ...] = (
    ReasonsNameANotifierError,
    *(kind for kind, _, _ in _REFUSED),
)


def _refused(error: Exception) -> Exception:
    if isinstance(error, ReasonsNameANotifierError):  # a fixed word, as the reports' desk says it
        return FieldRefusedError(field=(), rule=str(error), reason="names_a_notifier")
    for kind, status, detail in _REFUSED:
        if isinstance(error, kind):
            return HTTPException(status, detail=detail)
    raise error


class BatchItemOut(BaseModel):
    """A batch that waits for a decision: who sent it, how many lines it holds, and how many
    of its sampled lines their pages contradicted."""

    id: UUID
    status: ContributionStatus
    created_at: datetime
    importer_handle: str
    account_deleted: bool
    entries: int
    contradicted: int
    appealed: bool  # an appeal of its refusal or of its withdrawal waits


class BatchesOut(BaseModel):
    items: list[BatchItemOut]
    next_cursor: str | None


class LinePersonOut(BaseModel):
    """The person a line gives its words to: the Wikidata ID the file names, with the site's
    person when it presents one under it (else ``id`` and ``name`` are null, and an acceptance
    leaves the line out)."""

    wikidata_qid: str
    id: UUID | None
    name: str | None


class SampledLineOut(BaseModel):
    """A sampled line, every check the worker recorded on it, and what they say of it."""

    line: int
    person: LinePersonOut
    entry: EntryOut
    verdict: SampleVerdict
    checks: list[ReviewCheckOut]


class EarlierBatchOut(BaseModel):
    id: UUID
    created_at: datetime
    status: ContributionStatus
    contradicted: int


class BatchSheetOut(BaseModel):
    id: UUID
    status: ContributionStatus
    created_at: datetime
    importer_handle: str
    account_deleted: bool
    licence: Licence
    entries: int
    skipped: int  # left out at the upload: their words were already public
    statements: int  # written by its acceptance
    contradicted: bool
    sample: list[SampledLineOut]  # contradicted, held, unread, then found
    earlier: list[EarlierBatchOut]
    decisions: list[ReviewDecisionOut]
    appeal: ModerationAppealOut | None


class BatchLineOut(BaseModel):
    line: int
    person: LinePersonOut
    entry: EntryOut


class BatchEntriesOut(BaseModel):
    lines: list[BatchLineOut]
    next_after: int | None  # the line to read the next page after


class BatchDecidedOut(BaseModel):
    batch_id: UUID
    status: ContributionStatus
    decision_id: UUID
    statements: int  # published, hidden or shown again
    left_out: int  # the lines an acceptance did not publish


def _entry(entry: EntryV1) -> EntryOut:
    locator = entry.locator
    return EntryOut(
        text=entry.text,
        language=entry.language,
        source_url=entry.source.url,
        source_kind=entry.source.kind,
        spoken_at=None if entry.spoken_at is None else entry.spoken_at.written(),
        start_ms=None if locator is None else locator.start_ms,
        end_ms=None if locator is None else locator.end_ms,
    )


def _person_of(entry: EntryV1, persons: Mapping[str, Person]) -> LinePersonOut:
    qid = entry.person.wikidata_qid
    person = persons.get(qid)
    if person is None or person.status is not PersonStatus.ACTIVE:
        return LinePersonOut(wikidata_qid=qid, id=None, name=None)
    return LinePersonOut(wikidata_qid=qid, id=person.id, name=person.display_name)


def _sheet(sheet: BatchSheet) -> BatchSheetOut:
    batch = sheet.batch
    return BatchSheetOut(
        id=batch.id,
        status=batch.status,
        created_at=batch.created_at,
        importer_handle=sheet.importer_handle,
        account_deleted=sheet.account_deleted,
        licence=sheet.licence,
        entries=sheet.entries,
        skipped=sheet.skipped,
        statements=sheet.statements,
        contradicted=sheet.contradicted,
        sample=[
            SampledLineOut(
                line=line.line,
                person=_person_of(line.entry, sheet.persons),
                entry=_entry(line.entry),
                verdict=line.verdict,
                checks=[_check(check) for check in line.checks],
            )
            for line in sheet.sample
        ],
        earlier=[
            EarlierBatchOut(
                id=each.id,
                created_at=each.created_at,
                status=each.status,
                contradicted=each.contradicted,
            )
            for each in sheet.earlier
        ],
        decisions=[_decision(decision) for decision in sheet.decisions],
        appeal=_appeal(sheet.appeal),
    )


def _decided(decided: BatchDecision) -> BatchDecidedOut:
    return BatchDecidedOut(
        batch_id=decided.batch.id,
        status=decided.batch.status,
        decision_id=decided.action.id,
        statements=decided.statements,
        left_out=decided.left_out,
    )


@router.get("", responses=_READ)
async def waiting_batches(
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewBatches, Depends(get_review_batches)],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=CONTRIBUTIONS_PAGE_MAX)] = CONTRIBUTIONS_PAGE_MAX,
) -> BatchesOut:
    """The batches that wait for a decision, oldest first; ``cursor`` is the ``next_cursor``
    of the page before."""
    try:
        queue = await desk.queue(session.user, cursor=cursor, limit=limit)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    except _REFUSALS as error:
        raise _refused(error) from None
    return BatchesOut(
        items=[
            BatchItemOut(
                id=item.batch.id,
                status=item.batch.status,
                created_at=item.batch.created_at,
                importer_handle=item.importer_handle,
                account_deleted=item.account_deleted,
                entries=item.entries,
                contradicted=item.contradicted,
                appealed=item.appealed,
            )
            for item in queue.items
        ],
        next_cursor=queue.next_cursor,
    )


@router.get("/{batch_id}", responses=_READ)
async def batch_sheet(
    batch_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewBatches, Depends(get_review_batches)],
) -> BatchSheetOut:
    """The batch as a moderator reads it: its sampled lines with every check (the contradicted
    first), the importer's earlier batches, the decisions taken and the appeal that waits."""
    try:
        return _sheet(await desk.sheet(session.user, ContributionId(batch_id)))
    except _REFUSALS as error:
        raise _refused(error) from None


@router.get("/{batch_id}/entries", responses=_READ)
async def batch_entries(
    batch_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewBatches, Depends(get_review_batches)],
    after: Annotated[int | None, Query(ge=0)] = None,
    limit: Annotated[int, Query(ge=1, le=ENTRIES_PAGE_MAX)] = ENTRIES_PAGE,
) -> BatchEntriesOut:
    """A page of the lines of the batch, in the order of the file, after the line ``after``."""
    try:
        page = await desk.entries(session.user, ContributionId(batch_id), after=after, limit=limit)
    except _REFUSALS as error:
        raise _refused(error) from None
    return BatchEntriesOut(
        lines=[
            BatchLineOut(
                line=each.line,
                person=_person_of(each.entry, page.persons),
                entry=_entry(each.entry),
            )
            for each in page.lines
        ],
        next_after=page.next_after,
    )


@router.post(
    "/{batch_id}/approval", dependencies=[Depends(require_trusted_origin)], responses=_DECIDE
)
async def accept_batch(
    batch_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewBatches, Depends(get_review_batches)],
) -> BatchDecidedOut:
    """Publish the lines of the batch its sample and the rules of the site allow, in the name
    of its importer, at the level « Vérifiée sur un échantillon ». Its importer is told by mail."""
    try:
        decided = await desk.accept(
            session.user, ContributionId(batch_id), facts=body.facts, ground=body.ground
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)


@router.post(
    "/{batch_id}/refusal", dependencies=[Depends(require_trusted_origin)], responses=_DECIDE
)
async def refuse_batch(
    batch_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewBatches, Depends(get_review_batches)],
) -> BatchDecidedOut:
    """Refuse the batch with both reasons: nothing is published; its facts are sent to its
    importer."""
    try:
        decided = await desk.refuse(
            session.user, ContributionId(batch_id), facts=body.facts, ground=body.ground
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)


@router.post(
    "/{batch_id}/withdrawal", dependencies=[Depends(require_trusted_origin)], responses=_DECIDE
)
async def withdraw_batch(
    batch_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewBatches, Depends(get_review_batches)],
) -> BatchDecidedOut:
    """Withdraw a published batch: its public statements are hidden, the open reports on them
    closed and their notifiers told."""
    try:
        decided = await desk.withdraw(
            session.user, ContributionId(batch_id), facts=body.facts, ground=body.ground
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)


@router.post(
    "/{batch_id}/restoration", dependencies=[Depends(require_trusted_origin)], responses=_DECIDE
)
async def restore_batch(
    batch_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewBatches, Depends(get_review_batches)],
) -> BatchDecidedOut:
    """Lift the withdrawal of the batch: only the statements it hid are public again; an
    appeal of the withdrawal is answered."""
    try:
        decided = await desk.restore(
            session.user, ContributionId(batch_id), facts=body.facts, ground=body.ground
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)


@router.post(
    "/{batch_id}/upholding", dependencies=[Depends(require_trusted_origin)], responses=_DECIDE
)
async def uphold_batch(
    batch_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReviewBatches, Depends(get_review_batches)],
) -> BatchDecidedOut:
    """Answer the appeal of the withdrawal of the batch by keeping it (409 when none waits)."""
    try:
        decided = await desk.uphold(
            session.user, ContributionId(batch_id), facts=body.facts, ground=body.ground
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)
