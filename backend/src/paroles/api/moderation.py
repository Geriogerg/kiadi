# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moderation on the site (roadmap S25, ADR-0036): a moderator decides on the contributions the
checks held.

Only a moderator's session reaches these routes (401 without a session, 403 for any other
account, or a moderator's demoted since it signed in); a decision comes only from the site's
origin. A moderator reads everything the checks found, internal codes and the copy of the page
included; no answer is stored by a cache nor indexed, nor is a refusal, and no refusal repeats
what was sent.
"""

from collections.abc import Mapping
from datetime import date, datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from paroles.adapters.sources.wikidata import LANGUAGES
from paroles.api.accounts import signed_in
from paroles.api.contributions import CONTRIBUTIONS_PAGE_MAX, ProposedPersonOut
from paroles.api.deps import (
    get_appeal_desk,
    get_decide_persons,
    get_feedback_desk,
    get_moderation_desk,
    get_report_desk,
    get_review,
    no_index,
    no_store,
)
from paroles.api.errors import FieldConflictError, FieldRefusedError, problem_responses
from paroles.api.intake import RAW
from paroles.api.security import require_trusted_origin
from paroles.application.appeal_desk import AppealDesk
from paroles.application.decide_persons import DecidePersons, PersonDecision, ProposedPerson
from paroles.application.feedback_desk import FeedbackDesk
from paroles.application.moderation_desk import ModerationDesk
from paroles.application.report_desk import ReportDesk, ReportFile, ReportItem, priority_rank
from paroles.application.review_contributions import (
    QueueItem,
    ReviewContributions,
    ReviewDecision,
)
from paroles.domain.appeal import Appeal, AppealAnswer
from paroles.domain.dates import format_partial_date
from paroles.domain.entities import Person, Statement, VerificationCheck
from paroles.domain.entry_format import DEFAULT_MAX_TEXT_CHARS, EntryV1
from paroles.domain.enums import (
    AppealStatus,
    Attestation,
    CheckKind,
    CheckResult,
    ContributionStatus,
    DatePrecision,
    FeedbackOutcome,
    ModerationActionKind,
    PersonKind,
    ReportCategory,
    ReportStatus,
    ReportTargetType,
    SourceKind,
    StanceLabel,
    Visibility,
)
from paroles.domain.errors import (
    AccountGoneError,
    AssemblyReferenceTakenError,
    AttestationMissingError,
    BatchWithdrawnError,
    ChangedSincePreviewError,
    ConflictError,
    CopyMissingError,
    DirectoryError,
    InvalidCursorError,
    InvalidTransition,
    InvariantViolationError,
    KnownPersonError,
    ModerationRefusedError,
    NotApprovableError,
    NotFoundError,
    PersonNotAcceptableError,
    PersonRefusal,
    ReasonsNameANotifierError,
)
from paroles.domain.feedback import FeedbackCase, FeedbackReview
from paroles.domain.ids import AppealId, ContributionId, ReportId
from paroles.domain.moderation import REASON_MAX_CHARS, ModerationAction, Report, ReportMeasure
from paroles.domain.person_proposal import NAME_MAX_CHARS
from paroles.domain.review import Approvable, ApprovalRefusal
from paroles.ports.auth import SignedIn

NOT_A_MODERATOR = "Only a moderator decides."
NO_SUCH_CONTRIBUTION = "No such contribution to review."
NOT_WAITING = "Only a contribution that waits for a moderator is decided."

router = APIRouter(
    prefix="/v1/moderation",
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


class ReviewedPersonOut(BaseModel):
    id: UUID
    name: str


class QueueItemOut(BaseModel):
    """A held contribution in the queue: whose words, who sent them, and the codes of the checks
    that held it."""

    id: UUID
    created_at: datetime
    person: ReviewedPersonOut | None  # null if no person holds its Wikidata ID anymore
    contributor_handle: str
    account_deleted: bool
    text: str
    source_url: str
    source_kind: SourceKind
    held_for: list[str]
    appealed: bool  # reopened by its contributor's appeal (S25c)


class QueueOut(BaseModel):
    """A page of the held contributions, oldest first."""

    items: list[QueueItemOut]
    next_cursor: str | None


class EntryOut(BaseModel):
    """The words as they were sent, with their source."""

    text: str
    language: str
    source_url: str
    source_kind: SourceKind
    spoken_at: str | None
    start_ms: int | None
    end_ms: int | None


class ReviewCheckOut(BaseModel):
    """A check of the last decision, as a moderator reads it: its internal code and details."""

    kind: CheckKind
    result: CheckResult
    code: str | None
    details: dict[str, object]


class OverlapOut(BaseModel):
    """A statement the words overlap, whatever its visibility."""

    id: UUID
    text: str
    visibility: Visibility


class EvidenceOut(BaseModel):
    """The copy of the page the checks read."""

    final_url: str
    captured_at: datetime
    content_type: str | None


class ReviewDecisionOut(BaseModel):
    """A decision already taken on the contribution, with both its reasons."""

    id: UUID
    action: ModerationActionKind
    facts: str
    ground: str
    attestations: list[Attestation]
    decided_at: datetime | None


class ModerationAppealOut(BaseModel):
    """The appeal that reopened an item (S25c): the decision it contests, when it came, and
    what its contributor wrote (read by the moderators only; never logged)."""

    id: UUID
    decision_id: UUID
    created_at: datetime
    explanation: str


def _appeal(appeal: Appeal | None) -> ModerationAppealOut | None:
    if appeal is None:
        return None
    if appeal.created_at is None:  # read from the database: set
        raise LookupError("an appeal without its time")
    return ModerationAppealOut(
        id=appeal.id,
        decision_id=appeal.decision_id,
        created_at=appeal.created_at,
        explanation=appeal.explanation,
    )


class ReviewItemOut(BaseModel):
    id: UUID
    status: ContributionStatus
    created_at: datetime
    person: ReviewedPersonOut | None
    contributor_handle: str
    account_deleted: bool
    entry: EntryOut
    checks: list[ReviewCheckOut]
    overlaps: list[OverlapOut]
    evidence: EvidenceOut | None
    decisions: list[ReviewDecisionOut]
    appeal: ModerationAppealOut | None  # the open appeal that reopened it (S25c)


class FindingOut(BaseModel):
    """What a check found on the kept copy: its internal code and, for the words' check, the
    other codes it found (a cut quote may also be outside quotation marks)."""

    kind: CheckKind
    result: CheckResult
    code: str
    also: list[str]


class BasisOut(BaseModel):
    """What an approval would publish (``text``: the page's own characters when ``from_page``),
    and what its moderator must attest; or why none can (``refusal``, a fixed word)."""

    approvable: bool
    text: str | None
    from_page: bool | None
    needs: list[Attestation]
    refusal: ApprovalRefusal | None


class PreviewOut(BaseModel):
    """The checks run again on the kept copy, the copy as they read it (its paragraphs), and
    what an approval would publish."""

    findings: list[FindingOut]
    basis: BasisOut
    page: list[str]


class _Reasons(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facts: str = Field(max_length=RAW * REASON_MAX_CHARS)
    ground: str = Field(max_length=RAW * REASON_MAX_CHARS)


class ApprovalIn(_Reasons):
    """An approval: both reasons, the words the preview showed, and what the moderator
    attests."""

    expected_text: str = Field(max_length=RAW * DEFAULT_MAX_TEXT_CHARS)
    attestations: list[Attestation] = Field(max_length=len(Attestation))


class RejectionIn(_Reasons):
    """A refusal: both reasons; the facts are sent to the contributor."""


class DecidedOut(BaseModel):
    contribution_id: UUID
    status: ContributionStatus
    statement_id: UUID | None  # the statement an approval published
    decision_id: UUID


def _person(person: Person | None) -> ReviewedPersonOut | None:
    return None if person is None else ReviewedPersonOut(id=person.id, name=person.display_name)


def _queue_item(item: QueueItem) -> QueueItemOut:
    entry = EntryV1.model_validate(item.contribution.payload)
    return QueueItemOut(
        id=item.contribution.id,
        created_at=item.contribution.created_at,
        person=_person(item.person),
        contributor_handle=item.contributor_handle,
        account_deleted=item.account_deleted,
        text=entry.text,
        source_url=entry.source.url,
        source_kind=entry.source.kind,
        held_for=list(item.held_for),
        appealed=item.appealed,
    )


def _check(check: VerificationCheck) -> ReviewCheckOut:
    return ReviewCheckOut(
        kind=check.kind, result=check.result, code=check.code, details=dict(check.details)
    )


def _overlap(statement: Statement) -> OverlapOut:
    return OverlapOut(id=statement.id, text=statement.text, visibility=statement.visibility)


def _decision(decision: ModerationAction) -> ReviewDecisionOut:
    return ReviewDecisionOut(
        id=decision.id,
        action=decision.action,
        facts=decision.facts_and_circumstances,
        ground=decision.legal_or_policy_ground,
        attestations=sorted(decision.attestations),
        decided_at=decision.created_at,
    )


def _decided(decided: ReviewDecision) -> DecidedOut:
    return DecidedOut(
        contribution_id=decided.contribution.id,
        status=decided.contribution.status,
        statement_id=decided.statement_id,
        decision_id=decided.action.id,
    )


# What a moderator may not do now, in fixed words; a subclass before its parent.
_REFUSED: tuple[tuple[type[Exception], HTTPStatus, str], ...] = (
    (ModerationRefusedError, HTTPStatus.FORBIDDEN, NOT_A_MODERATOR),
    (NotFoundError, HTTPStatus.NOT_FOUND, NO_SUCH_CONTRIBUTION),
    (InvalidTransition, HTTPStatus.CONFLICT, NOT_WAITING),
    (
        ChangedSincePreviewError,
        HTTPStatus.CONFLICT,
        "The words to publish changed since the preview.",
    ),
    (CopyMissingError, HTTPStatus.CONFLICT, "The copy of the page is gone."),
    (AccountGoneError, HTTPStatus.CONFLICT, "Its account was deleted: it can only be refused."),
    (AttestationMissingError, HTTPStatus.UNPROCESSABLE_ENTITY, "Attest what the words need."),
    (InvariantViolationError, HTTPStatus.UNPROCESSABLE_ENTITY, "Write the facts and the ground."),
)
_REFUSALS: tuple[type[Exception], ...] = (
    *(kind for kind, _, _ in _REFUSED),
    NotApprovableError,
)


def _refused(error: Exception) -> HTTPException:
    """The answer to what a moderator may not do now."""
    if isinstance(error, NotApprovableError):  # its code is a fixed word (domain.review)
        return HTTPException(
            HTTPStatus.CONFLICT, detail=f"The checks refuse an approval: {error.code}."
        )
    for kind, status, detail in _REFUSED:
        if isinstance(error, kind):
            return HTTPException(status, detail=detail)
    raise error


@router.get("/contributions", responses=_READ)
async def held_contributions(
    session: Annotated[SignedIn, Depends(signed_in)],
    review: Annotated[ReviewContributions, Depends(get_review)],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=CONTRIBUTIONS_PAGE_MAX)] = CONTRIBUTIONS_PAGE_MAX,
) -> QueueOut:
    """The contributions the checks held for a moderator, oldest first; ``cursor`` is the
    ``next_cursor`` of the page before."""
    try:
        queue = await review.queue(session.user, cursor=cursor, limit=limit)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    except _REFUSALS as error:
        raise _refused(error) from None
    return QueueOut(
        items=[_queue_item(item) for item in queue.items],
        next_cursor=queue.next_cursor,
    )


@router.get("/contributions/{contribution_id}", responses=_READ)
async def held_contribution(
    contribution_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    review: Annotated[ReviewContributions, Depends(get_review)],
) -> ReviewItemOut:
    """A held contribution as a moderator reads it: as it was sent, every check of its last
    decision, the statements it overlaps, the copy its checks read, and the decisions taken."""
    try:
        item = await review.item(session.user, ContributionId(contribution_id))
    except _REFUSALS as error:
        raise _refused(error) from None
    entry, locator = item.entry, item.entry.locator
    return ReviewItemOut(
        id=item.contribution.id,
        status=item.contribution.status,
        created_at=item.contribution.created_at,
        person=_person(item.person),
        contributor_handle=item.contributor_handle,
        account_deleted=item.account_deleted,
        entry=EntryOut(
            text=entry.text,
            language=entry.language,
            source_url=entry.source.url,
            source_kind=entry.source.kind,
            spoken_at=None if entry.spoken_at is None else entry.spoken_at.written(),
            start_ms=None if locator is None else locator.start_ms,
            end_ms=None if locator is None else locator.end_ms,
        ),
        checks=[_check(check) for check in item.checks],
        overlaps=[_overlap(statement) for statement in item.overlaps],
        evidence=None
        if item.evidence is None
        else EvidenceOut(
            final_url=item.evidence.final_url,
            captured_at=item.evidence.captured_at,
            content_type=item.evidence.content_type,
        ),
        decisions=[_decision(decision) for decision in item.decisions],
        appeal=_appeal(item.appeal),
    )


@router.post(
    "/contributions/{contribution_id}/preview",
    dependencies=[Depends(require_trusted_origin)],
    responses=_READ,  # a copy gone reads as no copy: never a conflict
)
async def preview_contribution(
    contribution_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    review: Annotated[ReviewContributions, Depends(get_review)],
) -> PreviewOut:
    """The checks of the held contribution run again on its kept copy, never on the page as it
    is today, and what an approval would publish. Nothing is stored."""
    try:
        preview = await review.preview(session.user, ContributionId(contribution_id))
    except _REFUSALS as error:
        raise _refused(error) from None
    basis = preview.basis
    return PreviewOut(
        findings=[
            FindingOut(
                kind=finding.kind,
                result=finding.result,
                code=finding.code,
                also=_also(finding.extra.get("also")),
            )
            for finding in preview.findings
        ],
        basis=BasisOut(
            approvable=True,
            text=basis.text,
            from_page=basis.from_page,
            needs=sorted(basis.needs),
            refusal=None,
        )
        if isinstance(basis, Approvable)
        else BasisOut(approvable=False, text=None, from_page=None, needs=[], refusal=basis.refusal),
        page=list(preview.page),
    )


@router.post(
    "/contributions/{contribution_id}/approval",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def approve_contribution(
    contribution_id: UUID,
    body: ApprovalIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    review: Annotated[ReviewContributions, Depends(get_review)],
) -> DecidedOut:
    """Publish the held contribution, human verified, with the words the preview showed
    (``expected_text``; 409 if they changed since), once the moderator attests what they need
    (422 otherwise). Its contributor is told by mail."""
    try:
        decided = await review.approve(
            session.user,
            ContributionId(contribution_id),
            facts=body.facts,
            ground=body.ground,
            expected_text=body.expected_text,
            attestations=frozenset(body.attestations),
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)


@router.post(
    "/contributions/{contribution_id}/rejection",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def reject_contribution(
    contribution_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    review: Annotated[ReviewContributions, Depends(get_review)],
) -> DecidedOut:
    """Refuse the held contribution with both reasons; its facts are sent to its contributor.
    A deleted account's is refused too, and told to no one."""
    try:
        decided = await review.reject(
            session.user, ContributionId(contribution_id), facts=body.facts, ground=body.ground
        )
    except _REFUSALS as error:
        raise _refused(error) from None
    return _decided(decided)


def _also(found: object) -> list[str]:
    """The other codes of the words' check, as it stored them."""
    return [str(code) for code in found] if isinstance(found, tuple) else []


# --- Proposed persons (S25b) ---------------------------------------------------------------

PERSONS = "/persons"
NO_SUCH_PERSON = "No such proposed person."
_QID_PATTERN = r"^Q[1-9][0-9]*$"
_QID_MAX = 16  # Q and up to 15 digits: far beyond Wikidata's items
_REFERENCE_PATTERN = r"^PA[1-9][0-9]*$"  # the Assembly's reference of a member (P4123)
_REFERENCE_MAX = 17  # PA and up to 15 digits


class ProposedPersonItemOut(BaseModel):
    """A proposed person, as a moderator reads them: what the proposal says, who sent it, the
    person of the site who already holds its Wikidata item (``known``, added since), and the
    decisions taken on it (none in the list)."""

    id: UUID
    status: ContributionStatus
    created_at: datetime
    contributor_handle: str
    account_deleted: bool
    proposed_person: ProposedPersonOut
    known: ReviewedPersonOut | None
    decisions: list[ReviewDecisionOut]
    appealed: bool  # proposed again by its contributor's appeal (S25c)
    appeal: ModerationAppealOut | None  # that appeal (none in the list)


class ProposedPersonsOut(BaseModel):
    """A page of the proposed persons that wait for a moderator, oldest first."""

    items: list[ProposedPersonItemOut]
    next_cursor: str | None


class WikidataAffiliationOut(BaseModel):
    """A party or a position, as Wikidata states it; a date as precise as it says."""

    org_wikidata_qid: str
    org_label: str
    role: str
    start: str | None
    end: str | None


class PersonPreviewOut(BaseModel):
    """A Wikidata item as an acceptance would read it: whether it exists and is a human's, its
    labels (``names``: the names an acceptance takes), its other names, its citizenship and
    affiliations, and the person of the site who already holds it. Nothing is stored."""

    wikidata_qid: str
    in_wikidata: bool
    human: bool
    names: list[str]
    aliases: list[str]
    country_codes: list[str]
    affiliations: list[WikidataAffiliationOut]
    known: ReviewedPersonOut | None
    # The person of the site who already holds the item's Assembly reference, if another one:
    # an acceptance would be refused (an_reference_taken).
    reference_known: ReviewedPersonOut | None
    # The item's reference at the Assembly (P4123) an acceptance keeps: the person's speeches
    # there are then attributed by it. None when Wikidata gives none, or more than one.
    an_actor_ref: str | None


class PersonPreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wikidata_qid: str = Field(pattern=_QID_PATTERN, max_length=_QID_MAX)


class AcceptanceIn(_Reasons):
    """An acceptance: the Wikidata item, one of its labels as the person's name, their kind,
    and both reasons."""

    wikidata_qid: str = Field(pattern=_QID_PATTERN, max_length=_QID_MAX)
    display_name: str = Field(max_length=RAW * NAME_MAX_CHARS)
    kind: PersonKind
    # The Assembly reference the preview showed (null: none): the one the person keeps. Another
    # one in Wikidata now is a 409 (item_changed): read the item again.
    an_actor_ref: str | None = Field(pattern=_REFERENCE_PATTERN, max_length=_REFERENCE_MAX)


class PersonDecidedOut(BaseModel):
    contribution_id: UUID
    status: ContributionStatus
    person_id: UUID | None  # the person an acceptance wrote
    decision_id: UUID


def _proposed_person(read: ProposedPerson, *, in_full: bool) -> ProposedPersonItemOut:
    """A proposed person; ``in_full``: as its page reads it (its decisions and its appeal),
    else as the list shows it."""
    proposal = read.proposal
    return ProposedPersonItemOut(
        id=read.contribution.id,
        status=read.contribution.status,
        created_at=read.contribution.created_at,
        contributor_handle=read.contributor_handle,
        account_deleted=read.account_deleted,
        proposed_person=ProposedPersonOut(
            name=proposal.name,
            public_role=proposal.public_role,
            source_url=proposal.source_url,
            wikidata_qid=proposal.wikidata_qid,
        ),
        known=_person(read.known),
        decisions=[_decision(decision) for decision in read.decisions],
        appealed=read.appeal is not None,
        appeal=_appeal(read.appeal) if in_full else None,
    )


def _moment(day: date | None, precision: DatePrecision | None) -> str | None:
    return None if day is None or precision is None else format_partial_date(day, precision)


def _names(labels: Mapping[str, str]) -> list[str]:
    """The labels of an item, each once: French first, then the shared one, then English."""
    order = [labels[language] for language in LANGUAGES if language in labels]
    order += [label for language, label in sorted(labels.items()) if language not in LANGUAGES]
    return list(dict.fromkeys(order))


def _person_decided(decided: PersonDecision) -> PersonDecidedOut:
    return PersonDecidedOut(
        contribution_id=decided.contribution.id,
        status=decided.contribution.status,
        person_id=decided.person_id,
        decision_id=decided.action.id,
    )


_UNREACHABLE = "Wikidata cannot be reached: try again later."
# What a moderator may not do now with a proposed person, in fixed words.
_PERSON_REFUSED: tuple[tuple[type[Exception], HTTPStatus, str], ...] = (
    (ModerationRefusedError, HTTPStatus.FORBIDDEN, NOT_A_MODERATOR),
    (NotFoundError, HTTPStatus.NOT_FOUND, NO_SUCH_PERSON),
    (InvalidTransition, HTTPStatus.CONFLICT, "Only a person who waits for a moderator is decided."),
    (AccountGoneError, HTTPStatus.CONFLICT, "Its account was deleted."),
    (DirectoryError, HTTPStatus.SERVICE_UNAVAILABLE, _UNREACHABLE),
    (InvariantViolationError, HTTPStatus.UNPROCESSABLE_ENTITY, "Write the facts and the ground."),
)
# Every writer of a person holds one lock and checks what it writes (S25): a write the database
# still refuses is a fault of the site, a 500 reported, not a refusal.
_PERSON_REFUSALS: tuple[type[Exception], ...] = (
    AssemblyReferenceTakenError,
    ChangedSincePreviewError,
    KnownPersonError,
    PersonNotAcceptableError,
    *(kind for kind, _, _ in _PERSON_REFUSED),
)
# The field a refusal of an acceptance is about.
_REFUSED_FIELD = {
    PersonRefusal.NOT_IN_WIKIDATA: "wikidata_qid",
    PersonRefusal.NOT_A_HUMAN: "wikidata_qid",
    PersonRefusal.NOT_A_LABEL: "display_name",
}


def _person_refused(error: Exception) -> Exception:
    """The answer to what a moderator may not do now with a proposed person."""
    if isinstance(error, AssemblyReferenceTakenError):
        return FieldConflictError(
            "The item's Assembly reference is another person's.",
            field="wikidata_qid",
            reason="an_reference_taken",
            existing_id=error.person_id,
        )
    if isinstance(error, ChangedSincePreviewError):
        return FieldConflictError(
            "The item's Assembly reference changed since it was read.",
            field="an_actor_ref",
            reason="item_changed",
        )
    if isinstance(error, KnownPersonError):
        return FieldConflictError(
            "This person is on the site.",
            field="wikidata_qid",
            reason="known",
            existing_id=error.person_id,
        )
    if isinstance(error, PersonNotAcceptableError):
        return FieldRefusedError(
            field=(_REFUSED_FIELD[error.code],), rule=str(error), reason=error.code.value
        )
    for kind, status, detail in _PERSON_REFUSED:
        if isinstance(error, kind):
            return HTTPException(status, detail=detail)
    raise error


@router.get(PERSONS, responses=_READ)
async def proposed_persons(
    session: Annotated[SignedIn, Depends(signed_in)],
    decide: Annotated[DecidePersons, Depends(get_decide_persons)],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=CONTRIBUTIONS_PAGE_MAX)] = CONTRIBUTIONS_PAGE_MAX,
) -> ProposedPersonsOut:
    """The persons proposed by persons' accounts that wait for a moderator, oldest first;
    ``cursor`` is the ``next_cursor`` of the page before."""
    try:
        page = await decide.queue(session.user, cursor=cursor, limit=limit)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    except _PERSON_REFUSALS as error:
        raise _person_refused(error) from None
    return ProposedPersonsOut(
        items=[_proposed_person(each, in_full=False) for each in page.items],
        next_cursor=page.next_cursor,
    )


