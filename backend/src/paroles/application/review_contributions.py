# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the contributions the checks held (roadmap S25, ADR-0036).

The queue lists the proposals of statements by persons' accounts that wait for a moderator,
oldest first; it counts what it does not show (the held items of an import, reviewed with their
batch in S37; the reply requests, decided from the command line). Every call re-reads the
moderator's account: one demoted or deleted since its session opened decides nothing.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from paroles.application.entry_writer import EntryWriter
from paroles.application.moderate_statement import is_moderator
from paroles.domain.contribution import ContributionCursor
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
from paroles.domain.verification_queue import ContributionEvidence
from paroles.ports.page_reader import PageReader
from paroles.ports.repositories import UnitOfWork
from paroles.ports.snapshots import KeptCopies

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
