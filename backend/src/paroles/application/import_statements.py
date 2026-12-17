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
touched at all, and its entry is counted as withheld.
"""

import hashlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from itertools import batched

from paroles.domain.contribution import CheckOutcome, ContributionEvent, decide_publication
from paroles.domain.entities import (
    AppUser,
    Contribution,
    Person,
    Publisher,
    Source,
    Statement,
    VerificationCheck,
)
from paroles.domain.entry_format import EntryError, EntryV1, PartialDate
from paroles.domain.enums import (
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    PersonStatus,
    TrustTier,
    UserKind,
    Visibility,
)
from paroles.domain.errors import ImportRefusedError
from paroles.domain.ids import (
    ContributionId,
    PublisherId,
    SourceId,
    StatementId,
    VerificationCheckId,
    uuid7,
)
from paroles.domain.registry import RegistryPublisher
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext, UnitOfWork

CHECK_ENGINE = "paroles-import"
_BOT_PREFIX = "bot:"


class Outcome(StrEnum):
    CREATED = "created"
    UNCHANGED = "unchanged"
    REVISED = "revised"
    HELD_FOR_REVIEW = "held_for_review"
    REJECTED = "rejected"
    WITHHELD = "withheld"  # the entry of a statement removed for a legal reason: left alone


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


def _instant(value: PartialDate | None) -> datetime | None:
    """The first instant (UTC) of a date known to the year, the month or the day."""
    if value is None:
        return None
    return datetime(value.day.year, value.day.month, value.day.day, tzinfo=UTC)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _described(base: Statement, entry: EntryV1, person: Person, source: Source) -> Statement:
    """``base`` with everything the entry says; its trust fields and history are kept."""
    locator = entry.locator
    return replace(
        base,
        source_id=source.id,
        person_id=person.id,
        text=entry.text,
        language=entry.language,
        spoken_at=_instant(entry.spoken_at),
        spoken_at_precision=None if entry.spoken_at is None else entry.spoken_at.precision,
        source_record_id=entry.provenance.source_record_id,
        char_start=None if locator is None else locator.char_start,
        char_end=None if locator is None else locator.char_end,
        start_ms=None if locator is None else locator.start_ms,
        end_ms=None if locator is None else locator.end_ms,
    )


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
        self._publishers = publishers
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
        publisher_id, trust_tier = await self._publisher(uow, entry, context)
        found = await self._find_source(uow, entry)
        source = self._wanted_source(entry, found, publisher_id)
        existing = (
            None
            if found is None
            else await uow.statements.find_in_source(
                source.id,
                source_record_id=entry.provenance.source_record_id,
                text_sha256=_sha256(entry.text),
            )
        )
        if existing is not None:
            settled = await self._nothing_to_write(
                uow, existing, _described(existing, entry, person, source), entry
            )
            if settled is not None:
                # Unchanged words: the source is written as a published entry's would be (checked
                # as one), and never under a statement that waits for review.
                if (
                    settled is Outcome.UNCHANGED
                    and existing.visibility is not Visibility.HIDDEN_PENDING
                    and self._published(entry, publisher_id, trust_tier)
                ):
                    await self._write_source(uow, source, found, context)
                return settled
        # The removal is about the words, not about one record of one file: the same words of
        # the person stay out under another record ID or from another source.
        elif await uow.statements.has_removed_text(person.id, _sha256(entry.text)):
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
            source = await self._write_source(uow, source, found, context)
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
            stored = await uow.statements.add(_described(new, entry, person, source), written)
            await uow.passages.replace_for_statement(stored.id, segment_statement(stored))
            return Outcome.CREATED if published else Outcome.HELD_FOR_REVIEW
        if not published:
            return Outcome.HELD_FOR_REVIEW  # the correction waits; the statement is unchanged
        moderated = existing.visibility is Visibility.HIDDEN_MODERATED
        corrected = replace(
            _described(existing, entry, person, source),
            verification_level=decision.verification_level,
            # Only a moderator restores what a moderator hid.
            visibility=existing.visibility if moderated else decision.visibility,
        )
        stored = await uow.statements.update(corrected, written)
        await uow.passages.replace_for_statement(stored.id, segment_statement(stored))
        return Outcome.REVISED

    @staticmethod
    async def _nothing_to_write(
        uow: UnitOfWork, existing: Statement, described: Statement, entry: EntryV1
    ) -> Outcome | None:
        """The outcome of an entry that changes nothing of its statement; None if it does."""
        if existing.visibility is Visibility.REMOVED_LEGAL:
            return Outcome.WITHHELD  # whatever the entry says now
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

    async def _publisher(
        self, uow: UnitOfWork, entry: EntryV1, context: ChangeContext
    ) -> tuple[PublisherId | None, TrustTier]:
        """The publisher and its trust tier come from the registry only (§11.3)."""
        domain = entry.source.publisher_domain
        registered = None if domain is None else self._publishers.get(domain)
        if domain is None or registered is None:
            return None, TrustTier.UNVERIFIED
        existing = await uow.publishers.get_by_domain(domain)
        wanted = Publisher(
            id=existing.id if existing is not None else PublisherId(uuid7()),
            name=registered.name,
            domain=domain,
            kind=registered.kind,
            trust_tier=registered.trust_tier,
            wikidata_qid=None if existing is None else existing.wikidata_qid,
            allowlisted_for_av=registered.allowlisted_for_av,
        )
        if existing is None:
            await uow.publishers.add(wanted, context)
        elif wanted != existing:
            await uow.publishers.update(wanted, context)
        return wanted.id, registered.trust_tier

    @staticmethod
    async def _find_source(uow: UnitOfWork, entry: EntryV1) -> Source | None:
        ref = entry.source
        if ref.external_id is not None:
            return await uow.sources.get_by_external_id(ref.kind, ref.external_id)
        return await uow.sources.get_by_url(ref.url)

    @staticmethod
    def _wanted_source(
        entry: EntryV1, existing: Source | None, publisher_id: PublisherId | None
    ) -> Source:
        """The source as the entry describes it; nothing is written."""
        ref = entry.source
        return Source(
            id=existing.id if existing is not None else SourceId(uuid7()),
            kind=ref.kind,
            canonical_url=ref.url,
            layer=DataLayer.CURATED if existing is None else existing.layer,
            origin=OriginKind.BULK_IMPORT if existing is None else existing.origin,
            publisher_id=publisher_id,
            external_id=ref.external_id,
            title=ref.title,
            published_at=_instant(ref.published_at),
            published_at_precision=None if ref.published_at is None else ref.published_at.precision,
            language=entry.language,
            license=ref.license.value,
            # When it was first retrieved; a re-import alone is not a change of the source.
            retrieved_at=(
                entry.provenance.retrieved_at if existing is None else existing.retrieved_at
            ),
            content_hash=None if existing is None else existing.content_hash,
        )

    @staticmethod
    async def _write_source(
        uow: UnitOfWork, wanted: Source, existing: Source | None, context: ChangeContext
    ) -> Source:
        if existing is None:
            return await uow.sources.add(wanted, context)
        if wanted == existing:
            return existing
        return await uow.sources.update(wanted, context)