@router.get(PERSONS + "/{contribution_id}", responses=_READ)
async def proposed_person(
    contribution_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    decide: Annotated[DecidePersons, Depends(get_decide_persons)],
) -> ProposedPersonItemOut:
    """A proposed person as a moderator reads them, with the decisions taken."""
    try:
        read = await decide.item(session.user, ContributionId(contribution_id))
    except _PERSON_REFUSALS as error:
        raise _person_refused(error) from None
    return _proposed_person(read, in_full=True)


@router.post(
    PERSONS + "/{contribution_id}/preview",
    dependencies=[Depends(require_trusted_origin)],
    responses=_READ,
)
async def preview_person(
    contribution_id: UUID,
    body: PersonPreviewIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    decide: Annotated[DecidePersons, Depends(get_decide_persons)],
) -> PersonPreviewOut:
    """The Wikidata item ``wikidata_qid`` as an acceptance of the proposed person would read
    it (503 while Wikidata cannot be reached). Nothing is stored."""
    try:
        preview = await decide.preview(
            session.user, ContributionId(contribution_id), qid=body.wikidata_qid
        )
    except _PERSON_REFUSALS as error:
        raise _person_refused(error) from None
    found = preview.item
    return PersonPreviewOut(
        wikidata_qid=preview.qid,
        an_actor_ref=preview.an_actor_ref,
        in_wikidata=found is not None,
        human=found is not None and found.is_human,
        names=[] if found is None else _names(found.labels),
        aliases=[] if found is None else list(found.aliases),
        country_codes=[] if found is None else list(found.country_codes),
        affiliations=[]
        if found is None
        else [
            WikidataAffiliationOut(
                org_wikidata_qid=each.org_wikidata_qid,
                org_label=each.org_label,
                role=each.role,
                start=_moment(each.start_date, each.start_precision),
                end=_moment(each.end_date, each.end_precision),
            )
            for each in found.affiliations
        ],
        known=_person(preview.known),
        reference_known=_person(preview.reference_known),
    )


