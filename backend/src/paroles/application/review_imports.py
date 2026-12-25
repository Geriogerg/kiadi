# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the entries of an import that wait (roadmap S35b, ADR-0041).

An import holds an entry whose publisher the registry does not know, or knows without calling it
official: a new statement, written and not public; the correction of a statement; or a change of
a source alone, asked once for all its statements. The queue lists them oldest first; the sheet
shows what is there and what the entry says. Every call re-reads the moderator's account.

An approval writes what the entry says, in the bot's name, through the ``EntryWriter``. Its words
become public, checked by a person, once the moderator attests that they read them at the source
and that they are the person's. A statement a moderator hid takes its correction and stays
hidden. A change of a source alone leaves its statements as they are, and asks for no
attestation. What the moderator read is named by ``seen``: if the statement or its source
changed since, nothing is written.

A refusal publishes nothing: a new statement stays out, marked refused, and the same entry never
waits again (``HeldEntries``). No one is told: the contributor is a bot. Locks, in this order:
the bot's account (which its imports hold too), the item, the gate of the decisions, their
locks, the statement.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import astuple, dataclass, replace
from datetime import datetime

from paroles.application.contributions import audit_transition
from paroles.application.entry_writer import EntryWriter, described, text_sha256
from paroles.application.review_contributions import (
    APPROVED,
    QUEUE_PAGE,
    REFUSED,
    current_moderator,
    entry_locks,
    held_for_decision,
    record_decision,
)
from paroles.application.worker_loop import WorkLog, silent
from paroles.domain.contribution import ContributionCursor, ContributionEvent
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.entry_format import EntryV1
from paroles.domain.enums import (
    Attestation,
    CheckKind,
    CheckResult,
    ContributionKind,
    DecisionTarget,
    ModerationActionKind,
    PersonStatus,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import (
    AttestationMissingError,
    ChangedSincePreviewError,
    NotApprovableError,
    NotFoundError,
)
from paroles.domain.held_entries import Asked, HeldFor, HeldKind, HeldRefusal, held_for, needs
from paroles.domain.ids import ContributionId, ModerationActionId, StatementId, uuid7
from paroles.domain.moderation import ModerationAction, clean_reasons
from paroles.domain.verification_queue import DECISIONS_GATE
from paroles.ports.repositories import ChangeContext, UnitOfWork

_IMPORTED = frozenset({ContributionKind.ADD_STATEMENT, ContributionKind.CORRECT_STATEMENT})


@dataclass(frozen=True, slots=True)
class ImportItem:
    """An entry that waits, as the queue shows it."""

    contribution: Contribution
    entry: EntryV1
    person: Person
    bot_handle: str
    kind: HeldKind
    held_for: HeldFor


@dataclass(frozen=True, slots=True)
class ImportQueue:
    items: tuple[ImportItem, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class ImportSheet:
    """An entry of an import as a moderator reads it: what is there and what it asks, with the
    publishers' names, how many public statements show its source, why no approval is possible
    (``refusal``), what an approval attests, and the decisions already taken on it."""

    contribution: Contribution
    entry: EntryV1
    bot_handle: str
    held_for: HeldFor
    asked: Asked
    person: Person  # of the statement as it is
    wanted_person: Person
    publisher: str | None
    wanted_publisher: str | None
    shared_by: int
    refusal: HeldRefusal | None
    needs: frozenset[Attestation]
    seen: str
    decisions: tuple[ModerationAction, ...]


@dataclass(frozen=True, slots=True)
class ImportDecision:
    contribution: Contribution
    statement_id: StatementId
    action: ModerationAction


@dataclass(frozen=True, slots=True)
class _Read:
    """An item read in one transaction, with what an approval would write."""

    entry: EntryV1
    asked: Asked
    person: Person
    wanted_person: Person
    wanted_publisher: str | None

    @property
    def seen(self) -> str:
        """What the moderator read of the site, in one word: the statement at its revision, and
        its source."""
        statement = self.asked.statement
        read = (
            statement.id,
            statement.current_revision,
            statement.visibility,
            astuple(self.asked.source),
        )
        return hashlib.sha256(json.dumps(read, default=str).encode()).hexdigest()


class ReviewImports:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        writer: EntryWriter,
        clock: Callable[[], datetime],
        log: WorkLog = silent,
    ) -> None:
        self._uow_factory = uow_factory
        self._writer = writer
        self._clock = clock
        self._log = log

    # --- Reading ----------------------------------------------------------------------------------

    async def queue(
        self, moderator: AppUser, *, cursor: str | None, limit: int = QUEUE_PAGE
    ) -> ImportQueue:
        """A page of the entries that wait, oldest first, from ``cursor``.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            InvalidCursorError: If ``cursor`` is not one this server wrote.
        """
        after = None if cursor is None else ContributionCursor.decode(cursor)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await uow.contributions.imports_for_review(after=after, limit=limit + 1)
            shown = found[:limit]
            items = []
            for each in shown:
                read = await self._read(uow, each)
                items.append(
                    ImportItem(
                        contribution=each,
                        entry=read.entry,
                        person=read.wanted_person,
                        bot_handle=(await _bot(uow, each)).handle,
                        kind=read.asked.kind,
                        held_for=await _why(uow, each, read.asked.statement),
                    )
                )
        last = shown[-1] if len(found) > limit else None
        return ImportQueue(
            tuple(items),
            None if last is None else ContributionCursor(last.created_at, last.id).encode(),
        )

    async def sheet(self, moderator: AppUser, contribution_id: ContributionId) -> ImportSheet:
        """The entry as a moderator reads it, decided or not.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such entry of an import.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            item, bot = await _imported(uow, contribution_id)
            read = await self._read(uow, item)
            source = read.asked.source
            publisher = (
                None
                if source.publisher_id is None
                else await uow.publishers.get(source.publisher_id)
            )
            return ImportSheet(
                contribution=item,
                entry=read.entry,
                bot_handle=bot.handle,
                held_for=await _why(uow, item, read.asked.statement),
                asked=read.asked,
                person=read.person,
                wanted_person=read.wanted_person,
                publisher=None if publisher is None else publisher.name,
                wanted_publisher=read.wanted_publisher,
                shared_by=await uow.statements.count_public_in_source(source.id),
                refusal=await _refusal(uow, read),
                needs=needs(read.asked.kind),
                seen=read.seen,
                decisions=tuple(
                    await uow.moderation_actions.on_target(DecisionTarget.CONTRIBUTION, item.id)
                ),
            )

    async def _read(self, uow: UnitOfWork, item: Contribution, *, lock: bool = False) -> _Read:
        """The item with its statement (locked for a decision) and its source."""
        entry = EntryV1.model_validate(item.payload)
        statement = (
            await uow.statements.created_by(item.id)
            if item.target_id is None
            else await uow.statements.get(StatementId(item.target_id))
        )
        if statement is not None and lock:
            statement = await uow.statements.lock(statement.id)
        source = None if statement is None else await uow.sources.get(statement.source_id)
        person = None if statement is None else await uow.persons.get(statement.person_id)
        if statement is None or source is None or person is None:  # never deleted
            raise LookupError("an entry of an import without its statement")
        wanted_person = await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid) or person
        _, publisher = await self._writer.wanted_publisher(uow, entry)
        wanted_source = self._writer.wanted_source(
            entry, source, None if publisher is None else publisher.id
        )
        return _Read(
            entry=entry,
            asked=Asked(
                statement,
                described(statement, entry, wanted_person, wanted_source),
                source,
                wanted_source,
            ),
            person=person,
            wanted_person=wanted_person,
            wanted_publisher=None if publisher is None else publisher.name,
        )

    # --- Deciding ---------------------------------------------------------------------------------

    async def approve(
        self,
        moderator: AppUser,
        contribution_id: ContributionId,
        *,
        facts: str,
        ground: str,
        seen: str,
        attestations: frozenset[Attestation],
    ) -> ImportDecision:
        """Write what the entry says; ``seen`` is the sheet's, as the moderator read it.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such entry of an import.
            InvalidTransition: If the entry no longer waits for a moderator.
            NotApprovableError: If the words were removed for a legal reason, or the person is
                no longer active.
            ChangedSincePreviewError: If the statement or its source changed since it was read.
            AttestationMissingError: If the moderator does not attest what the words need.
        """
        facts, ground = clean_reasons(facts, ground)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            found, _ = await _imported(uow, contribution_id)
            bot, item, _ = await held_for_decision(uow, found, ContributionEvent.APPROVE)
            entry = EntryV1.model_validate(item.payload)
            await uow.locks.hold_shared((DECISIONS_GATE,))  # no batch accepted meanwhile (S37)
            await uow.locks.hold(entry_locks(entry, entry))
            read = await self._read(uow, item, lock=True)
            refusal = await _refusal(uow, read)
            if refusal is not None:
                raise NotApprovableError(refusal.value)
            if read.seen != seen:
                raise ChangedSincePreviewError("the statement or its source changed since")
            if not needs(read.asked.kind) <= attestations:
                raise AttestationMissingError("the approval lacks what its moderator attests")
            context = ChangeContext(author_id=bot.id, reason=APPROVED, contribution_id=item.id)
            source = await self._write_source(uow, read, context)
            if read.asked.kind is not HeldKind.SOURCE_CHANGE:
                await self._publish(uow, read, source, context)
            approved = replace(
                item.apply(ContributionEvent.APPROVE), decided_at=now, decision_reason=APPROVED
            )
            await uow.contributions.set_status(approved)
            await audit_transition(uow, item, approved, by=decider.id)
            action = await record_decision(
                uow,
                _action(
                    item,
                    ModerationActionKind.APPROVE,
                    (facts, ground),
                    by=decider,
                    attestations=attestations,
                ),
            )
            await uow.commit()
        self._say(action)
        return ImportDecision(approved, read.asked.statement.id, action)

    async def _write_source(self, uow: UnitOfWork, read: _Read, context: ChangeContext) -> Source:
        publisher_id, _ = await self._writer.publisher(uow, read.entry, context)
        source = read.asked.source
        wanted = self._writer.wanted_source(read.entry, source, publisher_id)
        return await self._writer.write_source(uow, wanted, source, context)

    async def _publish(
        self, uow: UnitOfWork, read: _Read, source: Source, context: ChangeContext
    ) -> None:
        """The statement as the entry says, public unless a moderator hid it."""
        statement = read.asked.statement
        moderated = statement.visibility is Visibility.HIDDEN_MODERATED
        await self._writer.revise_statement(
            uow,
            replace(
                described(statement, read.entry, read.wanted_person, source),
                verification_level=VerificationLevel.HUMAN_VERIFIED,
                visibility=statement.visibility if moderated else Visibility.PUBLIC,
            ),
            context,
        )

    async def reject(
        self, moderator: AppUser, contribution_id: ContributionId, *, facts: str, ground: str
    ) -> ImportDecision:
        """Refuse the entry: what is public stays as it is, a new statement never is.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such entry of an import.
            InvalidTransition: If the entry no longer waits for a moderator.
        """
        facts, ground = clean_reasons(facts, ground)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            found, _ = await _imported(uow, contribution_id)
            bot, item, _ = await held_for_decision(uow, found, ContributionEvent.REJECT)
            statement = (await self._read(uow, item, lock=True)).asked.statement
            if statement.visibility is Visibility.HIDDEN_PENDING:
                await uow.statements.update(
                    replace(statement, verification_level=VerificationLevel.REJECTED),
                    ChangeContext(author_id=bot.id, reason=REFUSED, contribution_id=item.id),
                )
            rejected = replace(
                item.apply(ContributionEvent.REJECT), decided_at=now, decision_reason=REFUSED
            )
            await uow.contributions.set_status(rejected)
            await audit_transition(uow, item, rejected, by=decider.id)
            action = await record_decision(
                uow, _action(item, ModerationActionKind.REJECT, (facts, ground), by=decider)
            )
            await uow.commit()
        self._say(action)
        return ImportDecision(rejected, statement.id, action)

    def _say(self, decided: ModerationAction) -> None:
        self._log(
            "moderation_decided",
            action=decided.action.value,
            contribution=str(decided.target_id),
            decision=str(decided.id),
        )


def _action(
    item: Contribution,
    kind: ModerationActionKind,
    reasons: tuple[str, str],
    *,
    by: AppUser,
    attestations: frozenset[Attestation] = frozenset(),
) -> ModerationAction:
    facts, ground = reasons
    return ModerationAction(
        id=ModerationActionId(uuid7()),
        target_type=DecisionTarget.CONTRIBUTION,
        target_id=item.id,
        action=kind,
        facts_and_circumstances=facts,
        legal_or_policy_ground=ground,
        decided_by=by.id,
        sent_to_author=False,  # a bot
        attestations=attestations,
    )


async def _bot(uow: UnitOfWork, item: Contribution) -> AppUser:
    found = await uow.users.get(item.contributor_id)
    if found is None:  # a foreign key: never
        raise LookupError("a contribution without its account")
    return found


async def _imported(
    uow: UnitOfWork, contribution_id: ContributionId
) -> tuple[Contribution, AppUser]:
    """An entry of an import, with its bot.

    Raises:
        NotFoundError: If there is none of this ID.
    """
    found = await uow.contributions.get(contribution_id)
    if found is None or found.kind not in _IMPORTED:
        raise NotFoundError("no such entry of an import")
    bot = await _bot(uow, found)
    if bot.kind is not UserKind.BOT:
        raise NotFoundError("no such entry of an import")
    return found, bot


async def _why(uow: UnitOfWork, item: Contribution, statement: Statement) -> HeldFor:
    """Why the import held the entry: what its check of the publisher found then."""
    checks = await uow.checks.of_contributions([item.id])
    known = any(
        check.kind is CheckKind.PUBLISHER_ALLOWLIST and check.result is CheckResult.PASS
        for check in checks
    )
    return held_for(statement, publisher_known=known)


async def _refusal(uow: UnitOfWork, read: _Read) -> HeldRefusal | None:
    """Why the entry cannot be approved; None if it can."""
    asked = read.asked
    if asked.kind is HeldKind.SOURCE_CHANGE:  # it says nothing of the words, nor of the person
        return None
    if read.wanted_person.status is not PersonStatus.ACTIVE:
        return HeldRefusal.PERSON_NOT_ACTIVE
    if asked.statement.visibility is Visibility.REMOVED_LEGAL or (
        await uow.statements.has_removed_text(
            asked.wanted.person_id, text_sha256(asked.wanted.text)
        )
    ):
        return HeldRefusal.REMOVED_LEGAL
    return None
