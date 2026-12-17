# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import of entries ``paroles.statement/1`` through the contribution pipeline.

docs/11-format-entree.md §11.4 and §11.5, ADR-0009 and ADR-0011. The file has already been
validated line by line (all or nothing); ``preflight`` then checks what the format alone cannot
(the person exists and is active). ``run`` writes in batches; every new or changed statement goes
through a bot contribution, its automatic checks and the publication decision. Re-importing the
same entries changes nothing; a changed entry revises its statement, never duplicates it.
A created or revised statement is cut into passages in the same transaction (S06).
What an entry says of its source is written only by an entry its checks publish, and never while
its statement waits for review (S20): an entry held for review never changes a source that public
statements share.

An import never lifts a decision of moderation (S15): a statement hidden by a moderator takes
the correction of its source and stays hidden; a statement removed for a legal reason is not
touched at all, and its entry is counted as withheld. Nor does it ever revise a statement a
contribution wrote (community layer, S21, ADR-0034 point 8): its entry is withheld too, and
nothing is written, not even its source.

The writing itself (publisher, source, statement, passages) is the ``EntryWriter``'s, shared with
the verification of contributions.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from itertools import batched

from paroles.application.entry_writer import EntryWriter, described, text_sha256
from paroles.domain.contribution import CheckOutcome, ContributionEvent, decide_publication
from paroles.domain.entities import (
    AppUser,
    Contribution,
    Person,
    Statement,
    VerificationCheck,
)
from paroles.domain.entry_format import EntryError, EntryV1
from paroles.domain.enums import (
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DataLayer,
    PersonStatus,
    TrustTier,
    UserKind,
    Visibility,
)
from paroles.domain.errors import ImportRefusedError
from paroles.domain.ids import (
    ContributionId,
    PublisherId,
    StatementId,
    VerificationCheckId,
    uuid7,
)
from paroles.domain.registry import RegistryPublisher
from paroles.ports.repositories import ChangeContext, UnitOfWork

CHECK_ENGINE = "paroles-import"
_BOT_PREFIX = "bot:"


class Outcome(StrEnum):
    CREATED = "created"
    UNCHANGED = "unchanged"
    REVISED = "revised"
    HELD_FOR_REVIEW = "held_for_review"
    REJECTED = "rejected"
    # Left alone: the entry of a statement removed for a legal reason, or written by a contribution.
    WITHHELD = "withheld"


@dataclass(slots=True)
class ImportReport:
    entries: int = 0
    created: int = 0
    unchanged: int = 0
    revised: int = 0
    held_for_review: int = 0
    rejected: int = 0
    withheld: int = 0

    def count(self, outcome: Outcome) -> None:
        self.entries += 1
        setattr(self, outcome.value, getattr(self, outcome.value) + 1)