@router.post(
    PERSONS + "/{contribution_id}/acceptance",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def accept_person(
    contribution_id: UUID,
    body: AcceptanceIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    decide: Annotated[DecidePersons, Depends(get_decide_persons)],
) -> PersonDecidedOut:
    """Write the proposed person as their Wikidata item gives them, under one of its labels
    (422 with the field otherwise; 409 with ``existing_id`` if the item is a person of the
    site); they are found at once. Their contributor is told by mail."""
    try:
        decided = await decide.accept(
            session.user,
            ContributionId(contribution_id),
            qid=body.wikidata_qid,
            display_name=body.display_name,
            kind=body.kind,
            an_actor_ref=body.an_actor_ref,
            facts=body.facts,
            ground=body.ground,
        )
    except _PERSON_REFUSALS as error:
        raise _person_refused(error) from None
    return _person_decided(decided)


@router.post(
    PERSONS + "/{contribution_id}/rejection",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def reject_person(
    contribution_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    decide: Annotated[DecidePersons, Depends(get_decide_persons)],
) -> PersonDecidedOut:
    """Refuse the proposed person with both reasons: nothing is written about them; the facts
    are sent to the contributor."""
    try:
        decided = await decide.reject(
            session.user, ContributionId(contribution_id), facts=body.facts, ground=body.ground
        )
    except _PERSON_REFUSALS as error:
        raise _person_refused(error) from None
    return _person_decided(decided)


# --- Appeals of hidden statements (S25c) ---------------------------------------------------

APPEALS = "/appeals"
NO_SUCH_APPEAL = "No such appeal of a decision on a statement."


class ModeratedStatementOut(BaseModel):
    """A statement on a moderators' desk, whatever its visibility."""

    id: UUID
    text: str
    language: str
    visibility: Visibility


class StatementAppealOut(BaseModel):
    """An open appeal of a hidden statement, as the desk lists it: when it came, the statement
    and who it is of, and the decision contested."""

    id: UUID
    created_at: datetime
    statement: ModeratedStatementOut
    person_name: str | None
    contested: ReviewDecisionOut


class StatementAppealsOut(BaseModel):
    """A page of the open appeals of hidden statements, oldest first."""

    items: list[StatementAppealOut]
    next_cursor: str | None


class AppealFileOut(BaseModel):
    """An appeal of a decision on a statement as a moderator reads it: what its contributor
    wrote (read by the moderators only; never logged), where it stands, the statement, and
    every decision taken on it, oldest first."""

    id: UUID
    decision_id: UUID
    status: AppealStatus
    created_at: datetime
    decided_at: datetime | None
    outcome_id: UUID | None
    explanation: str
    statement: ModeratedStatementOut
    person_name: str | None
    decisions: list[ReviewDecisionOut]


class AppealAnswerIn(_Reasons):
    """The answer to an appeal: ``reverse`` restores the statement, ``uphold`` keeps it hidden;
    both reasons are sent to the contributor."""

    answer: AppealAnswer


class AppealDecidedOut(BaseModel):
    appeal_id: UUID
    decision_id: UUID
    action: ModerationActionKind
    visibility: Visibility  # the statement's, once decided


def _moderated_statement(statement: Statement) -> ModeratedStatementOut:
    return ModeratedStatementOut(
        id=statement.id,
        text=statement.text,
        language=statement.language,
        visibility=statement.visibility,
    )


def _created(appeal: Appeal) -> datetime:
    if appeal.created_at is None:  # read from the database: set
        raise LookupError("an appeal without its time")
    return appeal.created_at


def _name(person: Person | None) -> str | None:
    return None if person is None else person.display_name


_APPEAL_REFUSED: tuple[tuple[type[Exception], HTTPStatus, str], ...] = (
    (ModerationRefusedError, HTTPStatus.FORBIDDEN, NOT_A_MODERATOR),
    (NotFoundError, HTTPStatus.NOT_FOUND, NO_SUCH_APPEAL),
    (InvalidTransition, HTTPStatus.CONFLICT, "The statement can no longer be decided so."),
    (InvariantViolationError, HTTPStatus.UNPROCESSABLE_ENTITY, "Write the facts and the ground."),
)
_APPEAL_REFUSALS: tuple[type[Exception], ...] = (
    *(kind for kind, _, _ in _APPEAL_REFUSED),
    ConflictError,
    ReasonsNameANotifierError,
)


def _appeal_refused(error: Exception) -> Exception:
    """The answer to what a moderator may not do on an appeal now, in fixed words."""
    if isinstance(error, BatchWithdrawnError):  # before its parent
        return FieldConflictError(
            "Its batch is withdrawn: restore the batch.",
            field="answer",
            reason="batch_withdrawn",
            existing_id=error.batch_id,
        )
    if isinstance(error, ConflictError):
        return FieldConflictError("The appeal is no longer open.", field="answer", reason="closed")
    if isinstance(error, ReasonsNameANotifierError):  # before its parent
        return FieldRefusedError(field=(), rule=str(error), reason="names_a_notifier")
    for kind, status, detail in _APPEAL_REFUSED:
        if isinstance(error, kind):
            return HTTPException(status, detail=detail)
    raise error


@router.get(APPEALS, responses=_READ)
async def statement_appeals(
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[AppealDesk, Depends(get_appeal_desk)],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=CONTRIBUTIONS_PAGE_MAX)] = CONTRIBUTIONS_PAGE_MAX,
) -> StatementAppealsOut:
    """The open appeals of hidden statements, oldest first, page by page: ``cursor`` is the
    ``next_cursor`` of the page before."""
    try:
        page = await desk.page(session.user, cursor=cursor, limit=limit)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    except _APPEAL_REFUSALS as error:
        raise _appeal_refused(error) from None
    return StatementAppealsOut(
        items=[
            StatementAppealOut(
                id=item.appeal.id,
                created_at=_created(item.appeal),
                statement=_moderated_statement(item.statement),
                person_name=_name(item.person),
                contested=_decision(item.contested),
            )
            for item in page.items
        ],
        next_cursor=page.next_cursor,
    )


