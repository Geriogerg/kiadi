# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the contributions the checks held (roadmap S25, ADR-0036).

The queue lists the proposals of statements by persons' accounts that wait for a moderator,
oldest first; it counts what it does not show (the held items of an import, reviewed with their
batch in S37; the reply requests, decided from the command line). Every call re-reads the
moderator's account: one demoted or deleted since its session opened decides nothing.
"""

import asyncio
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from paroles.application.entry_writer import EntryWriter
from paroles.application.moderate_statement import is_moderator
from paroles.application.verify_contributions import (
    duplicate_finding,
    person_finding,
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
from paroles.domain.contribution import ContributionCursor
from paroles.domain.duplicates import Overlap
from paroles.domain.entities import AppUser, Contribution, Person, Statement, VerificationCheck
from paroles.domain.entry_format import EntryV1
from paroles.domain.enums import (
    CheckKind,
    CheckResult,
    ContributionKind,
    DecisionTarget,
    UserKind,
)
from paroles.domain.errors import ModerationRefusedError, NotFoundError
from paroles.domain.ids import ContributionId, StatementId
from paroles.domain.moderation import ModerationAction
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.review import Approvable, CheckFound, NotApprovable, approval_basis
from paroles.domain.verification_queue import ContributionEvidence
from paroles.domain.x_addresses import tweet_status_id
from paroles.ports.fetch import FetchedPage
from paroles.ports.page_reader import PageReader
from paroles.ports.repositories import UnitOfWork
from paroles.ports.snapshots import KeptCopies, StagedCopy
from paroles.ports.tweets import Tweet, TweetUnavailable

QUEUE_PAGE = 50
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


@dataclass(frozen=True, slots=True)
class ReviewPreview:
    """The checks run again on the kept copy (never on the page as it is today), the copy as
    they read it (its paragraphs; none without a copy), and what an approval would publish or
    why none can. Nothing of it is stored."""

    findings: tuple[Finding, ...]
    basis: Approvable | NotApprovable
    page: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Reading:
    """What a decision rests on: the entry as sent, the checks run again, and the copy."""

    entry: EntryV1
    findings: tuple[Finding, ...]
    basis: Approvable | NotApprovable
    checks: EntryChecks | None
    evidence: ContributionEvidence | None


@dataclass(frozen=True, slots=True)
class ReviewQueue:
    items: tuple[QueueItem, ...]
    next_cursor: str | None
    held_imports: int
    waiting_replies: int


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
    ) -> None:
        self._uow_factory = uow_factory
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
            await _moderator(uow, moderator)
            found = await uow.contributions.held_for_review(after=after, limit=limit + 1)
            shown = found[:limit]
            checks = await uow.checks.of_contributions([each.id for each in shown])
            items = tuple([await _queue_item(uow, each, checks) for each in shown])
            held_imports = await uow.contributions.held_imports()
            waiting_replies = len(await uow.replies.queue())
        last = shown[-1] if len(found) > limit else None
        return ReviewQueue(
            items=items,
            next_cursor=None
            if last is None
            else ContributionCursor(last.created_at, last.id).encode(),
            held_imports=held_imports,
            waiting_replies=waiting_replies,
        )

    async def preview(self, moderator: AppUser, contribution_id: ContributionId) -> ReviewPreview:
        """The checks of the held contribution run again on its kept copy, and what an approval
        would publish.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such proposal of a statement by a person's account.
            CopyMissingError: If its copy is gone, or is not the one its row names.
        """
        async with self._uow_factory() as uow:
            await _moderator(uow, moderator)
            contribution = await _reviewable(uow, contribution_id)
        reading = await self._read(contribution)
        page = reading.checks.page if reading.checks is not None else None
        return ReviewPreview(
            findings=reading.findings,
            basis=reading.basis,
            page=() if page is None else tuple(p.text for p in page.paragraphs),
        )

    async def _read(self, contribution: Contribution) -> _Reading:
        """The checks run again: those that read the source on its kept copy (outside any
        transaction: a page takes its time to read), then those that read the database."""
        entry = EntryV1.model_validate(contribution.payload)
        async with self._uow_factory() as uow:
            evidence = await uow.evidence.get(contribution.id)
            stored = _last_decision(await uow.checks.of_contributions([contribution.id]))
            person = await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid)
        checks = await asyncio.to_thread(self._reread, entry, evidence, person)
        async with self._uow_factory() as uow:
            return await self._reading(uow, entry, checks, stored, evidence)

    async def _reading(
        self,
        uow: UnitOfWork,
        entry: EntryV1,
        checks: EntryChecks | None,
        stored: Sequence[VerificationCheck],
        evidence: ContributionEvidence | None,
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
            await _moderator(uow, moderator)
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
            )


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
    return CheckFound(
        finding.kind,
        finding.result,
        finding.code,
        tuple(Overlap(reason) for reason in reasons) if isinstance(reasons, tuple) else (),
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
    """A proposal of a statement by a person's account.

    Raises:
        NotFoundError: If there is none of this ID.
    """
    found = await uow.contributions.get(contribution_id)
    if found is None or found.kind is not ContributionKind.ADD_STATEMENT:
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


async def _moderator(uow: UnitOfWork, moderator: AppUser) -> AppUser:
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
    kinds; the publisher's never holds anything."""
    return tuple(
        check.code or ""
        for check in _last_decision(checks)
        if check.result is not CheckResult.PASS and check.kind is not CheckKind.PUBLISHER_ALLOWLIST
    )