class ImportStatements:
    """Bulk import of entries by a bot account (maintainer only until V2, ADR-0011)."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        publishers: Mapping[str, RegistryPublisher],
        now: Callable[[], datetime],
        engine_version: str,
        batch_size: int = 200,
    ) -> None:
        self._uow_factory = uow_factory
        self._writer = EntryWriter(publishers=publishers)
        self._now = now
        self._engine_version = engine_version
        self._batch_size = batch_size

    # --- Before writing -------------------------------------------------------------------------

    async def preflight(self, entries: Iterable[tuple[int, EntryV1]]) -> list[EntryError]:
        """What the format cannot check alone: every person exists and is active."""
        persons: dict[str, Person | None] = {}
        errors: list[EntryError] = []
        async with self._uow_factory() as uow:
            for line, entry in entries:
                qid = entry.person.wikidata_qid
                if qid not in persons:
                    persons[qid] = await uow.persons.get_by_wikidata_qid(qid)
                problem = self._person_problem(qid, persons[qid])
                if problem is not None:
                    errors.append(EntryError(line, "person.wikidata_qid", problem))
        return errors

    @staticmethod
    def _person_problem(qid: str, person: Person | None) -> str | None:
        if person is None:
            return f"no person {qid} in the database (add it to the registry first)"
        if person.status is not PersonStatus.ACTIVE:
            return f"the person {qid} is {person.status.value}, not active"
        return None

    async def _bot(self, handle: str) -> AppUser:
        if not handle.startswith(_BOT_PREFIX):
            raise ImportRefusedError(f"only a bot account ({_BOT_PREFIX}...) may import in bulk")
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_handle(handle)
        if user is None or user.kind is not UserKind.BOT:
            raise ImportRefusedError(f"{handle} is not an existing bot account")
        return user

    # --- Writing --------------------------------------------------------------------------------

    async def run(
        self, entries: Iterable[tuple[int, EntryV1]], *, contributor_handle: str
    ) -> ImportReport:
        """Write the entries in batches, one transaction per batch.

        An interrupted import can be run again: what was written is found again, not duplicated.
        """
        bot = await self._bot(contributor_handle)
        report = ImportReport()
        for batch in batched(entries, self._batch_size, strict=False):
            async with self._uow_factory() as uow:
                for line, entry in batch:
                    report.count(await self._import_one(uow, bot, line, entry))
                await uow.commit()
        return report

    async def _import_one(
        self, uow: UnitOfWork, bot: AppUser, line: int, entry: EntryV1
    ) -> Outcome:
        person = await uow.persons.get_by_wikidata_qid(entry.person.wikidata_qid)
        problem = self._person_problem(entry.person.wikidata_qid, person)
        if person is None or problem is not None:
            raise ImportRefusedError(f"line {line}: {problem}")
        context = ChangeContext(
            author_id=bot.id,
            reason=f"import by {bot.handle} ({entry.provenance.adapter} "
            f"{entry.provenance.adapter_version})",
        )
        writer = self._writer
        publisher_id, trust_tier = await writer.publisher(uow, entry, context)
        found = await writer.find_source(uow, entry)
        source = writer.wanted_source(entry, found, publisher_id)
        existing = (
            None
            if found is None
            else await uow.statements.find_in_source(
                source.id,
                source_record_id=entry.provenance.source_record_id,
                text_sha256=text_sha256(entry.text),
            )
        )
        if existing is not None:
            settled = await self._nothing_to_write(
                uow, existing, described(existing, entry, person, source), entry
            )
            if settled is not None:
                # Unchanged words: the source is written as a published entry's would be (checked
                # as one), and never under a statement that waits for review.
                if (
                    settled is Outcome.UNCHANGED
                    and existing.visibility is not Visibility.HIDDEN_PENDING
                    and self._published(entry, publisher_id, trust_tier)
                ):
                    await writer.write_source(uow, source, found, context)
                return settled
        # The removal is about the words, not about one record of one file: the same words of
        # the person stay out under another record ID or from another source.
        elif await uow.statements.has_removed_text(person.id, text_sha256(entry.text)):
            return Outcome.WITHHELD

        contribution, checks = self._contribution(entry, bot, existing, publisher_id)
        decision = decide_publication(
            DataLayer.CURATED, trust_tier, [check.outcome for check in checks]
        )
        now = self._now()
        contribution = replace(
            contribution.apply(decision.event),
            decided_at=now,
            decision_reason=f"automatic checks: {decision.status.value}",
        )
        await uow.contributions.add(contribution)
        for check in checks:
            await uow.checks.add(check)
        written = ChangeContext(
            author_id=bot.id, reason=context.reason, contribution_id=contribution.id
        )

        if decision.status is ContributionStatus.AUTO_REJECTED:
            return Outcome.REJECTED
        published = decision.status is ContributionStatus.PUBLISHED
        # What the entry says of its source is written only if the entry is published (its
        # statement may stay hidden by a moderator): a source shared with public statements never
        # shows what waits for a decision. A new source is written in any case (its statement
        # points at it), and only that hidden statement points at it.
        if published or found is None:
            source = await writer.write_source(uow, source, found, context)
        if existing is None:
            new = Statement(
                id=StatementId(uuid7()),
                source_id=source.id,
                person_id=person.id,
                text=entry.text,
                language=entry.language,
                layer=DataLayer.CURATED,
                verification_level=decision.verification_level,
                visibility=decision.visibility,
                contribution_id=contribution.id,
                contributor_id=bot.id,
            )
            await writer.add_statement(uow, described(new, entry, person, source), written)
            return Outcome.CREATED if published else Outcome.HELD_FOR_REVIEW
        if not published:
            return Outcome.HELD_FOR_REVIEW  # the correction waits; the statement is unchanged
        moderated = existing.visibility is Visibility.HIDDEN_MODERATED
        corrected = replace(
            described(existing, entry, person, source),
            verification_level=decision.verification_level,
            # Only a moderator restores what a moderator hid.
            visibility=existing.visibility if moderated else decision.visibility,
        )
        await writer.revise_statement(uow, corrected, written)
        return Outcome.REVISED

    @staticmethod
    async def _nothing_to_write(
        uow: UnitOfWork, existing: Statement, described: Statement, entry: EntryV1
    ) -> Outcome | None:
        """The outcome of an entry that changes nothing of its statement; None if it does."""
        if existing.visibility is Visibility.REMOVED_LEGAL:
            return Outcome.WITHHELD  # whatever the entry says now
        if existing.layer is DataLayer.COMMUNITY:
            return Outcome.WITHHELD  # what a contribution wrote is never revised by an import
        if described == existing:
            return Outcome.UNCHANGED
        if await uow.contributions.pending_correction(existing.id, entry.to_json_dict()):
            return Outcome.HELD_FOR_REVIEW  # already in the review queue: not queued twice
        return None

    def _contribution(
        self,
        entry: EntryV1,
        bot: AppUser,
        existing: Statement | None,
        publisher_id: PublisherId | None,
    ) -> tuple[Contribution, list[VerificationCheck]]:
        now = self._now()
        contribution = Contribution(
            id=ContributionId(uuid7()),
            contributor_id=bot.id,
            kind=(
                ContributionKind.ADD_STATEMENT
                if existing is None
                else ContributionKind.CORRECT_STATEMENT
            ),
            payload=entry.to_json_dict(),
            created_at=now,
            target_type=None if existing is None else "statement",
            target_id=None if existing is None else existing.id,
        ).apply(ContributionEvent.START_AUTO_CHECKS)

        def check(kind: CheckKind, result: CheckResult, **details: object) -> VerificationCheck:
            return VerificationCheck(
                id=VerificationCheckId(uuid7()),
                contribution_id=contribution.id,
                kind=kind,
                result=result,
                engine=CHECK_ENGINE,
                engine_version=self._engine_version,
                created_at=now,
                details=details,
            )

        checks = [
            check(kind, result, **details)
            for kind, result, details in self._results(entry, publisher_id)
        ]
        return contribution, checks

    @staticmethod
    def _results(
        entry: EntryV1, publisher_id: PublisherId | None
    ) -> list[tuple[CheckKind, CheckResult, dict[str, object]]]:
        """What the automatic checks of an import find for ``entry``, with their details."""
        known = publisher_id is not None
        return [
            (CheckKind.SCHEMA_VALID, CheckResult.PASS, {"format": "paroles.statement/1"}),
            (
                CheckKind.PUBLIC_FIGURE,
                CheckResult.PASS,
                {"wikidata_qid": entry.person.wikidata_qid},
            ),
            (
                CheckKind.PUBLISHER_ALLOWLIST,
                CheckResult.PASS if known else CheckResult.FAIL,
                {"publisher_domain": entry.source.publisher_domain},
            ),
            (CheckKind.DUPLICATE, CheckResult.PASS, {}),
        ]

    def _published(
        self, entry: EntryV1, publisher_id: PublisherId | None, trust_tier: TrustTier
    ) -> bool:
        """Whether the checks of ``entry`` would publish it; nothing is recorded."""
        results = self._results(entry, publisher_id)
        outcomes = [CheckOutcome(kind, result) for kind, result, _ in results]
        decision = decide_publication(DataLayer.CURATED, trust_tier, outcomes)
        return decision.status is ContributionStatus.PUBLISHED