@router.get(APPEALS + "/{appeal_id}", responses=_READ)
async def statement_appeal(
    appeal_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[AppealDesk, Depends(get_appeal_desk)],
) -> AppealFileOut:
    """An appeal of a decision on a statement, open or answered, with the decisions taken on
    the statement."""
    try:
        read = await desk.read(session.user, AppealId(appeal_id))
    except _APPEAL_REFUSALS as error:
        raise _appeal_refused(error) from None
    appeal = read.appeal
    return AppealFileOut(
        id=appeal.id,
        decision_id=appeal.decision_id,
        status=appeal.status,
        created_at=_created(appeal),
        decided_at=appeal.decided_at,
        outcome_id=appeal.outcome_id,
        explanation=appeal.explanation,
        statement=_moderated_statement(read.statement),
        person_name=_name(read.person),
        decisions=[_decision(each) for each in read.decisions],
    )


@router.post(
    APPEALS + "/{appeal_id}/decision",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def decide_statement_appeal(
    appeal_id: UUID,
    body: AppealAnswerIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[AppealDesk, Depends(get_appeal_desk)],
) -> AppealDecidedOut:
    """Answer the open appeal with both reasons: ``reverse`` makes the statement public again,
    ``uphold`` keeps it hidden. Final; the contributor is told, and on a restore each notifier
    of the reports the hide answered. A second answer is refused (409 ``closed``), and a restore
    of a line of a withdrawn batch (409 ``batch_withdrawn``: restore the batch first); reasons
    that name a notifier are refused (422 ``names_a_notifier``)."""
    try:
        decided = await desk.decide(
            session.user, AppealId(appeal_id), body.answer, facts=body.facts, ground=body.ground
        )
    except _APPEAL_REFUSALS as error:
        raise _appeal_refused(error) from None
    return AppealDecidedOut(
        appeal_id=appeal_id,
        decision_id=decided.id,
        action=decided.action,
        # The appeal contests a hide: a restore makes the statement public, an uphold keeps it.
        visibility=Visibility.PUBLIC
        if decided.action is ModerationActionKind.RESTORE
        else Visibility.HIDDEN_MODERATED,
    )


REPORTS = "/reports"
NO_SUCH_REPORT = "No such report."


class ReportItemOut(BaseModel):
    """An open report as the desk lists it: what is reported and why, in one word; never who
    sent it, their address nor what they wrote (read one report at a time)."""

    id: UUID
    created_at: datetime
    category: ReportCategory
    priority: bool  # a priority category: listed first
    status: ReportStatus
    target_type: ReportTargetType
    statement: ModeratedStatementOut | None  # null if the statement is not known
    person_name: str | None


class ReportsOut(BaseModel):
    """A page of the open reports, priority categories first, then oldest first."""

    items: list[ReportItemOut]
    next_cursor: str | None


class OtherReportOut(BaseModel):
    """Another open report about the same statement."""

    id: UUID
    created_at: datetime
    category: ReportCategory
    status: ReportStatus


class ReportFileOut(BaseModel):
    """A report as a moderator reads it: what its sender wrote (read by the moderators only;
    never logged), their name, whether they left an address (never the address: the decision is
    mailed by the site), the statement and the passage named, the decisions on the statement,
    oldest first, and the other open reports about it."""

    id: UUID
    created_at: datetime
    category: ReportCategory
    priority: bool
    status: ReportStatus
    target_type: ReportTargetType
    explanation: str
    reporter_name: str | None
    has_address: bool
    email_unreadable: bool  # an address this server's key cannot read: nobody can be told
    decided_at: datetime | None
    decision_id: UUID | None  # the decision that closed it, if any
    statement: ModeratedStatementOut | None
    passage_text: str | None  # the passage a report names, while the statement has it
    person_name: str | None
    decisions: list[ReviewDecisionOut]
    other_reports: list[OtherReportOut]


class ReportActionIn(_Reasons):
    """A measure on the statement a report names: ``hide``, or ``remove_legal``; either closes
    every open report about the statement. The facts go to the contributor, the ground to the
    contributor and each notifier: neither names who reported."""

    action: ReportMeasure


class ReportDecidedOut(BaseModel):
    report_id: UUID
    decision_id: UUID
    action: ModerationActionKind
    visibility: Visibility | None  # the statement's, once decided; null for a rejection


def _report_time(report: Report) -> datetime:
    if report.created_at is None:  # read from the database: set
        raise LookupError("a report without its time")
    return report.created_at


def _report_file(file: ReportFile) -> ReportFileOut:
    report = file.read.report
    return ReportFileOut(
        id=report.id,
        created_at=_report_time(report),
        category=report.category,
        priority=priority_rank(report) == 0,
        status=report.status,
        target_type=report.target_type,
        explanation=report.explanation,
        reporter_name=report.reporter_name,
        has_address=report.reporter_email_encrypted is not None,
        email_unreadable=file.read.email_unreadable,
        decided_at=report.decided_at,
        decision_id=report.decision_id,
        statement=None if file.statement is None else _moderated_statement(file.statement),
        passage_text=file.passage_text,
        person_name=_name(file.person),
        decisions=[_decision(each) for each in file.decisions],
        other_reports=[
            OtherReportOut(
                id=each.id,
                created_at=_report_time(each),
                category=each.category,
                status=each.status,
            )
            for each in file.others
        ],
    )


def _report_item(item: ReportItem) -> ReportItemOut:
    report = item.report
    return ReportItemOut(
        id=report.id,
        created_at=_report_time(report),
        category=report.category,
        priority=priority_rank(report) == 0,
        status=report.status,
        target_type=report.target_type,
        statement=None if item.statement is None else _moderated_statement(item.statement),
        person_name=_name(item.person),
    )


@router.get(REPORTS, responses=_READ)
async def open_reports(
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReportDesk, Depends(get_report_desk)],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=CONTRIBUTIONS_PAGE_MAX)] = CONTRIBUTIONS_PAGE_MAX,
) -> ReportsOut:
    """The open reports, priority categories first, then oldest first, page by page:
    ``cursor`` is the ``next_cursor`` of the page before."""
    try:
        page = await desk.page(session.user, cursor=cursor, limit=limit)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    except ModerationRefusedError:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=NOT_A_MODERATOR) from None
    return ReportsOut(
        items=[_report_item(item) for item in page.items], next_cursor=page.next_cursor
    )


