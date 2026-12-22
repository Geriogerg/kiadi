# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the contributions the checks held (roadmap S25, ADR-0036).

The queue lists the proposals of statements by persons' accounts that wait for a moderator,
oldest first; it counts what it does not show (the held items of an import, reviewed with their
batch in S37; the reply requests, decided from the command line). Every call re-reads the
moderator's account: one demoted or deleted since its session opened decides nothing.
"""

import asyncio
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from paroles.application.appeals import close_appeal
from paroles.application.contributions import AUDIT_TARGET, audit_transition
from paroles.application.entry_writer import EntryWriter
from paroles.application.moderate_statement import is_moderator
from paroles.application.notify_decisions import DecisionNotifier
from paroles.application.verify_contributions import (
    archive_copy,
    duplicate_finding,
    person_finding,
    publish_contributed,
    x_accounts_of,
)
from paroles.application.verify_entry import (
    EntryChecks,
    Finding,
    XAccounts,
    is_media,
    needs_tweet,
    verify_entry,
)
from paroles.application.worker_loop import WorkLog
from paroles.domain.appeal import Appeal
from paroles.domain.contribution import (
    ContributionCursor,
    ContributionEvent,
    PublicationDecision,
)
from paroles.domain.duplicates import Overlap
from paroles.domain.entities import AppUser, Contribution, Person, Statement, VerificationCheck
from paroles.domain.entry_format import EntryV1
from paroles.domain.enums import (
    AppealStatus,
    Attestation,
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DecisionTarget,
    ModerationActionKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import (
    AccountGoneError,
    AttestationMissingError,
    ChangedSincePreviewError,
    CopyMissingError,
    ModerationRefusedError,
    NotApprovableError,
    NotFoundError,
)
from paroles.domain.ids import ContributionId, ModerationActionId, StatementId, uuid7
from paroles.domain.moderation import ModerationAction, clean_reasons
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.review import Approvable, CheckFound, NotApprovable, approval_basis
from paroles.domain.verification_queue import (
    DECISIONS_GATE,
    ContributionEvidence,
    decision_locks,
)
from paroles.domain.x_addresses import tweet_status_id
from paroles.ports.fetch import FetchedPage
from paroles.ports.page_reader import PageReader
from paroles.ports.repositories import UnitOfWork
from paroles.ports.snapshots import KeptCopies, StagedCopy
from paroles.ports.tweets import Tweet, TweetUnavailable

QUEUE_PAGE = 50


def _silent(event: str, /, **fields: str | int) -> None:
    """A log that says nothing."""


APPROVED = "approved by the moderation"  # the decision's and the revisions' fixed words
REFUSED = "refused by the moderation"
_KIND_ORDER = {kind: rank for rank, kind in enumerate(CheckKind)}


@dataclass(frozen=True, slots=True)
class QueueItem:
    """A held contribution as the queue shows it: whose words, who sent them, and why its
    checks held it (the codes of the checks that did not pass, internal ones included)."""

    contribution: Contribution
    person: Person | None
    contributor_handle: str
    account_deleted: bool
    held_for: tuple[str, ...]
    appealed: bool = False  # reopened by its contributor's appeal (S25c)


@dataclass(frozen=True, slots=True)
class ReviewItem:
    """A held contribution as a moderator reads it: as it was sent, every check of its last
    decision (internal codes and details too), the statements it overlaps whatever their
    visibility, the copy its checks read, and the decisions already taken on it."""

    contribution: Contribution
    entry: EntryV1
    person: Person | None
    contributor_handle: str
    account_deleted: bool
    checks: tuple[VerificationCheck, ...]
    overlaps: tuple[Statement, ...]
    evidence: ContributionEvidence | None
    decisions: tuple[ModerationAction, ...]
    appeal: Appeal | None = None  # the open appeal that reopened it (S25c)


@dataclass(frozen=True, slots=True)
class ReviewPreview:
    """The checks run again on the kept copy (never on the page as it is today), the copy as
    they read it (its paragraphs; none without a copy), and what an approval would publish or
    why none can. Nothing of it is stored."""

    findings: tuple[Finding, ...]
    basis: Approvable | NotApprovable
    page: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _PreRead:
    """Read before the checks of the source run again, outside any transaction."""

    evidence: ContributionEvidence | None
    stored: tuple[VerificationCheck, ...]
    person: Person | None


@dataclass(frozen=True, slots=True)
class _Reading:
    """What a decision rests on: the entry as sent, the checks run again, and the copy."""

    entry: EntryV1
    findings: tuple[Finding, ...]
    basis: Approvable | NotApprovable
    checks: EntryChecks | None
    evidence: ContributionEvidence | None


@dataclass(frozen=True, slots=True)
class ReviewDecision:
    """A decision on a held contribution: the contribution as decided, the statement an
    approval wrote, and the decision itself."""

    contribution: Contribution
    statement_id: StatementId | None
    action: ModerationAction


@dataclass(frozen=True, slots=True)
class ReviewQueue:
    items: tuple[QueueItem, ...]
    next_cursor: str | None


class ReviewContributions:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        copies: KeptCopies,
        reader: PageReader,
        publishers: RegisteredPublishers,
        writer: EntryWriter,
        engine_version: str,
        clock: Callable[[], datetime],
        notifier: DecisionNotifier | None = None,
        log: WorkLog = _silent,
    ) -> None:
        self._uow_factory = uow_factory
        self._notifier = notifier
        self._log = log
        self._copies = copies
        self._reader = reader
        self._publishers = publishers
        self._writer = writer
        self._version = f"{engine_version}+{reader.version}"
        self._clock = clock

    async def queue(
        self, moderator: AppUser, *, cursor: str | None, limit: int = QUEUE_PAGE
    ) -> ReviewQueue:
        """A page of the held contributions, oldest first, from ``cursor``.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            InvalidCursorError: If ``cursor`` is not one this server wrote.
        """
        after = None if cursor is None else ContributionCursor.decode(cursor)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await uow.contributions.held_for_review(after=after, limit=limit + 1)
            shown = found[:limit]
            checks = await uow.checks.of_contributions([each.id for each in shown])
            appealed = await open_appeals(uow, [each.id for each in shown])
            items = tuple(
                [
                    replace(await _queue_item(uow, each, checks), appealed=each.id in appealed)
                    for each in shown
                ]
            )
        last = shown[-1] if len(found) > limit else None
        return ReviewQueue(
            items=items,
            next_cursor=None
            if last is None
            else ContributionCursor(last.created_at, last.id).encode(),
        )

    async def preview(self, moderator: AppUser, contribution_id: ContributionId) -> ReviewPreview:
        """The checks of the held contribution run again on its kept copy, and what an approval
        would publish.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such proposal of a statement by a person's account.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            contribution = await _reviewable(uow, contribution_id)
        reading = await self._read(contribution, copy_gone_ok=True)
        page = reading.checks.page if reading.checks is not None else None
        return ReviewPreview(
            findings=reading.findings,
            basis=reading.basis,
            page=() if page is None else tuple(p.text for p in page.paragraphs),
        )

    async def approve(
        self,
        moderator: AppUser,
        contribution_id: ContributionId,
        *,
        facts: str,
        ground: str,
        expected_text: str,
        attestations: frozenset[Attestation],
    ) -> ReviewDecision:
        """Publish the held contribution, human verified, with the words the checks run again
        on its kept copy give (``expected_text``: those its moderator read in the preview), in
        the name of its contributor; the decision keeps both reasons and the attestations.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such proposal of a statement by a person's account.
            InvalidTransition: If the contribution no longer waits for a moderator.
            AccountGoneError: If its account was deleted.
            CopyMissingError: If its copy is gone, or is not the one its row names.
            NotApprovableError: If the checks run again refuse an approval.
            ChangedSincePreviewError: If an approval would publish other words.
            AttestationMissingError: If the moderator does not attest what the words need.
        """
        facts, ground = clean_reasons(facts, ground)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await _reviewable(uow, contribution_id)
        found.apply(ContributionEvent.APPROVE)  # waits for a moderator, or nothing is read
        entry = EntryV1.model_validate(found.payload)
        pre_read = await self._pre_read(found, entry)
        checks = await asyncio.to_thread(self._reread, entry, pre_read.evidence, pre_read.person)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            _, contribution, appeal = await held_for_decision(uow, found, ContributionEvent.APPROVE)
            checked = entry if checks is None else checks.entry
            await uow.locks.hold_shared((DECISIONS_GATE,))  # no batch accepted meanwhile (S37)
            await uow.locks.hold(_decision_locks(entry, checked))
            # Read once the contribution is locked: the copy its checks read is still its own.
            evidence = await uow.evidence.get(contribution.id)
            if evidence != pre_read.evidence:
                raise CopyMissingError("the copy changed while it was read")
            reading = await self._reading(uow, entry, checks, pre_read.stored, evidence)
            basis = reading.basis
            if isinstance(basis, NotApprovable):
                raise NotApprovableError(basis.refusal.value)
            if basis.text != expected_text:
                raise ChangedSincePreviewError("the words to publish changed since the preview")
            if not basis.needs <= attestations:
                raise AttestationMissingError("the approval lacks what its moderator attests")
            person = await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid)
            if person is None:  # the person check refuses an approval without one
                raise LookupError("an approval without its person")
            for finding in reading.findings:
                await uow.checks.add(
                    finding.check(contribution.id, engine_version=self._version, created_at=now)
                )
            approved = replace(
                contribution.apply(ContributionEvent.APPROVE),
                decided_at=now,
                decision_reason=APPROVED,
            )
            await uow.contributions.set_status(approved)
            await audit_transition(uow, contribution, approved, by=decider.id)
            statement = await publish_contributed(
                uow,
                self._writer,
                EntryV1.model_validate({**checked.to_json_dict(), "text": basis.text}),
                person=person,
                contribution=approved,
                decision=PublicationDecision(
                    ContributionStatus.PUBLISHED,
                    VerificationLevel.HUMAN_VERIFIED,
                    Visibility.PUBLIC,
                ),
                engine_version=self._version,
                reason=APPROVED,
            )
            if evidence is not None:
                await archive_copy(
                    uow,
                    statement,
                    storage_key=evidence.storage_key,
                    sha256=evidence.sha256,
                    captured_at=evidence.captured_at,
                )
            decided = await record_decision(
                uow,
                ModerationAction(
                    id=ModerationActionId(uuid7()),
                    target_type=DecisionTarget.CONTRIBUTION,
                    target_id=contribution.id,
                    action=ModerationActionKind.APPROVE,
                    facts_and_circumstances=facts,
                    legal_or_policy_ground=ground,
                    decided_by=decider.id,
                    sent_to_author=True,
                    attestations=attestations,
                ),
            )
            await close_appeal(uow, appeal, decided, at=now)
            await uow.commit()
        await self._tell(decided)
        return ReviewDecision(approved, statement.id, decided)

    async def reject(
        self, moderator: AppUser, contribution_id: ContributionId, *, facts: str, ground: str
    ) -> ReviewDecision:
        """Refuse the held contribution: nothing is published; the decision keeps both
        reasons, its facts written for the contributor (for no one if its account was deleted).

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such proposal of a statement by a person's account.
            InvalidTransition: If the contribution no longer waits for a moderator.
        """
        facts, ground = clean_reasons(facts, ground)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            found = await _reviewable(uow, contribution_id)
            account, contribution, appeal = await held_for_decision(
                uow, found, ContributionEvent.REJECT
            )
            rejected = replace(
                contribution.apply(ContributionEvent.REJECT),
                decided_at=refused_at(contribution, appeal, now=now),
                decision_reason=REFUSED,
            )
            await uow.contributions.set_status(rejected)
            await audit_transition(uow, contribution, rejected, by=decider.id)
            decided = await record_decision(
                uow,
                ModerationAction(
                    id=ModerationActionId(uuid7()),
                    target_type=DecisionTarget.CONTRIBUTION,
                    target_id=contribution.id,
                    action=ModerationActionKind.REJECT,
                    facts_and_circumstances=facts,
                    legal_or_policy_ground=ground,
                    decided_by=decider.id,
                    sent_to_author=account.deleted_at is None,  # else no one to write to
                ),
            )
            await close_appeal(uow, appeal, decided, at=now)
            await uow.commit()
        await self._tell(decided)
        return ReviewDecision(rejected, None, decided)

    async def _tell(self, decided: ModerationAction) -> None:
        """The decision in the log (by its IDs), then the contributor told, once it is
        committed: a mail that does not leave is sent again by the daily job, and changes
        nothing to the decision."""
        self._log(
            "moderation_decided",
            action=decided.action.value,
            contribution=str(decided.target_id),
            decision=str(decided.id),
        )
        if self._notifier is not None:
            await self._notifier.notify(decided.id)

    async def _pre_read(self, contribution: Contribution, entry: EntryV1) -> _PreRead:
        """What the checks of the source read again rest on, read before them."""
        async with self._uow_factory() as uow:
            return _PreRead(
                evidence=await uow.evidence.get(contribution.id),
                stored=_last_decision(await uow.checks.of_contributions([contribution.id])),
                person=await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid),
            )

    async def _read(self, contribution: Contribution, *, copy_gone_ok: bool = False) -> _Reading:
        """The checks run again: those that read the source on its kept copy (outside any
        transaction: a page takes its time to read), then those that read the database.

        ``copy_gone_ok``: a copy gone reads as gone (what the checks found then, nothing to
        approve: ``copy_gone``), for a preview; a decision needs the copy its row names.

        Raises:
            CopyMissingError: If the copy is gone, or is not the one its row names, and
                ``copy_gone_ok`` is false.
        """
        entry = EntryV1.model_validate(contribution.payload)
        pre_read = await self._pre_read(contribution, entry)
        evidence = pre_read.evidence
        copy_gone = False
        try:
            checks = await asyncio.to_thread(self._reread, entry, evidence, pre_read.person)
        except CopyMissingError:
            if not copy_gone_ok:
                raise
            checks, evidence, copy_gone = None, None, True
        async with self._uow_factory() as uow:
            return await self._reading(
                uow, entry, checks, pre_read.stored, evidence, copy_gone=copy_gone
            )

    async def _reading(
        self,
        uow: UnitOfWork,
        entry: EntryV1,
        checks: EntryChecks | None,
        stored: Sequence[VerificationCheck],
        evidence: ContributionEvidence | None,
        *,
        copy_gone: bool = False,
    ) -> _Reading:
        """The checks that read the database added to those of the source, and the basis of an
        approval; in the transaction of a decision, under its locks."""
        person = await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid)
        read_again = (CheckKind.PUBLIC_FIGURE, CheckKind.DUPLICATE)
        if checks is not None:
            source: tuple[Finding, ...] = checks.findings
        else:  # no copy: what the checks found then
            source = tuple(_as_finding(c) for c in stored if c.kind not in read_again)
        findings = (*source, person_finding(person))
        checked = entry if checks is None else checks.entry
        if person is not None:
            urls = (entry.source.url, checked.source.url)
            findings = (*findings, await duplicate_finding(uow, checked, person, urls=urls))
        basis = approval_basis(
            [_check_found(finding) for finding in findings],
            found_text=_found_text(checks),
            typed_text=entry.text,
            media=is_media(entry),
            has_copy=evidence is not None,
            copy_gone=copy_gone,
        )
        return _Reading(entry, findings, basis, checks, evidence)

    def _reread(
        self, entry: EntryV1, evidence: ContributionEvidence | None, person: Person | None
    ) -> EntryChecks | None:
        """The checks of the source run again on its kept copy; an audio or a video is never
        read. None without a copy.

        Raises:
            CopyMissingError: If the copy is gone, or is not the one its row names.
        """
        names = () if person is None else person.attribution_names()
        accounts = XAccounts() if person is None else x_accounts_of(person)
        fetched: FetchedPage | Tweet | TweetUnavailable | None
        if is_media(entry):
            fetched = None
        elif evidence is None:
            return None
        elif needs_tweet(entry):
            status_id = tweet_status_id(entry.source.url)
            if status_id is None:  # needs_tweet said it is one
                raise ValueError("not the address of a tweet")
            fetched = self._copies.tweet(evidence, status_id=status_id)
        else:
            fetched = self._copies.page(evidence)
        result = verify_entry(
            entry,
            fetched,
            staged=None if evidence is None else StagedCopy(evidence.storage_key, evidence.sha256),
            reader=self._reader,
            publishers=self._publishers,
            names=names,
            accounts=accounts,
        )
        if not isinstance(result, EntryChecks):  # a copy is never a failure to fetch
            raise TypeError("the checks of a kept copy gave no findings")
        return result

    async def item(self, moderator: AppUser, contribution_id: ContributionId) -> ReviewItem:
        """The held contribution as a moderator reads it.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such proposal of a statement by a person's account.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            contribution = await _reviewable(uow, contribution_id)
            checks = _last_decision(await uow.checks.of_contributions([contribution.id]))
            shown = await _queue_item(uow, contribution, checks)
            return ReviewItem(
                contribution=contribution,
                entry=EntryV1.model_validate(contribution.payload),
                person=shown.person,
                contributor_handle=shown.contributor_handle,
                account_deleted=shown.account_deleted,
                checks=checks,
                overlaps=await _overlaps(uow, checks),
                evidence=await uow.evidence.get(contribution.id),
                decisions=tuple(
                    await uow.moderation_actions.on_target(
                        DecisionTarget.CONTRIBUTION, contribution.id
                    )
                ),
                appeal=(await open_appeals(uow, [contribution.id])).get(contribution.id),
            )


async def open_appeals(
    uow: UnitOfWork, contribution_ids: Sequence[ContributionId]
) -> dict[ContributionId, Appeal]:
    """The open appeals of these contributions, by contribution: those an appeal reopened."""
    latest = await uow.appeals.latest_of(contribution_ids)
    return {key: appeal for key, appeal in latest.items() if appeal.status is AppealStatus.OPEN}


def refused_at(contribution: Contribution, appeal: Appeal | None, *, now: datetime) -> datetime:
    """When a refusal counts from: ``now``, or, upheld on appeal, the time of the refusal the
    appeal contested (kept while it was reopened): an uphold does not start the 90 days of the
    tier again (S25c)."""
    if appeal is None or contribution.decided_at is None:
        return now
    return contribution.decided_at


async def held_for_decision(
    uow: UnitOfWork, found: Contribution, event: ContributionEvent
) -> tuple[AppUser, Contribution, Appeal | None]:
    """The account held, then the contribution locked (the lock rule, ADR-0033), still waiting
    for a moderator's ``event``, then its open appeal locked, if an appeal reopened it (S25c):
    the decision answers it. A deleted account's (deleted before its deletion withdrew what
    waited for a moderator) is only refused: nothing is published in its name.

    Raises:
        AccountGoneError: If the account was deleted, and ``event`` is not a refusal.
        InvalidTransition: If the contribution no longer waits for a moderator.
    """
    account = await uow.users.hold(found.contributor_id)
    if account is None:  # a foreign key: never
        raise LookupError("a contribution without its account")
    if account.deleted_at is not None and event is not ContributionEvent.REJECT:
        raise AccountGoneError("the account was deleted")
    locked = await uow.contributions.lock_for_contributor(found.id, found.contributor_id)
    if locked is None:  # a foreign key: never
        raise LookupError("a held contribution without its row")
    locked.apply(event)  # still waits for a moderator
    return account, locked, await uow.appeals.lock_open(locked.id)


def _decision_locks(entry: EntryV1, checked: EntryV1) -> tuple[str, ...]:
    """The worker's locks of a decision (``decision_locks``): what a check decides on is read
    under them."""
    ref = checked.source
    return decision_locks(
        urls=(entry.source.url, ref.url),
        external=None if ref.external_id is None else (ref.kind, ref.external_id),
        person_qid=checked.person.wikidata_qid,
        text=checked.text,
        publisher_domain=ref.publisher_domain,
    )


async def record_decision(uow: UnitOfWork, decided: ModerationAction) -> ModerationAction:
    """The decision stored, and in the audit (its ID only: its reasons stay with it)."""
    await uow.moderation_actions.add(decided)
    await uow.audit.record(
        f"moderation.{decided.action.value}",
        actor_id=decided.decided_by,
        target_type=AUDIT_TARGET,
        target_id=decided.target_id,
        details={"action_id": str(decided.id)},
    )
    return decided


def _as_finding(check: VerificationCheck) -> Finding:
    """A stored check, as the checks found it."""
    extra: dict[str, str | tuple[str, ...]] = {}
    for key, value in check.details.items():
        if key == "code":
            continue
        if isinstance(value, str):
            extra[key] = value
        elif isinstance(value, list):
            extra[key] = tuple(str(each) for each in value)
    return Finding(check.kind, check.result, check.code or "", extra)


def _check_found(finding: Finding) -> CheckFound:
    reasons = finding.extra.get("reasons", ())
    also = finding.extra.get("also", ())
    return CheckFound(
        finding.kind,
        finding.result,
        finding.code,
        tuple(Overlap(reason) for reason in reasons) if isinstance(reasons, tuple) else (),
        also if isinstance(also, tuple) else (),
    )


def _found_text(checks: EntryChecks | None) -> str | None:
    """The page's own characters of the words, when the checks found them on the copy."""
    if checks is None:
        return None
    text = next((f for f in checks.findings if f.kind is CheckKind.TEXT_MATCH), None)
    if text is not None and text.result is CheckResult.PASS:
        return checks.entry.text
    return checks.found_text


