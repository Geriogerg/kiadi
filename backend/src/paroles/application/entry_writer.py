# SPDX-License-Identifier: AGPL-3.0-or-later
"""The writing of a decided entry: its publisher, its source, its statement and its passages.

Shared by the import (the entries of a bot, docs/11-format-entree.md §11.5) and by the
verification of contributions (roadmap S21, ADR-0034 point 8). Nothing is decided here: the caller
has checked the entry and taken the publication decision. Every write goes through a repository,
with a revision; a statement written or revised is cut into passages in the same transaction.

A contribution only creates. Its statement is of the community layer, written in the name of its
contributor, with the contribution's id as its record in the source, and its words are those of
the checked entry (the page's own characters, ADR-0034 point 2). Its source is the one already at
its address, whatever its external id: a public statement shows it, and it never changes; no
public statement shows it, and it takes what was read on the page. A new source is of the
community layer.
"""

import hashlib
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime

from paroles.application.verify_entry import VERIFIER_ENGINE
from paroles.domain.contribution import PublicationDecision
from paroles.domain.entities import Contribution, Person, Publisher, Source, Statement
from paroles.domain.entry_format import EntryV1, PartialDate
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    TrustTier,
)
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import PublisherId, SourceId, StatementId, uuid7
from paroles.domain.registry import RegistryPublisher
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext, UnitOfWork


def instant(value: PartialDate | None) -> datetime | None:
    """The first instant (UTC) of a date known to the year, the month or the day."""
    if value is None:
        return None
    return datetime(value.day.year, value.day.month, value.day.day, tzinfo=UTC)


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def described(base: Statement, entry: EntryV1, person: Person, source: Source) -> Statement:
    """``base`` with everything the entry says; its trust fields and history are kept."""
    locator = entry.locator
    return replace(
        base,
        source_id=source.id,
        person_id=person.id,
        text=entry.text,
        language=entry.language,
        spoken_at=instant(entry.spoken_at),
        spoken_at_precision=None if entry.spoken_at is None else entry.spoken_at.precision,
        source_record_id=entry.provenance.source_record_id,
        char_start=None if locator is None else locator.char_start,
        char_end=None if locator is None else locator.char_end,
        start_ms=None if locator is None else locator.start_ms,
        end_ms=None if locator is None else locator.end_ms,
    )


def contribution_reason(engine_version: str) -> str:
    """The reason of every revision a checked contribution writes (ADR-0034 point 8)."""
    return f"contribution checked by {VERIFIER_ENGINE} {engine_version}"