@router.post(
    REPORTS + "/{report_id}/reading",
    dependencies=[Depends(require_trusted_origin)],
    responses=_READ,
)
async def read_report(
    report_id: UUID,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReportDesk, Depends(get_report_desk)],
) -> ReportFileOut:
    """Read a report with who sent it: a POST, as every reading is recorded in the audit log
    (who read, never what). A report received or acknowledged is now in review."""
    try:
        file = await desk.read(session.user, ReportId(report_id))
    except ModerationRefusedError:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=NOT_A_MODERATOR) from None
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_SUCH_REPORT) from None
    return _report_file(file)


_REPORT_REFUSED: tuple[tuple[type[Exception], HTTPStatus, str], ...] = (
    (ModerationRefusedError, HTTPStatus.FORBIDDEN, NOT_A_MODERATOR),
    (NotFoundError, HTTPStatus.NOT_FOUND, NO_SUCH_REPORT),
    (InvariantViolationError, HTTPStatus.UNPROCESSABLE_ENTITY, "Write the facts and the ground."),
)
_REPORT_REFUSALS: tuple[type[Exception], ...] = (
    *(kind for kind, _, _ in _REPORT_REFUSED),
    ConflictError,
    InvalidTransition,
    ReasonsNameANotifierError,
)


def _report_refused(error: Exception) -> Exception:
    """The answer to what a moderator may not do on a report now, in fixed words."""
    if isinstance(error, ConflictError | InvalidTransition):
        return FieldConflictError("The report is closed.", field="action", reason="closed")
    if isinstance(error, ReasonsNameANotifierError):  # before its parent
        return FieldRefusedError(field=(), rule=str(error), reason="names_a_notifier")
    for kind, status, detail in _REPORT_REFUSED:
        if isinstance(error, kind):
            return HTTPException(status, detail=detail)
    raise error