async def _reviewable(uow: UnitOfWork, contribution_id: ContributionId) -> Contribution:
    """A proposal of a statement by a person's account, sent on its own: a line of a batch is
    decided with its batch (S37).

    Raises:
        NotFoundError: If there is none of this ID.
    """
    found = await uow.contributions.get(contribution_id)
    if (
        found is None
        or found.kind is not ContributionKind.ADD_STATEMENT
        or found.batch_id is not None
    ):
        raise NotFoundError("no such contribution to review")
    contributor = await uow.users.get(found.contributor_id)
    if contributor is None or contributor.kind is not UserKind.HUMAN:
        raise NotFoundError("no such contribution to review")
    return found


def _last_decision(checks: Iterable[VerificationCheck]) -> tuple[VerificationCheck, ...]:
    """The checks of the last decision, in the order of their kinds."""
    found = tuple(checks)
    if not found:
        return ()
    last = max(check.created_at for check in found)
    return tuple(
        sorted(
            (check for check in found if check.created_at == last),
            key=lambda check: _KIND_ORDER[check.kind],
        )
    )


async def _overlaps(uow: UnitOfWork, checks: Iterable[VerificationCheck]) -> tuple[Statement, ...]:
    """The statements the duplicate check rests on, whatever their visibility."""
    found: list[Statement] = []
    for check in checks:
        ids = check.details.get("statements") if check.kind is CheckKind.DUPLICATE else None
        for each in ids if isinstance(ids, list) else ():
            statement = await uow.statements.get(StatementId(UUID(str(each))))
            if statement is not None:
                found.append(statement)
    return tuple(found)