class EntryWriter:
    """Writes what an entry says, once its publication is decided."""

    def __init__(self, *, publishers: Mapping[str, RegistryPublisher]) -> None:
        self._publishers = publishers

    async def publisher(
        self, uow: UnitOfWork, entry: EntryV1, context: ChangeContext
    ) -> tuple[PublisherId | None, TrustTier]:
        """The publisher and its trust tier come from the registry only (§11.3)."""
        existing, wanted = await self.wanted_publisher(uow, entry)
        if wanted is None:
            return None, TrustTier.UNVERIFIED
        if existing is None:
            await uow.publishers.add(wanted, context)
        elif wanted != existing:
            await uow.publishers.update(wanted, context)
        return wanted.id, wanted.trust_tier

    async def wanted_publisher(
        self, uow: UnitOfWork, entry: EntryV1
    ) -> tuple[Publisher | None, Publisher | None]:
        """The publisher as the base has it, and as the registry describes it (None: the
        registry does not know it); nothing is written."""
        domain = entry.source.publisher_domain
        registered = None if domain is None else self._publishers.get(domain)
        if domain is None or registered is None:
            return None, None
        existing = await uow.publishers.get_by_domain(domain)
        return existing, Publisher(
            id=existing.id if existing is not None else PublisherId(uuid7()),
            name=registered.name,
            domain=domain,
            kind=registered.kind,
            trust_tier=registered.trust_tier,
            wikidata_qid=None if existing is None else existing.wikidata_qid,
            allowlisted_for_av=registered.allowlisted_for_av,
        )

    # --- The import's source ----------------------------------------------------------------------

    @staticmethod
    async def find_source(uow: UnitOfWork, entry: EntryV1) -> Source | None:
        """The source of an imported entry: by its external id, else by its URL (§11.5)."""
        ref = entry.source
        if ref.external_id is not None:
            return await uow.sources.get_by_external_id(ref.kind, ref.external_id)
        return await uow.sources.get_by_url(ref.url)

    @staticmethod
    def wanted_source(
        entry: EntryV1,
        existing: Source | None,
        publisher_id: PublisherId | None,
        *,
        layer: DataLayer = DataLayer.CURATED,
        origin: OriginKind = OriginKind.BULK_IMPORT,
    ) -> Source:
        """The source as the entry describes it; nothing is written. An existing source keeps
        its layer and its origin."""
        ref = entry.source
        return Source(
            id=existing.id if existing is not None else SourceId(uuid7()),
            kind=ref.kind,
            canonical_url=ref.url,
            layer=layer if existing is None else existing.layer,
            origin=origin if existing is None else existing.origin,
            publisher_id=publisher_id,
            external_id=ref.external_id,
            title=ref.title,
            published_at=instant(ref.published_at),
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
    async def write_source(
        uow: UnitOfWork, wanted: Source, existing: Source | None, context: ChangeContext
    ) -> Source:
        if existing is None:
            return await uow.sources.add(wanted, context)
        if wanted == existing:
            return existing
        return await uow.sources.update(wanted, context)

    # --- Statements -------------------------------------------------------------------------------

    @staticmethod
    async def add_statement(
        uow: UnitOfWork, statement: Statement, context: ChangeContext
    ) -> Statement:
        stored = await uow.statements.add(statement, context)
        await uow.passages.replace_for_statement(stored.id, segment_statement(stored))
        return stored

    @staticmethod
    async def revise_statement(
        uow: UnitOfWork, statement: Statement, context: ChangeContext
    ) -> Statement:
        stored = await uow.statements.update(statement, context)
        await uow.passages.replace_for_statement(stored.id, segment_statement(stored))
        return stored

    # --- A checked contribution (ADR-0034 point 8) ------------------------------------------------

    async def create_contributed(
        self,
        uow: UnitOfWork,
        entry: EntryV1,
        *,
        person: Person,
        contribution: Contribution,
        decision: PublicationDecision,
        publisher_id: PublisherId | None,
        engine_version: str,
        reason: str | None = None,
    ) -> Statement:
        """Write the statement of a published contribution, from its checked ``entry``; the
        revisions say ``reason`` (a moderator's approval, S25), else that the checks published
        it.

        Raises:
            InvariantViolationError: If the contribution is not published, is not the proposal
                of a new statement, already wrote its statement, or ``entry`` names another
                person than ``person``.
        """
        if decision.status is not ContributionStatus.PUBLISHED:
            raise InvariantViolationError("only a published contribution writes its statement")
        if contribution.kind is not ContributionKind.ADD_STATEMENT:
            raise InvariantViolationError("a contribution only creates a statement")
        if entry.person.wikidata_qid != person.wikidata_qid:
            raise InvariantViolationError("the entry names another person")
        context = ChangeContext(
            author_id=contribution.contributor_id,
            reason=reason or contribution_reason(engine_version),
            contribution_id=contribution.id,
        )
        record = str(contribution.id)
        found = await self.contributed_source(uow, entry)
        if found is not None and await uow.statements.find_in_source(
            found.id, source_record_id=record, text_sha256=text_sha256(entry.text)
        ):
            raise InvariantViolationError("a contribution writes its statement once")
        source = await self._attach(uow, entry, found, publisher_id, context)
        new = Statement(
            id=StatementId(uuid7()),
            source_id=source.id,
            person_id=person.id,
            text=entry.text,
            language=entry.language,
            layer=DataLayer.COMMUNITY,
            verification_level=decision.verification_level,
            visibility=decision.visibility,
            contribution_id=contribution.id,
            contributor_id=contribution.contributor_id,
        )
        statement = replace(described(new, entry, person, source), source_record_id=record)
        return await self.add_statement(uow, statement, context)

    @staticmethod
    async def contributed_source(uow: UnitOfWork, entry: EntryV1) -> Source | None:
        """The source a contribution's statement goes to, whatever its visibility: the one its
        external ID names, else the first at its address (None: a new one)."""
        ref = entry.source
        if ref.external_id is not None:
            return await uow.sources.get_by_external_id(ref.kind, ref.external_id)
        return await uow.sources.first_at_url(ref.url)

    async def _attach(
        self,
        uow: UnitOfWork,
        entry: EntryV1,
        found: Source | None,
        publisher_id: PublisherId | None,
        context: ChangeContext,
    ) -> Source:
        """The source the contribution's statement points at, written as the rule says."""
        if found is None:
            wanted = self.wanted_source(
                entry,
                None,
                publisher_id,
                layer=DataLayer.COMMUNITY,
                origin=OriginKind.CONTRIBUTION,
            )
            return await uow.sources.add(wanted, context)
        if await uow.statements.any_public_in_source(found.id):
            return found  # attached only: what the public sees of a source never changes here
        # What the page gave (its title, the publisher of its address); the rest is kept.
        read = replace(
            found,
            title=entry.source.title if entry.source.title is not None else found.title,
            publisher_id=publisher_id if publisher_id is not None else found.publisher_id,
        )
        return await self.write_source(uow, read, found, context)