@router.post(
    REPORTS + "/{report_id}/action",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def act_on_report(
    report_id: UUID,
    body: ReportActionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReportDesk, Depends(get_report_desk)],
) -> ReportDecidedOut:
    """Answer the open report with a measure on its statement, with both reasons: it closes
    every open report about the statement; the contributor and each notifier who left an
    address are told. A closed report is refused (409 ``closed``); reasons that name a notifier
    are refused (422 ``names_a_notifier``)."""
    try:
        decided = await desk.decide(
            session.user,
            ReportId(report_id),
            body.action,
            facts=body.facts,
            ground=body.ground,
        )
    except _REPORT_REFUSALS as error:
        raise _report_refused(error) from None
    return ReportDecidedOut(
        report_id=report_id,
        decision_id=decided.id,
        action=decided.action,
        visibility=Visibility.HIDDEN_MODERATED
        if decided.action is ModerationActionKind.HIDE
        else Visibility.REMOVED_LEGAL,
    )


@router.post(
    REPORTS + "/{report_id}/rejection",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def reject_report(
    report_id: UUID,
    body: RejectionIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ReportDesk, Depends(get_report_desk)],
) -> ReportDecidedOut:
    """Reject the open report with both reasons: no measure on its statement. Its notifier,
    if they left an address, is told the decision and its ground; the contributor is not. A
    closed report is refused (409 ``closed``); reasons that name the notifier are refused (422
    ``names_a_notifier``)."""
    try:
        decided = await desk.reject(
            session.user, ReportId(report_id), facts=body.facts, ground=body.ground
        )
    except _REPORT_REFUSALS as error:
        raise _report_refused(error) from None
    return ReportDecidedOut(
        report_id=report_id, decision_id=decided.id, action=decided.action, visibility=None
    )