async def current_moderator(uow: UnitOfWork, moderator: AppUser) -> AppUser:
    """The moderator's account as committed now: read, never locked (two accounts never wait
    for each other, ADR-0033).

    Raises:
        ModerationRefusedError: If it is not a moderator's now.
    """
    found = await uow.users.get(moderator.id)
    if found is None or not is_moderator(found):
        raise ModerationRefusedError("the account is not a moderator's")
    return found


async def _queue_item(
    uow: UnitOfWork, contribution: Contribution, checks: Sequence[VerificationCheck]
) -> QueueItem:
    entry = EntryV1.model_validate(contribution.payload)
    person = await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid)
    contributor = await uow.users.get(contribution.contributor_id)
    if contributor is None:  # a foreign key: never
        raise LookupError("a contribution without its account")
    return QueueItem(
        contribution=contribution,
        person=person,
        contributor_handle=contributor.handle,
        account_deleted=contributor.deleted_at is not None,
        held_for=_held_for(check for check in checks if check.contribution_id == contribution.id),
    )


def _held_for(checks: Iterable[VerificationCheck]) -> tuple[str, ...]:
    """The codes of the checks of the last decision that did not pass, in the order of their
    kinds, each followed by the other codes it found; the publisher's never holds anything."""
    held: list[str] = []
    for check in _last_decision(checks):
        if check.result is CheckResult.PASS or check.kind is CheckKind.PUBLISHER_ALLOWLIST:
            continue
        also = check.details.get("also")
        held += [check.code or "", *(also if isinstance(also, list) else ())]
    return tuple(held)
