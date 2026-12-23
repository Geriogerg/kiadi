# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides a batch of entries once its sample is checked (roadmap S37, ADR-0037).

The sheet of a batch shows who sent it, under which licence, its sampled lines with what the
checks found on their pages (the contradicted ones first), the importer's earlier batches, and
the decisions already taken; its entries are read page by page. Every call re-reads the
moderator's account: one demoted or deleted since its session opened decides nothing.

An acceptance publishes, in the importer's name, at the level ``sample_checked``, every line the
sample did not rule out and the rules of the site still allow when it is decided: a sampled line
only if its words were found on its page; never a line whose person is no longer active, whose
page the site shows under another licence or at another address, or whose words overlap
statements of the site (already there, hidden or removed, or another person's). Each line
written is a proposal of a statement of its own (``batch_id``), published at once, through the
``EntryWriter``. The acceptance holds the gate of the decisions (``DECISIONS_GATE``) alone: the
decisions that publish (S21, S25) take it shared, so none runs while a batch is written.

A refusal publishes nothing. A withdrawal hides every public statement of a published batch,
with fixed public words, closes the open reports on them and tells their notifiers. The
importer may contest a refusal or a withdrawal once (S25c): the next refusal or acceptance
answers the first; a restore, which makes public again only what the withdrawal hid, or an
uphold answers the second. Every decision writes its ``moderation_action`` and its audit event
in the transaction that changes the batch; the importer is told once it is committed. Locks, in
this order: the importer's account, the batch, its open appeal, the gate, the statements, then
their reports by id.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from paroles.application.appeals import close_appeal
from paroles.application.contributions import audit_transition
from paroles.application.entry_writer import EntryWriter
from paroles.application.import_batches import source_conflicts
from paroles.application.moderate_statement import Tells, refuse_named_notifiers
from paroles.application.review_contributions import (
    current_moderator,
    open_appeals,
    record_decision,
    refused_at,
)
from paroles.application.verify_contributions import (
    NOT_CHECKED,
    duplicate_finding,
    publish_contributed,
)
from paroles.application.worker_loop import WorkLog, silent
from paroles.domain.appeal import Appeal
from paroles.domain.contribution import (
    CheckOutcome,
    ContributionCursor,
    ContributionEvent,
    PublicationDecision,
)
from paroles.domain.entities import AppUser, Contribution, Person, Statement, VerificationCheck
from paroles.domain.entry_format import EntryV1, Licence
from paroles.domain.enums import (
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DecisionTarget,
    ModerationActionKind,
    PersonStatus,
    ReportStatus,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import AccountGoneError, ConflictError, NotFoundError
from paroles.domain.ids import ContributionId, ModerationActionId, uuid7
from paroles.domain.import_batch import (
    BatchLine,
    BatchPayload,
    SampleVerdict,
    entry_words,
    sample_verdict,
)
from paroles.domain.moderation import ModerationAction, Report, clean_reasons
from paroles.domain.verification_queue import DECISIONS_GATE
from paroles.ports.crypto import PiiCipher
from paroles.ports.repositories import ChangeContext, UnitOfWork

QUEUE_PAGE = 50
ENTRIES_PAGE = 100
# How far back the sheet shows the importer's other batches.
EARLIER_DAYS = 90

# The decisions' and the revisions' fixed words: public, never the moderator's.
ACCEPTED = "accepted with its batch by the moderation"
REFUSED = "refused by the moderation"
WITHDRAWN = "withdrawn by the moderation"
RESTORED = "restored by the moderation"
WITHDRAWN_WITH_BATCH = "moderation: withdrawn with its batch"
RESTORED_WITH_BATCH = "moderation: restored with its batch"

_VERDICT_ORDER = {
    SampleVerdict.CONTRADICTED: 0,
    SampleVerdict.HELD: 1,
    SampleVerdict.UNREAD: 2,
    SampleVerdict.FOUND: 3,
}
_KIND_ORDER = {kind: rank for rank, kind in enumerate(CheckKind)}
_PUBLISHED = PublicationDecision(
    ContributionStatus.PUBLISHED, VerificationLevel.SAMPLE_CHECKED, Visibility.PUBLIC
)


@dataclass(frozen=True, slots=True)
class SampledLine:
    """A sampled line, what the checks found on its page, and what that says of it."""

    line: int
    entry: EntryV1
    verdict: SampleVerdict
    checks: tuple[VerificationCheck, ...]


@dataclass(frozen=True, slots=True)
class EarlierBatch:
    """Another batch of the same importer: when it was sent, what became of it, and how many
    of its sampled lines its pages contradicted."""

    id: ContributionId
    created_at: datetime
    status: ContributionStatus
    contradicted: int


@dataclass(frozen=True, slots=True)
class BatchSheet:
    batch: Contribution
    importer_handle: str
    account_deleted: bool
    licence: Licence
    entries: int  # the lines to decide
    skipped: int  # the lines left out at the upload: their words were already public
    sample: tuple[SampledLine, ...]  # contradicted, held, unread, then found; by line
    earlier: tuple[EarlierBatch, ...]
    decisions: tuple[ModerationAction, ...]
    appeal: Appeal | None  # the open appeal that waits for an answer
    statements: int  # the statements its acceptance wrote
    persons: Mapping[str, Person]  # the persons its sampled lines name, by Wikidata ID

    @property
    def contradicted(self) -> bool:
        return any(line.verdict is SampleVerdict.CONTRADICTED for line in self.sample)


@dataclass(frozen=True, slots=True)
class BatchEntries:
    lines: tuple[BatchLine, ...]
    next_after: int | None  # the last line of this page, when there are more
    persons: Mapping[str, Person]  # the persons its lines name, by Wikidata ID


@dataclass(frozen=True, slots=True)
class BatchQueueItem:
    batch: Contribution
    importer_handle: str
    account_deleted: bool
    entries: int
    contradicted: int
    appealed: bool


@dataclass(frozen=True, slots=True)
class BatchQueue:
    items: tuple[BatchQueueItem, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class BatchDecision:
    """A decision on a batch: the batch as decided, the decision, the statements it published,
    hid or showed again, and the lines an acceptance left out."""

    batch: Contribution
    action: ModerationAction
    statements: int = 0
    left_out: int = 0


def sampled_lines(
    payload: BatchPayload, lines: Iterable[int], checks: Iterable[VerificationCheck]
) -> tuple[SampledLine, ...]:
    """The sampled ``lines`` of a batch with the checks the worker recorded on each, the
    contradicted first, then the held, the unread and the found; by line within each."""
    by_line: dict[int, list[VerificationCheck]] = {}
    for check in checks:
        line = check.details.get("line")
        if isinstance(line, str) and line.isdigit():
            by_line.setdefault(int(line), []).append(check)
    entries = {each.line: each.entry for each in payload.lines}
    found = [
        SampledLine(
            line,
            entries[line],
            _verdict(by_line.get(line, ())),
            tuple(sorted(by_line.get(line, ()), key=lambda check: _KIND_ORDER[check.kind])),
        )
        for line in lines
        if line in entries
    ]
    return tuple(sorted(found, key=lambda each: (_VERDICT_ORDER[each.verdict], each.line)))


def _verdict(checks: Iterable[VerificationCheck]) -> SampleVerdict:
    """A line not checked (none yet, or past its attempts) is unread."""
    found = tuple(checks)
    if not found or any(check.code == NOT_CHECKED.code for check in found):
        return SampleVerdict.UNREAD
    return sample_verdict(CheckOutcome(check.kind, check.result) for check in found)


async def _batch(uow: UnitOfWork, batch_id: ContributionId) -> Contribution:
    """The batch of this ID.

    Raises:
        NotFoundError: If there is none.
    """
    found = await uow.contributions.get(batch_id)
    if found is None or found.kind is not ContributionKind.IMPORT_BATCH:
        raise NotFoundError("no such batch")
    return found


async def _held(
    uow: UnitOfWork, found: Contribution, event: ContributionEvent
) -> tuple[AppUser, Contribution, Appeal | None]:
    """The importer's account held, then the batch locked (the lock rule, ADR-0033) and still
    open to ``event``, then its open appeal locked.

    Raises:
        InvalidTransition: If the batch is not open to ``event``.
    """
    account = await uow.users.hold(found.contributor_id)
    locked = await uow.contributions.lock_for_contributor(found.id, found.contributor_id)
    if account is None or locked is None:  # foreign keys: never
        raise LookupError("a batch without its account")
    locked.apply(event)
    return account, locked, await uow.appeals.lock_open(locked.id)


class ReviewBatches:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        writer: EntryWriter,
        engine_version: str,
        clock: Callable[[], datetime],
        notifier: Tells | None = None,
        cipher: PiiCipher | None = None,
        log: WorkLog = silent,
    ) -> None:
        self._uow_factory = uow_factory
        self._writer = writer
        self._engine_version = engine_version
        self._clock = clock
        self._notifier = notifier
        self._cipher = cipher
        self._log = log

    # --- Reading ----------------------------------------------------------------------------------

    async def queue(
        self, moderator: AppUser, *, cursor: str | None = None, limit: int = QUEUE_PAGE
    ) -> BatchQueue:
        """A page of the batches that wait for a decision, oldest first, from ``cursor``.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            InvalidCursorError: If ``cursor`` is not one this server wrote.
        """
        after = None if cursor is None else ContributionCursor.decode(cursor)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await uow.contributions.batches_for_review(after=after, limit=limit + 1)
            shown = found[:limit]
            ids = [each.id for each in shown]
            checks = await uow.checks.of_contributions(ids)
            appealed = await open_appeals(uow, ids)
            items = []
            for batch in shown:
                importer = await uow.users.get(batch.contributor_id)
                if importer is None:  # a foreign key: never
                    raise LookupError("a batch without its account")
                payload = BatchPayload.read(batch.payload)
                sample = await uow.batch_samples.get(batch.id)
                lines = sampled_lines(
                    payload,
                    () if sample is None else sample.lines,
                    (check for check in checks if check.contribution_id == batch.id),
                )
                items.append(
                    BatchQueueItem(
                        batch=batch,
                        importer_handle=importer.handle,
                        account_deleted=importer.deleted_at is not None,
                        entries=len(payload.lines),
                        contradicted=_contradicted(lines),
                        appealed=batch.id in appealed,
                    )
                )
        last = shown[-1] if len(found) > limit else None
        return BatchQueue(
            items=tuple(items),
            next_cursor=None
            if last is None
            else ContributionCursor(last.created_at, last.id).encode(),
        )

    async def sheet(self, moderator: AppUser, batch_id: ContributionId) -> BatchSheet:
        """The batch as a moderator reads it.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such batch.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            batch = await _batch(uow, batch_id)
            importer = await uow.users.get(batch.contributor_id)
            if importer is None:  # a foreign key: never
                raise LookupError("a batch without its account")
            payload = BatchPayload.read(batch.payload)
            sample = await uow.batch_samples.get(batch.id)
            lines = sampled_lines(
                payload,
                () if sample is None else sample.lines,
                await uow.checks.of_contributions([batch.id]),
            )
            history = await uow.contributions.batch_history(
                importer.id, since=batch.created_at - timedelta(days=EARLIER_DAYS)
            )
            others = [each for each in history if each[0] != batch.id]
            earlier = tuple(
                [
                    EarlierBatch(id_, created_at, status, await self._contradicted_in(uow, id_))
                    for id_, created_at, status in others
                ]
            )
            return BatchSheet(
                batch=batch,
                importer_handle=importer.handle,
                account_deleted=importer.deleted_at is not None,
                licence=payload.licence,
                entries=len(payload.lines),
                skipped=len(payload.skipped),
                sample=lines,
                earlier=earlier,
                decisions=tuple(
                    await uow.moderation_actions.on_target(DecisionTarget.CONTRIBUTION, batch.id)
                ),
                appeal=(await open_appeals(uow, [batch.id])).get(batch.id),
                statements=len(await uow.statements.of_batch(batch.id)),
                persons=await uow.persons.by_wikidata_qids(
                    {line.entry.person.wikidata_qid for line in lines}
                ),
            )

    @staticmethod
    async def _contradicted_in(uow: UnitOfWork, batch_id: ContributionId) -> int:
        """How many sampled lines of a batch its pages contradicted."""
        checks = await uow.checks.of_contributions([batch_id])
        lines = {
            check.details.get("line")
            for check in checks
            if check.kind in {CheckKind.TEXT_MATCH, CheckKind.SPEAKER_IDENTITY}
            and check.result is CheckResult.FAIL
        }
        return len(lines - {None})

    async def entries(
        self,
        moderator: AppUser,
        batch_id: ContributionId,
        *,
        after: int | None = None,
        limit: int = ENTRIES_PAGE,
    ) -> BatchEntries:
        """A page of the lines of the batch, in the order of the file, from just after the line
        ``after``.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such batch.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            batch = await _batch(uow, batch_id)
            lines = [
                line
                for line in BatchPayload.read(batch.payload).lines
                if after is None or line.line > after
            ]
            page = tuple(lines[: max(1, limit)])
            persons = await uow.persons.by_wikidata_qids(
                {line.entry.person.wikidata_qid for line in page}
            )
        more = len(lines) > len(page)
        return BatchEntries(page, page[-1].line if more and page else None, persons)

    # --- Deciding ---------------------------------------------------------------------------------

    async def accept(
        self, moderator: AppUser, batch_id: ContributionId, *, facts: str, ground: str
    ) -> BatchDecision:
        """Publish the lines of the batch its sample and the rules of the site allow, in the
        name of its importer; the decision keeps both reasons.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such batch.
            InvalidTransition: If the batch does not wait for a moderator.
            AccountGoneError: If its importer's account was deleted.
        """
        facts, ground = clean_reasons(facts, ground)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await _batch(uow, batch_id)
        found.apply(ContributionEvent.APPROVE)  # waits for a moderator, or nothing is read
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            account, batch, appeal = await _held(uow, found, ContributionEvent.APPROVE)
            if account.deleted_at is not None:  # its deletion withdrew it: never reached
                raise AccountGoneError("the importer's account was deleted")
            await uow.locks.hold((DECISIONS_GATE,))
            payload = BatchPayload.read(batch.payload)
            sample = await uow.batch_samples.get(batch.id)
            sampled = sampled_lines(
                payload,
                () if sample is None else sample.lines,
                await uow.checks.of_contributions([batch.id]),
            )
            approved = replace(
                batch.apply(ContributionEvent.APPROVE), decided_at=now, decision_reason=ACCEPTED
            )
            await uow.contributions.set_status(approved)
            await audit_transition(uow, batch, approved, by=decider.id)
            published = await self._publish(uow, approved, payload, sampled, now=now)
            decided = await record_decision(
                uow, self._action(approved, ModerationActionKind.APPROVE, decider, facts, ground)
            )
            await close_appeal(uow, appeal, decided, at=now)
            await uow.commit()
        await self._tell(decided)
        return BatchDecision(approved, decided, published, len(payload.lines) - published)

    async def _publish(
        self,
        uow: UnitOfWork,
        batch: Contribution,
        payload: BatchPayload,
        sampled: Sequence[SampledLine],
        *,
        now: datetime,
    ) -> int:
        """Write the statement of every line the decision allows, each through a proposal of
        its own published at once; how many."""
        ruled_out = {line.line for line in sampled if line.verdict is not SampleVerdict.FOUND}
        ruled_out |= await source_conflicts(uow, payload.lines, payload.licence)
        qids = {line.entry.person.wikidata_qid for line in payload.lines}
        persons = await uow.persons.by_wikidata_qids(qids)
        # Words a check found contradicted are never public (principle 4): those of an earlier
        # batch or of a proposal sent alone, whether this sample drew them or not.
        contradicted = {words.key() for words in await uow.checks.contradicted_words(qids)}
        published = 0
        for line in payload.lines:
            entry = line.entry
            person = persons.get(entry.person.wikidata_qid)
            if line.line in ruled_out or person is None or person.status is not PersonStatus.ACTIVE:
                continue
            if entry_words(entry) in contradicted:
                continue
            # A source the base holds keeps its address, its kind and its licence, even one only
            # hidden words show: the line would go public under what no one checked (a text in a
            # recording, without its moment).
            source = await self._writer.contributed_source(uow, entry)
            if source is not None and (
                source.canonical_url != entry.source.url
                or source.kind is not entry.source.kind
                or source.license not in {None, payload.licence.value}
            ):
                continue
            duplicate = await duplicate_finding(uow, entry, person, urls=(entry.source.url,))
            if duplicate.result is not CheckResult.PASS:
                continue
            child = Contribution(
                id=ContributionId(uuid7()),
                contributor_id=batch.contributor_id,
                kind=ContributionKind.ADD_STATEMENT,
                payload=entry.to_json_dict(),
                created_at=now,
                status=ContributionStatus.PUBLISHED,
                decided_at=now,
                decision_reason=ACCEPTED,
                batch_id=batch.id,
            )
            await uow.contributions.add(child)
            await publish_contributed(
                uow,
                self._writer,
                entry,
                person=person,
                contribution=child,
                decision=_PUBLISHED,
                engine_version=self._engine_version,
                reason=ACCEPTED,
            )
            published += 1
        return published

    async def refuse(
        self, moderator: AppUser, batch_id: ContributionId, *, facts: str, ground: str
    ) -> BatchDecision:
        """Refuse the batch: nothing is published; the decision keeps both reasons, its facts
        written for the importer (for no one if their account was deleted).

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such batch.
            InvalidTransition: If the batch does not wait for a moderator.
        """
        facts, ground = clean_reasons(facts, ground)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            found = await _batch(uow, batch_id)
            account, batch, appeal = await _held(uow, found, ContributionEvent.REJECT)
            rejected = replace(
                batch.apply(ContributionEvent.REJECT),
                decided_at=refused_at(batch, appeal, now=now),
                decision_reason=REFUSED,
            )
            await uow.contributions.set_status(rejected)
            await audit_transition(uow, batch, rejected, by=decider.id)
            decided = await record_decision(
                uow,
                self._action(
                    rejected, ModerationActionKind.REJECT, decider, facts, ground, to=account
                ),
            )
            await close_appeal(uow, appeal, decided, at=now)
            await uow.commit()
        await self._tell(decided)
        return BatchDecision(rejected, decided)

    async def withdraw(
        self, moderator: AppUser, batch_id: ContributionId, *, facts: str, ground: str
    ) -> BatchDecision:
        """Withdraw a published batch: each of its public statements is hidden, with fixed
        public words, and the open reports on them are closed, their notifiers told.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ReasonsNameANotifierError: If they name a notifier of a report about one of its
                statements.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such batch.
            InvalidTransition: If the batch is not published.
        """
        reasons = clean_reasons(facts, ground)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            found = await _batch(uow, batch_id)
            account, batch, _ = await _held(uow, found, ContributionEvent.HIDE)
            written = await uow.statements.of_batch(batch.id, lock=True)
            statements = [each for each in written if each.visibility is Visibility.PUBLIC]
            closing = list(
                await uow.reports.lock_for_statements(
                    [each.id for each in statements], open_ones=True
                )
            )
            await self._refuse_named(uow, written, reasons)
            hidden = replace(
                batch.apply(ContributionEvent.HIDE), decided_at=now, decision_reason=WITHDRAWN
            )
            decided = await record_decision(
                uow,
                self._action(hidden, ModerationActionKind.HIDE, decider, *reasons, to=account),
            )
            for statement in statements:
                await uow.statements.update(
                    replace(statement, visibility=Visibility.HIDDEN_MODERATED),
                    ChangeContext(author_id=decider.id, reason=WITHDRAWN_WITH_BATCH),
                )
            await uow.reports.close(
                [report.id for report in closing],
                ReportStatus.ACTIONED,
                decision_id=decided.id,
                decided_at=now,
            )
            await uow.contributions.set_status(hidden)
            await audit_transition(uow, batch, hidden, by=decider.id)
            await uow.commit()
        await self._tell(decided, closing)
        return BatchDecision(hidden, decided, len(statements))

    async def restore(
        self, moderator: AppUser, batch_id: ContributionId, *, facts: str, ground: str
    ) -> BatchDecision:
        """Lift the withdrawal of the batch: the statements it hid, and only those (their
        latest revision is still the withdrawal's), are public again; an open appeal of the
        withdrawal is answered (reversed), and the notifiers of the reports it closed are told
        again.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ReasonsNameANotifierError: If they name a notifier of a report about one of its
                statements.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such batch.
            InvalidTransition: If the batch is not withdrawn.
        """
        reasons = clean_reasons(facts, ground)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            found = await _batch(uow, batch_id)
            account, batch, appeal = await _held(uow, found, ContributionEvent.RESTORE)
            withdrawal = await self._withdrawal(uow, batch)
            statements = await uow.statements.of_batch(batch.id, lock=True)
            await self._refuse_named(uow, statements, reasons)
            reasons_now = await uow.statements.last_reasons([each.id for each in statements])
            shown_again = [
                each
                for each in statements
                if each.visibility is Visibility.HIDDEN_MODERATED
                and reasons_now.get(each.id) == WITHDRAWN_WITH_BATCH
            ]
            retold = (
                list(
                    await uow.reports.lock_for_statements(
                        (), open_ones=False, closed_by=withdrawal.id
                    )
                )
                if appeal is not None
                else []
            )
            restored = replace(
                batch.apply(ContributionEvent.RESTORE), decided_at=now, decision_reason=RESTORED
            )
            decided = await record_decision(
                uow,
                self._action(restored, ModerationActionKind.RESTORE, decider, *reasons, to=account),
            )
            for statement in shown_again:
                await uow.statements.update(
                    replace(statement, visibility=Visibility.PUBLIC),
                    ChangeContext(author_id=decider.id, reason=RESTORED_WITH_BATCH),
                )
            await uow.reports.close(
                [report.id for report in retold],
                ReportStatus.ACTIONED,
                decision_id=decided.id,
                decided_at=now,
            )
            await uow.contributions.set_status(restored)
            await audit_transition(uow, batch, restored, by=decider.id)
            await close_appeal(uow, appeal, decided, at=now)
            await uow.commit()
        await self._tell(decided, retold)
        return BatchDecision(restored, decided, len(shown_again))

    async def uphold(
        self, moderator: AppUser, batch_id: ContributionId, *, facts: str, ground: str
    ) -> BatchDecision:
        """Answer the appeal of the withdrawal of the batch by keeping it: nothing visible
        changes.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ReasonsNameANotifierError: If they name a notifier of a report about one of its
                statements.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such batch.
            ConflictError: If no appeal of its withdrawal waits.
        """
        reasons = clean_reasons(facts, ground)
        now = self._clock()
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            found = await _batch(uow, batch_id)
            account = await uow.users.hold(found.contributor_id)
            batch = await uow.contributions.lock_for_contributor(found.id, found.contributor_id)
            if account is None or batch is None:  # foreign keys: never
                raise LookupError("a batch without its account")
            appeal = await uow.appeals.lock_open(batch.id)
            if appeal is None or batch.status is not ContributionStatus.HIDDEN_MODERATED:
                raise ConflictError("no appeal of the withdrawal of this batch to uphold")
            await self._refuse_named(uow, await uow.statements.of_batch(batch.id), reasons)
            decided = await record_decision(
                uow,
                self._action(batch, ModerationActionKind.UPHOLD, decider, *reasons, to=account),
            )
            await close_appeal(uow, appeal, decided, at=now)
            await uow.commit()
        await self._tell(decided)
        return BatchDecision(batch, decided)

    async def _refuse_named(
        self, uow: UnitOfWork, statements: Sequence[Statement], reasons: tuple[str, str]
    ) -> None:
        """Refuse reasons that name a notifier of a report about a statement of the batch,
        whatever became of it (ADR-0036 point 20): the facts go to the importer, the ground to
        the notifiers a withdrawal or its restore tells.

        Raises:
            ReasonsNameANotifierError: In fixed words.
        """
        reports = await uow.reports.about_statements([each.id for each in statements])
        refuse_named_notifiers(reasons, reports, self._cipher)

    @staticmethod
    async def _withdrawal(uow: UnitOfWork, batch: Contribution) -> ModerationAction:
        decisions = await uow.moderation_actions.on_target(DecisionTarget.CONTRIBUTION, batch.id)
        hides = [each for each in decisions if each.action is ModerationActionKind.HIDE]
        if not hides:  # a withdrawn batch was withdrawn by a decision
            raise LookupError("a withdrawn batch without its withdrawal")
        return hides[-1]

    @staticmethod
    def _action(
        batch: Contribution,
        action: ModerationActionKind,
        decider: AppUser,
        facts: str,
        ground: str,
        *,
        to: AppUser | None = None,
    ) -> ModerationAction:
        """A decision on the batch, its facts written for its importer while their account
        lives (an acceptance needs it alive)."""
        return ModerationAction(
            id=ModerationActionId(uuid7()),
            target_type=DecisionTarget.CONTRIBUTION,
            target_id=batch.id,
            action=action,
            facts_and_circumstances=facts,
            legal_or_policy_ground=ground,
            decided_by=decider.id,
            sent_to_author=to is None or to.deleted_at is None,
        )

    async def _tell(self, decided: ModerationAction, closed: Sequence[Report] = ()) -> None:
        """Once committed: the decision in the log (by its IDs), the importer told, then each
        notifier who gave an address. A mail that does not leave is sent again by the daily
        job; it changes nothing decided."""
        self._log(
            "moderation_decided",
            action=decided.action.value,
            batch=str(decided.target_id),
            decision=str(decided.id),
        )
        if self._notifier is None:
            return
        await self._notifier.notify(decided.id)
        for report in closed:
            if report.reporter_email_encrypted is not None:
                await self._notifier.tell_notifier(report.id)


def _contradicted(lines: Iterable[SampledLine]) -> int:
    return sum(1 for line in lines if line.verdict is SampleVerdict.CONTRADICTED)