FEEDBACK = "/feedback"
NO_SUCH_FEEDBACK = "No such feedback."


class FeedbackMethodOut(BaseModel):
    """The method that gave the label: its family, its exact model and its prompt."""

    engine: str
    engine_version: str
    prompt_version: str


class FeedbackPassageOut(BaseModel):
    """The passage the label is about, public or not since."""

    id: UUID
    text: str
    language: str
    visibility: Visibility
    statement_id: UUID


class FeedbackReviewOut(BaseModel):
    """What a moderator made of the feedback; the moderator is not named."""

    outcome: FeedbackOutcome
    reviewed_at: datetime


class FeedbackOut(BaseModel):
    """A reader's feedback on a label, as a moderator reads it: the label shown and its
    method, the label the reader suggested (none if they only disagreed) and their comment
    (none, or erased once dismissed), the passage and who spoke, and the normalized hypothesis
    while a search of it is still stored."""

    id: UUID
    created_at: datetime
    shown: StanceLabel
    method: FeedbackMethodOut
    suggested: StanceLabel | None
    comment: str | None
    passage: FeedbackPassageOut
    person_name: str
    hypothesis: str | None
    review: FeedbackReviewOut | None


class FeedbackListOut(BaseModel):
    items: list[FeedbackOut]
    next_cursor: str | None


class FeedbackReviewIn(BaseModel):
    """``kept`` for the evaluation, or ``dismissed``: its comment is erased at once."""

    model_config = ConfigDict(extra="forbid")

    outcome: FeedbackOutcome


class FeedbackReviewedOut(BaseModel):
    feedback_id: UUID
    outcome: FeedbackOutcome
    reviewed_at: datetime


def _review(review: FeedbackReview | None) -> FeedbackReviewOut | None:
    if review is None:
        return None
    return FeedbackReviewOut(outcome=review.outcome, reviewed_at=review.reviewed_at)


def _feedback(case: FeedbackCase) -> FeedbackOut:
    return FeedbackOut(
        id=case.id,
        created_at=case.created_at,
        shown=case.shown,
        method=FeedbackMethodOut(
            engine=case.engine,
            engine_version=case.engine_version,
            prompt_version=case.prompt_version,
        ),
        suggested=case.suggested,
        comment=case.comment,
        passage=FeedbackPassageOut(
            id=case.passage_id,
            text=case.passage_text,
            language=case.language,
            visibility=case.visibility,
            statement_id=case.statement_id,
        ),
        person_name=case.person_name,
        hypothesis=case.hypothesis,
        review=_review(case.review),
    )


@router.get(FEEDBACK, responses=_READ)
async def feedback_cases(
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[FeedbackDesk, Depends(get_feedback_desk)],
    outcome: FeedbackOutcome | None = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=CONTRIBUTIONS_PAGE_MAX)] = CONTRIBUTIONS_PAGE_MAX,
) -> FeedbackListOut:
    """Readers' feedback on stance labels, oldest first, page by page: the ones no moderator
    reviewed yet, or with ``outcome`` the ones reviewed so. A comment is read here by the
    moderators only, never logged, and erased once its feedback is dismissed."""
    try:
        page = await desk.page(session.user, outcome=outcome, cursor=cursor, limit=limit)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    except ModerationRefusedError:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=NOT_A_MODERATOR) from None
    return FeedbackListOut(
        items=[_feedback(case) for case in page.items], next_cursor=page.next_cursor
    )


@router.post(
    FEEDBACK + "/{feedback_id}/review",
    dependencies=[Depends(require_trusted_origin)],
    responses=_DECIDE,
)
async def review_feedback(
    feedback_id: UUID,
    body: FeedbackReviewIn,
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[FeedbackDesk, Depends(get_feedback_desk)],
) -> FeedbackReviewedOut:
    """Review a feedback once: ``kept`` for the evaluation, or ``dismissed``, which erases its
    comment at once. Nobody is told: the reader left no address. A feedback reviewed already
    is refused (409 ``reviewed``)."""
    try:
        review = await desk.review(session.user, feedback_id, body.outcome)
    except ModerationRefusedError:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=NOT_A_MODERATOR) from None
    except NotFoundError:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_SUCH_FEEDBACK) from None
    except ConflictError:
        raise FieldConflictError(
            "The feedback is reviewed already.", field="outcome", reason="reviewed"
        ) from None
    return FeedbackReviewedOut(
        feedback_id=feedback_id, outcome=review.outcome, reviewed_at=review.reviewed_at
    )


class QueueCountsOut(BaseModel):
    """What waits in each section of the desk: counts only. ``priority_reports`` are among
    ``open_reports``; ``batches`` wait for a decision on the site (S37); the held items of the
    maintainer's imports (S35) and the requests for a right of reply (command line) are not
    decided on the site yet."""

    held: int
    persons: int
    statement_appeals: int
    open_reports: int
    priority_reports: int
    unreviewed_feedback: int
    held_imports: int
    waiting_replies: int
    batches: int  # the batches of entries that wait for a decision (S37)


@router.get("/queue", responses=_READ)
async def moderation_queue(
    session: Annotated[SignedIn, Depends(signed_in)],
    desk: Annotated[ModerationDesk, Depends(get_moderation_desk)],
) -> QueueCountsOut:
    """What waits in each section of the desk, counted: no word, name nor address. It needs
    neither the registry of publishers nor Wikidata."""
    try:
        counts = await desk.counts(session.user)
    except ModerationRefusedError:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=NOT_A_MODERATOR) from None
    return QueueCountsOut(
        held=counts.held,
        persons=counts.persons,
        statement_appeals=counts.statement_appeals,
        open_reports=counts.open_reports,
        priority_reports=counts.priority_reports,
        unreviewed_feedback=counts.unreviewed_feedback,
        held_imports=counts.held_imports,
        waiting_replies=counts.waiting_replies,
        batches=counts.batches,
    )
