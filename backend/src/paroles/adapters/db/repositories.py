# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQLAlchemy implementations of the persistence ports.

Repositories never commit: the unit of work owns the transaction. For versioned entities, the
entity and its revision are flushed together, so they are kept or lost together.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    SQLColumnExpression,
    Text,
    and_,
    case,
    delete,
    exists,
    func,
    literal,
    or_,
    select,
    text,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Executable

from paroles.adapters.db import mappers
from paroles.adapters.db.models import (
    AppealRow,
    AppUserRow,
    AuditEventRow,
    Base,
    BatchSampleRow,
    ContributionEvidenceRow,
    ContributionRow,
    ModerationActionRow,
    PassageRow,
    PersonRow,
    PipelineStepRow,
    PublisherRow,
    RevisionRow,
    SourceArchiveRow,
    SourceRow,
    SpeakerAttributionRow,
    StanceJudgmentRow,
    StatementRow,
    VerificationCheckRow,
)
from paroles.adapters.db.revisions import (
    list_revisions,
    next_revision_number,
    record_revision,
    snapshot,
)
from paroles.domain.claims import PassageCard
from paroles.domain.contribution import ContributionCursor
from paroles.domain.contributor_tier import ContributorRecord
from paroles.domain.entities import (
    AppUser,
    Contribution,
    Passage,
    Person,
    Publisher,
    Source,
    SourceArchive,
    SpeakerAttribution,
    Statement,
    VerificationCheck,
    profile_shown,
)
from paroles.domain.enums import (
    AppealStatus,
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    DecisionTarget,
    PersonStatus,
    PipelineStepStatus,
    SourceKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import (
    ChangeContextError,
    ConflictError,
    InvariantViolationError,
    NotFoundError,
)
from paroles.domain.held_entries import HeldEntry
from paroles.domain.ids import (
    ContributionId,
    PassageId,
    PersonId,
    PublisherId,
    SourceId,
    SpeakerAttributionId,
    StatementId,
    UserId,
)
from paroles.domain.import_batch import BatchSample, ContradictedWords
from paroles.domain.revisions import Revision
from paroles.domain.segmentation import carry_ids
from paroles.domain.verification_queue import (
    CONTRIBUTION_ENTITY,
    VERIFY_STEP,
    ContributionEvidence,
    PipelineStep,
    RetryPolicy,
)
from paroles.ports.repositories import AuditEntry, ChangeContext

MAX_PAGE_SIZE = 200
# An account's statements that moderation took down, and the checks that contradict a
# contribution: what keeps an account new (ADR-0034 point 5).
# The proposals an account sends one by one: neither a batch of entries nor a statement its
# acceptance published (S37), which have their own limit and stay out of the tier (ADR-0037).
_ONE_BY_ONE = (
    ContributionRow.batch_id.is_(None),
    ContributionRow.kind != ContributionKind.IMPORT_BATCH,
)
_MODERATED = (Visibility.HIDDEN_MODERATED, Visibility.REMOVED_LEGAL)
_CONTRADICTING = (CheckKind.TEXT_MATCH, CheckKind.ASR_MATCH, CheckKind.SPEAKER_IDENTITY)

# What the public may read: a public statement of an accepted person (not proposed or rejected).
PUBLIC_STATEMENT = (
    StatementRow.visibility == Visibility.PUBLIC,
    exists().where(PersonRow.id == StatementRow.person_id, PersonRow.status == PersonStatus.ACTIVE),
)


async def _flush(session: AsyncSession) -> None:
    """Send pending writes; translate constraint violations into a domain error."""
    try:
        await session.flush()
    except IntegrityError as exc:
        raise _conflict(exc) from exc


async def _write(session: AsyncSession, statement: Executable, *params: Any) -> None:
    """Run one write; translate a constraint violation into a domain error, as ``_flush``."""
    try:
        await session.execute(statement, *params)
    except IntegrityError as exc:
        raise _conflict(exc) from exc


def _conflict(exc: IntegrityError) -> ConflictError:
    # Name the constraint only: the database's detail message can quote stored values.
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    return ConflictError(
        f"the write violates constraint {constraint}" if constraint else "the write conflicts"
    )


class _VersionedRepository[E, R: Base]:
    """Create and update for an entity whose every write is recorded in ``revision``."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        entity_type: str,
        row_cls: type[R],
        to_domain: Callable[[R], E],
        to_row: Callable[[E], R],
    ) -> None:
        self._session = session
        self._entity_type = entity_type
        self._row_cls = row_cls
        self._to_domain = to_domain
        self._to_row = to_row

    def _numbered(self, entity: E, number: int) -> E:
        """Hook for entities that carry their own revision number."""
        return entity

    def _check_base(self, entity: E, current: E) -> None:
        """Hook: refuse an update prepared from an outdated version of the entity."""

    def _write_children(self, row: R, entity: E) -> None:
        """Hook: bring the rows that belong to the entity in line with it."""

    @staticmethod
    def _require(context: ChangeContext) -> None:
        # ChangeContext validates itself; this refuses None passed in spite of the types.
        if not isinstance(context, ChangeContext):
            raise ChangeContextError("a change to a versioned entity needs an author and a reason")

    async def _get(self, entity_id: UUID) -> E | None:
        row = await self._session.get(self._row_cls, entity_id)
        return None if row is None else self._to_domain(row)

    async def _one(self, *criteria: Any) -> E | None:
        row = await self._session.scalar(select(self._row_cls).where(*criteria))
        return None if row is None else self._to_domain(row)

    async def _add(self, entity: E, entity_id: UUID, context: ChangeContext) -> E:
        self._require(context)
        stored = self._numbered(entity, 1)
        row = self._to_row(stored)
        self._write_children(row, stored)
        self._session.add(row)
        record_revision(
            self._session,
            entity_type=self._entity_type,
            entity_id=entity_id,
            number=1,
            data=snapshot(stored),
            context=context,
        )
        await _flush(self._session)
        return stored

    async def _update(self, entity: E, entity_id: UUID, context: ChangeContext) -> E:
        self._require(context)
        # Lock the row: two concurrent updates get consecutive revision numbers. Reload it
        # even if this session already holds it, so the comparison uses the stored state.
        row = await self._session.get(
            self._row_cls, entity_id, with_for_update=True, populate_existing=True
        )
        if row is None:
            raise NotFoundError(f"{self._entity_type} {entity_id} does not exist")
        current = self._to_domain(row)
        self._check_base(entity, current)
        number = await next_revision_number(self._session, self._entity_type, entity_id)
        if self._numbered(entity, number - 1) == self._numbered(current, number - 1):
            return current  # nothing changed: no revision
        stored = self._numbered(entity, number)
        self._write_children(await self._session.merge(self._to_row(stored)), stored)
        record_revision(
            self._session,
            entity_type=self._entity_type,
            entity_id=entity_id,
            number=number,
            data=snapshot(stored),
            context=context,
        )
        await _flush(self._session)
        return stored


class SqlPersonRepository(_VersionedRepository[Person, PersonRow]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(
            session,
            entity_type="person",
            row_cls=PersonRow,
            to_domain=mappers.person_to_domain,
            to_row=mappers.person_to_row,
        )

    def _write_children(self, row: PersonRow, entity: Person) -> None:
        # Replace the affiliation rows only when the set changed; an unchanged set keeps its rows.
        # A change replaces them all: their ids are not stable and must not be referenced.
        stored = Person.ordered(mappers.affiliation_to_domain(item) for item in row.affiliations)
        if stored != entity.affiliations:
            row.affiliations = [mappers.affiliation_to_row(item) for item in entity.affiliations]

    async def get(self, person_id: PersonId) -> Person | None:
        return await self._get(person_id)

    async def get_by_wikidata_qid(self, qid: str) -> Person | None:
        return await self._one(PersonRow.wikidata_qid == qid)

    async def get_by_an_actor_ref(self, an_actor_ref: str) -> Person | None:
        return await self._one(PersonRow.an_actor_ref == an_actor_ref)

    async def by_wikidata_qids(self, qids: Collection[str]) -> Mapping[str, Person]:
        if not qids:
            return {}
        rows = await self._session.scalars(
            select(PersonRow).where(PersonRow.wikidata_qid.in_(sorted(set(qids))))
        )
        return {row.wikidata_qid: self._to_domain(row) for row in rows if row.wikidata_qid}

    async def search(self, query: str, limit: int) -> Sequence[Person]:
        needle = _folded(literal(_like_escaped(query), Text))
        name = _folded(PersonRow.display_name)
        # The aliases as one text, each after a space: a word of an alias starts after one.
        aliases = _folded(func.array_to_string(PersonRow.search_aliases, " | "))
        rank = case(
            (_starts_a_word(name, needle), 0), (_starts_a_word(aliases, needle), 1), else_=2
        )
        rows = await self._session.scalars(
            select(PersonRow)
            .where(
                PersonRow.status == PersonStatus.ACTIVE,
                or_(_holds(name, needle), _holds(aliases, needle)),
            )
            .order_by(rank, name, PersonRow.id)
            .limit(limit)
        )
        return [self._to_domain(row) for row in rows]

    async def by_actor_ref(self) -> Mapping[str, Person]:
        rows = await self._session.scalars(
            select(PersonRow).where(
                PersonRow.status == PersonStatus.ACTIVE,
                PersonRow.an_actor_ref.is_not(None),
                PersonRow.wikidata_qid.is_not(None),
            )
        )
        return {row.an_actor_ref: self._to_domain(row) for row in rows if row.an_actor_ref}

    async def written_by(
        self, contribution_ids: Collection[ContributionId]
    ) -> Mapping[ContributionId, PersonId]:
        rows = await self._session.execute(
            select(RevisionRow.contribution_id, RevisionRow.entity_id).where(
                RevisionRow.entity_type == "person",
                RevisionRow.contribution_id.in_(list(contribution_ids)),
            )
        )
        return {
            ContributionId(contribution_id): PersonId(person_id)
            for contribution_id, person_id in rows
            if contribution_id is not None  # never, by the filter: it narrows the column's type
        }

    async def add(self, person: Person, context: ChangeContext) -> Person:
        return await self._add(person, person.id, context)

    async def update(self, person: Person, context: ChangeContext) -> Person:
        return await self._update(person, person.id, context)


def _folded(text: SQLColumnExpression[Any]) -> ColumnElement[str]:
    """``text`` in lower case, without accents."""
    return func.unaccent(func.lower(text), type_=Text)


def _like_escaped(text: str) -> str:
    """``text`` matched as written by LIKE: its wildcards and escape character escaped."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _holds(text: ColumnElement[str], needle: ColumnElement[str]) -> ColumnElement[bool]:
    return text.like("%" + needle + "%", escape="\\")


# A word starts the text, or follows a space, a hyphen or an apostrophe ("Jean-Luc", "d'Estaing").
_WORD_STARTS = (" ", "-", "'", "\u2019")


def _starts_a_word(text: ColumnElement[str], needle: ColumnElement[str]) -> ColumnElement[bool]:
    return or_(
        text.like(needle + "%", escape="\\"),
        *(text.like("%" + before + needle + "%", escape="\\") for before in _WORD_STARTS),
    )


class SqlPublisherRepository(_VersionedRepository[Publisher, PublisherRow]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(
            session,
            entity_type="publisher",
            row_cls=PublisherRow,
            to_domain=mappers.publisher_to_domain,
            to_row=mappers.publisher_to_row,
        )

    async def get(self, publisher_id: PublisherId) -> Publisher | None:
        return await self._get(publisher_id)

    async def get_by_domain(self, domain: str) -> Publisher | None:
        return await self._one(PublisherRow.domain == domain)

    async def add(self, publisher: Publisher, context: ChangeContext) -> Publisher:
        return await self._add(publisher, publisher.id, context)

    async def update(self, publisher: Publisher, context: ChangeContext) -> Publisher:
        return await self._update(publisher, publisher.id, context)


class SqlSourceRepository(_VersionedRepository[Source, SourceRow]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(
            session,
            entity_type="source",
            row_cls=SourceRow,
            to_domain=mappers.source_to_domain,
            to_row=mappers.source_to_row,
        )

    async def get(self, source_id: SourceId) -> Source | None:
        return await self._get(source_id)

    async def get_by_external_id(self, kind: SourceKind, external_id: str) -> Source | None:
        return await self._one(SourceRow.kind == kind, SourceRow.external_id == external_id)

    async def get_by_url(self, canonical_url: str) -> Source | None:
        return await self._one(
            SourceRow.canonical_url == canonical_url, SourceRow.external_id.is_(None)
        )

    async def shown_at(
        self, urls: Collection[str], externals: Collection[tuple[SourceKind, str]]
    ) -> Sequence[Source]:
        wanted: list[ColumnElement[bool]] = [SourceRow.canonical_url.in_(list(urls))]
        wanted.extend(
            and_(SourceRow.kind == kind, SourceRow.external_id == external_id)
            for kind, external_id in externals
        )
        shown = exists().where(StatementRow.source_id == SourceRow.id, *PUBLIC_STATEMENT)
        rows = await self._session.scalars(
            select(SourceRow).where(or_(*wanted), shown).order_by(SourceRow.id)
        )
        return [self._to_domain(row) for row in rows]

    async def first_at_url(self, canonical_url: str) -> Source | None:
        row = await self._session.scalar(
            select(SourceRow)
            .where(SourceRow.canonical_url == canonical_url)
            .order_by(SourceRow.id)  # UUIDv7: the oldest first
            .limit(1)
        )
        return None if row is None else self._to_domain(row)

    async def add(self, source: Source, context: ChangeContext) -> Source:
        return await self._add(source, source.id, context)

    async def update(self, source: Source, context: ChangeContext) -> Source:
        return await self._update(source, source.id, context)

    async def archives(self, source_id: SourceId) -> Sequence[SourceArchive]:
        rows = await self._session.scalars(
            select(SourceArchiveRow)
            .where(SourceArchiveRow.source_id == source_id)
            .order_by(SourceArchiveRow.captured_at.nulls_last(), SourceArchiveRow.id)
        )
        return [mappers.source_archive_to_domain(row) for row in rows]

    async def add_archive(self, archive: SourceArchive) -> SourceArchive:
        self._session.add(mappers.source_archive_to_row(archive))
        await _flush(self._session)
        return archive


class SqlStatementRepository(_VersionedRepository[Statement, StatementRow]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(
            session,
            entity_type="statement",
            row_cls=StatementRow,
            to_domain=mappers.statement_to_domain,
            to_row=mappers.statement_to_row,
        )

    def _numbered(self, entity: Statement, number: int) -> Statement:
        return replace(entity, current_revision=number)

    def _check_base(self, entity: Statement, current: Statement) -> None:
        if entity.current_revision != current.current_revision:
            raise ConflictError(
                f"statement {entity.id} was changed meanwhile: revision "
                f"{current.current_revision} is stored, the update starts from "
                f"{entity.current_revision}"
            )

    async def get(self, statement_id: StatementId) -> Statement | None:
        return await self._get(statement_id)

    async def lock(self, statement_id: StatementId) -> Statement | None:
        row = await self._session.get(
            StatementRow, statement_id, with_for_update=True, populate_existing=True
        )
        return None if row is None else mappers.statement_to_domain(row)

    async def get_public(self, statement_id: StatementId) -> Statement | None:
        # A direct link also shows unverifiable content, with its label: ADR-0009 hides it from
        # default search and lists, not from its own page.
        return await self._one(StatementRow.id == statement_id, *PUBLIC_STATEMENT)

    async def hold_public(self, statement_id: StatementId) -> Statement | None:
        # FOR KEY SHARE: a decision's FOR UPDATE waits for this transaction; once a decision
        # committed, the row is read again and must still be public.
        row = await self._session.scalar(
            select(StatementRow)
            .where(StatementRow.id == statement_id, *PUBLIC_STATEMENT)
            .with_for_update(read=True, key_share=True, of=StatementRow)
            .execution_options(populate_existing=True)
        )
        return None if row is None else mappers.statement_to_domain(row)

    async def revisions(self, statement_id: StatementId) -> Sequence[Revision]:
        return await list_revisions(self._session, self._entity_type, statement_id)

    async def list_public_for_person(
        self, person_id: PersonId, *, include_unverifiable: bool = False, limit: int = 50
    ) -> Sequence[Statement]:
        query = select(StatementRow).where(StatementRow.person_id == person_id, *PUBLIC_STATEMENT)
        if not include_unverifiable:
            query = query.where(StatementRow.verification_level != VerificationLevel.UNVERIFIABLE)
        # Same order as the index ix_statement_person_id_spoken_at.
        query = query.order_by(
            StatementRow.spoken_at.desc().nulls_last(), StatementRow.id.desc()
        ).limit(max(1, min(limit, MAX_PAGE_SIZE)))
        rows = await self._session.scalars(query)
        return [mappers.statement_to_domain(row) for row in rows]

    async def list_public(self, *, after: StatementId | None, limit: int) -> Sequence[Statement]:
        query = select(StatementRow).where(*PUBLIC_STATEMENT)
        if after is not None:
            query = query.where(StatementRow.id > after)
        query = query.order_by(StatementRow.id).limit(max(1, min(limit, MAX_PAGE_SIZE)))
        rows = await self._session.scalars(query)
        return [mappers.statement_to_domain(row) for row in rows]

    async def find_in_source(
        self, source_id: SourceId, *, source_record_id: str | None, text_sha256: str
    ) -> Statement | None:
        # The same two keys as the partial unique indexes of the statement table.
        if source_record_id is not None:
            return await self._one(
                StatementRow.source_id == source_id,
                StatementRow.source_record_id == source_record_id,
            )
        return await self._one(
            StatementRow.source_id == source_id,
            StatementRow.source_record_id.is_(None),
            StatementRow.text_sha256 == text_sha256,
        )

    async def has_removed_text(self, person_id: PersonId, text_sha256: str) -> bool:
        found = await self._session.scalar(
            select(
                exists().where(
                    StatementRow.person_id == person_id,
                    StatementRow.text_sha256 == text_sha256,
                    StatementRow.visibility == Visibility.REMOVED_LEGAL,
                )
            )
        )
        return bool(found)

    async def created_by(self, contribution_id: ContributionId) -> Statement | None:
        row = await self._session.scalar(
            select(StatementRow).where(StatementRow.contribution_id == contribution_id)
        )
        return None if row is None else mappers.statement_to_domain(row)

    async def count_public_in_source(self, source_id: SourceId) -> int:
        counted = await self._session.scalar(
            select(func.count())
            .select_from(StatementRow)
            .where(StatementRow.source_id == source_id, *PUBLIC_STATEMENT)
        )
        return int(counted or 0)

    async def any_public_in_source(self, source_id: SourceId) -> bool:
        found = await self._session.scalar(
            select(
                exists().where(
                    StatementRow.source_id == source_id,
                    StatementRow.visibility == Visibility.PUBLIC,
                )
            )
        )
        return bool(found)

    async def in_sources_at(
        self, urls: Collection[str], *, external: tuple[SourceKind, str] | None = None
    ) -> Sequence[Statement]:
        same_source: ColumnElement[bool] = SourceRow.canonical_url.in_(list(urls))
        if external is not None:
            kind, external_id = external
            same_source = or_(
                same_source,
                and_(SourceRow.kind == kind, SourceRow.external_id == external_id),
            )
        rows = await self._session.scalars(
            select(StatementRow)
            .join(SourceRow, SourceRow.id == StatementRow.source_id)
            .where(same_source)
            .order_by(StatementRow.id)
        )
        return [mappers.statement_to_domain(row) for row in rows]

    async def public_in_sources(self, source_ids: Collection[SourceId]) -> Sequence[Statement]:
        rows = await self._session.scalars(
            select(StatementRow)
            .where(StatementRow.source_id.in_(list(source_ids)), *PUBLIC_STATEMENT)
            .order_by(StatementRow.id)
        )
        return [mappers.statement_to_domain(row) for row in rows]

    async def moderated_of(self, person_id: PersonId) -> Sequence[Statement]:
        rows = await self._session.scalars(
            select(StatementRow)
            .where(
                StatementRow.person_id == person_id,
                StatementRow.visibility.in_(
                    (Visibility.HIDDEN_MODERATED, Visibility.REMOVED_LEGAL)
                ),
            )
            .order_by(StatementRow.id)
        )
        return [mappers.statement_to_domain(row) for row in rows]

    async def of_batch(
        self, batch_id: ContributionId, *, lock: bool = False
    ) -> Sequence[Statement]:
        query = (
            select(StatementRow)
            .join(ContributionRow, ContributionRow.id == StatementRow.contribution_id)
            .where(ContributionRow.batch_id == batch_id)
            .order_by(StatementRow.id)
        )
        if lock:
            query = query.with_for_update(of=StatementRow).execution_options(populate_existing=True)
        rows = await self._session.scalars(query)
        return [mappers.statement_to_domain(row) for row in rows]

    async def last_reasons(
        self, statement_ids: Collection[StatementId]
    ) -> Mapping[StatementId, str]:
        if not statement_ids:
            return {}
        mine = and_(
            RevisionRow.entity_type == self._entity_type,
            RevisionRow.entity_id.in_(list(statement_ids)),
        )
        latest = (
            select(RevisionRow.entity_id, func.max(RevisionRow.revision).label("revision"))
            .where(mine)
            .group_by(RevisionRow.entity_id)
            .subquery()
        )
        rows = await self._session.execute(
            select(RevisionRow.entity_id, RevisionRow.reason)
            .join(
                latest,
                and_(
                    RevisionRow.entity_id == latest.c.entity_id,
                    RevisionRow.revision == latest.c.revision,
                ),
            )
            .where(mine)
        )
        return {StatementId(entity_id): reason for entity_id, reason in rows}

    async def written_by(
        self, contribution_ids: Collection[ContributionId]
    ) -> Mapping[ContributionId, StatementId]:
        rows = await self._session.execute(
            select(StatementRow.contribution_id, StatementRow.id).where(
                StatementRow.contribution_id.in_(list(contribution_ids))
            )
        )
        return {ContributionId(made_by): StatementId(found) for made_by, found in rows}

    async def add(self, statement: Statement, context: ChangeContext) -> Statement:
        return await self._add(statement, statement.id, context)

    async def update(self, statement: Statement, context: ChangeContext) -> Statement:
        stored = await self._update(statement, statement.id, context)
        # The other copies held by passages follow through the composite foreign key; the date
        # and the time span can be NULL, which a foreign key does not propagate: copied here.
        # Passages take the span of their statement until word-level timestamps exist (S05):
        # then each passage has its own span, and this copy must go.
        await self._session.execute(
            update(PassageRow)
            .where(
                PassageRow.statement_id == statement.id,
                or_(
                    PassageRow.spoken_at.is_distinct_from(stored.spoken_at),
                    PassageRow.start_ms.is_distinct_from(stored.start_ms),
                    PassageRow.end_ms.is_distinct_from(stored.end_ms),
                ),
            )
            .values(spoken_at=stored.spoken_at, start_ms=stored.start_ms, end_ms=stored.end_ms)
        )
        return stored


def _cut(passage: Passage) -> tuple[object, ...]:
    """What makes two passages the same, whatever their IDs and the rules that cut them."""
    return (
        passage.ordinal,
        passage.text,
        passage.language,
        passage.char_start,
        passage.char_end,
        passage.start_ms,
        passage.end_ms,
        passage.spoken_at,
    )


def _moved(passage: Passage) -> dict[str, object]:
    """The columns of a kept passage that a new cut may change (its text is the same)."""
    return {
        "id": passage.id,
        "ordinal": passage.ordinal,
        "language": passage.language,
        "char_start": passage.char_start,
        "char_end": passage.char_end,
        "start_ms": passage.start_ms,
        "end_ms": passage.end_ms,
        "spoken_at": passage.spoken_at,
        "prev_passage_id": passage.prev_passage_id,
        "next_passage_id": passage.next_passage_id,
        "segmenter_version": passage.segmenter_version,
    }


class SqlPassageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_statement(self, statement_id: StatementId) -> Sequence[Passage]:
        rows = await self._session.scalars(
            select(PassageRow)
            .where(PassageRow.statement_id == statement_id)
            .order_by(PassageRow.ordinal)
        )
        return [mappers.passage_to_domain(row) for row in rows]

    async def get_many(self, passage_ids: Sequence[PassageId]) -> Mapping[PassageId, Passage]:
        if not passage_ids:
            return {}
        rows = await self._session.scalars(
            select(PassageRow).where(
                PassageRow.id.in_(list(passage_ids)), PassageRow.visibility == Visibility.PUBLIC
            )
        )
        return {PassageId(row.id): mappers.passage_to_domain(row) for row in rows}

    async def cards(
        self, passage_ids: Sequence[PassageId], *, include_unverifiable: bool = False
    ) -> Mapping[PassageId, PassageCard]:
        if not passage_ids:
            return {}
        # The rules of the search itself (adapters/db/search.py): a passage hidden, found
        # unverifiable or of a person no longer active since the search is not shown.
        shown = (
            PassageRow.visibility == Visibility.PUBLIC
            if include_unverifiable
            else PassageRow.is_searchable
        )
        rows = await self._session.execute(
            select(
                PassageRow,
                StatementRow,
                SourceRow,
                PublisherRow.name,
                AppUserRow.handle,
                AppUserRow.kind,
                AppUserRow.public_profile,
                AppUserRow.deleted_at,
            )
            .join(StatementRow, StatementRow.id == PassageRow.statement_id)
            .join(SourceRow, SourceRow.id == StatementRow.source_id)
            .join(PersonRow, PersonRow.id == PassageRow.person_id)
            .outerjoin(PublisherRow, PublisherRow.id == SourceRow.publisher_id)
            .outerjoin(AppUserRow, AppUserRow.id == StatementRow.contributor_id)
            .where(
                PassageRow.id.in_(list(passage_ids)),
                shown,
                PersonRow.status == PersonStatus.ACTIVE,
            )
        )
        return {
            PassageId(passage.id): PassageCard(
                passage=mappers.passage_to_domain(passage),
                source_kind=source.kind,
                source_url=source.canonical_url,
                source_title=source.title,
                source_license=source.license,
                spoken=mappers.statement_to_domain(statement).spoken_display(),
                publisher=publisher,
                contributor=handle,
                contributor_profile=profile_shown(
                    kind, public_profile=bool(public), deleted=deleted_at is not None
                ),
            )
            for passage, statement, source, publisher, handle, kind, public, deleted_at in rows
        }

    async def replace_for_statement(
        self, statement_id: StatementId, passages: Sequence[Passage]
    ) -> bool:
        if any(passage.statement_id != statement_id for passage in passages):
            raise InvariantViolationError("every passage must belong to the statement it replaces")
        # The statement stays locked until the commit: an import cannot revise its text between
        # this check and the new passages (S06 review).
        text = await self._session.scalar(
            select(StatementRow.text).where(StatementRow.id == statement_id).with_for_update()
        )
        if text is None or any(text[p.char_start : p.char_end] != p.text for p in passages):
            raise ConflictError(
                f"the passages were not cut from the current text of statement {statement_id}"
            )
        stored = await self.list_for_statement(statement_id)
        if [_cut(passage) for passage in stored] == [_cut(passage) for passage in passages]:
            if [p.segmenter_version for p in stored] == [p.segmenter_version for p in passages]:
                return False
            # Same cut by newer rules: the passages keep their IDs, and what refers to them.
            await self._session.execute(
                update(PassageRow),
                [
                    {"id": old.id, "segmenter_version": new.segmenter_version}
                    for old, new in zip(stored, passages, strict=True)
                ],
            )
            return True
        # A new cut: a passage whose text is unchanged keeps its ID (R13), the others go.
        passages = carry_ids(stored, passages)
        kept = {passage.id for passage in stored} & {passage.id for passage in passages}
        await _write(
            self._session,
            delete(PassageRow).where(
                PassageRow.statement_id == statement_id, PassageRow.id.not_in(kept)
            ),
        )
        if kept:
            # A kept passage was judged with its neighbours, which may have changed (R13).
            await _write(
                self._session,
                delete(StanceJudgmentRow).where(StanceJudgmentRow.passage_id.in_(kept)),
            )
            # Out of the way of the new ordinals first: (statement_id, ordinal) is unique.
            await self._session.execute(
                update(PassageRow)
                .where(PassageRow.id.in_(kept))
                .values(ordinal=PassageRow.ordinal + len(stored) + len(passages))
            )
            await self._session.execute(
                update(PassageRow), [_moved(p) for p in passages if p.id in kept]
            )
        self._session.add_all(
            mappers.passage_to_row(passage) for passage in passages if passage.id not in kept
        )
        await _flush(self._session)
        return True

    async def context_of(
        self, statement: Statement, *, count: int
    ) -> tuple[Sequence[Passage], Sequence[Passage]]:
        if statement.start_ms is None:
            return (), ()
        neighbours = (
            select(PassageRow)
            .join(StatementRow, StatementRow.id == PassageRow.statement_id)
            .where(
                StatementRow.source_id == statement.source_id,
                StatementRow.start_ms.is_not(None),
                PassageRow.is_searchable,
                exists().where(
                    PersonRow.id == StatementRow.person_id, PersonRow.status == PersonStatus.ACTIVE
                ),
            )
        )
        # Source order: the time in the recording, then the ID for statements at the same time.
        place = tuple_(StatementRow.start_ms, StatementRow.id)
        here = tuple_(literal(statement.start_ms), literal(statement.id))
        before = await self._session.scalars(
            neighbours.where(place < here)
            .order_by(
                StatementRow.start_ms.desc(), StatementRow.id.desc(), PassageRow.ordinal.desc()
            )
            .limit(count)
        )
        after = await self._session.scalars(
            neighbours.where(place > here)
            .order_by(StatementRow.start_ms, StatementRow.id, PassageRow.ordinal)
            .limit(count)
        )
        return (
            [mappers.passage_to_domain(row) for row in reversed(list(before))],
            [mappers.passage_to_domain(row) for row in after],
        )

    async def adjacent_to(self, statement: Statement) -> tuple[Passage | None, Passage | None]:
        if statement.start_ms is None or statement.end_ms is None:
            return None, None
        before = await self._touching(
            statement, StatementRow.end_ms == statement.start_ms, PassageRow.ordinal.desc()
        )
        after = await self._touching(
            statement, StatementRow.start_ms == statement.end_ms, PassageRow.ordinal.asc()
        )
        return before, after

    async def _touching(
        self, statement: Statement, touches: ColumnElement[bool], edge: ColumnElement[int]
    ) -> Passage | None:
        """The edge passage of the one statement that touches ``statement``, if it may be read."""
        touching = list(
            await self._session.scalars(
                select(StatementRow.id)
                .where(StatementRow.source_id == statement.source_id, touches)
                .limit(2)
            )
        )
        if len(touching) != 1:  # none, or two at one place: no sure neighbour
            return None
        row = await self._session.scalar(
            select(PassageRow).where(PassageRow.statement_id == touching[0]).order_by(edge).limit(1)
        )
        if row is None or not row.is_searchable:
            return None
        active = await self._session.scalar(
            select(PersonRow.status == PersonStatus.ACTIVE).where(PersonRow.id == row.person_id)
        )
        return mappers.passage_to_domain(row) if active else None

    async def statements_to_segment(
        self, segmenter_version: str, *, after: StatementId | None, limit: int
    ) -> Sequence[StatementId]:
        current = exists().where(
            PassageRow.statement_id == StatementRow.id,
            PassageRow.segmenter_version == segmenter_version,
        )
        query = select(StatementRow.id).where(~current)
        if after is not None:
            query = query.where(StatementRow.id > after)
        query = query.order_by(StatementRow.id).limit(max(1, min(limit, MAX_PAGE_SIZE)))
        return [StatementId(row) for row in await self._session.scalars(query)]


class SqlSpeakerAttributionRepository(
    _VersionedRepository[SpeakerAttribution, SpeakerAttributionRow]
):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(
            session,
            entity_type="speaker_attribution",
            row_cls=SpeakerAttributionRow,
            to_domain=mappers.speaker_attribution_to_domain,
            to_row=mappers.speaker_attribution_to_row,
        )

    async def get(self, attribution_id: SpeakerAttributionId) -> SpeakerAttribution | None:
        return await self._get(attribution_id)

    async def add(
        self, attribution: SpeakerAttribution, context: ChangeContext
    ) -> SpeakerAttribution:
        return await self._add(attribution, attribution.id, context)

    async def update(
        self, attribution: SpeakerAttribution, context: ChangeContext
    ) -> SpeakerAttribution:
        return await self._update(attribution, attribution.id, context)


class SqlContributionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, contribution_id: ContributionId) -> Contribution | None:
        row = await self._session.get(ContributionRow, contribution_id)
        return None if row is None else mappers.contribution_to_domain(row)

    @staticmethod
    def _entries_of(
        contributor_id: UserId, status: ContributionStatus
    ) -> Select[ContributionRow, UUID, UUID]:
        """The items of an import bot in ``status``, with the statement each would publish (the
        one it created) or correct (its target): one statement each."""
        target = and_(
            ContributionRow.target_type == "statement", StatementRow.id == ContributionRow.target_id
        )
        created = and_(
            ContributionRow.target_id.is_(None),
            StatementRow.contribution_id == ContributionRow.id,
        )
        return (
            select(ContributionRow, StatementRow.id, StatementRow.source_id)
            .join(StatementRow, or_(target, created))
            .where(
                ContributionRow.contributor_id == contributor_id, ContributionRow.status == status
            )
        )

    async def held_entries(self, contributor_id: UserId) -> Sequence[HeldEntry]:
        rows = await self._session.execute(
            self._entries_of(contributor_id, ContributionStatus.AWAITING_REVIEW)
            .with_only_columns(ContributionRow.id, StatementRow.id, StatementRow.source_id)
            .order_by(ContributionRow.created_at, ContributionRow.id)
        )
        return [
            HeldEntry(ContributionId(item), StatementId(statement), SourceId(source))
            for item, statement, source in rows
        ]

    async def refused_entries(
        self, contributor_id: UserId, source_id: SourceId
    ) -> Sequence[tuple[StatementId, Contribution]]:
        rows = await self._session.execute(
            self._entries_of(contributor_id, ContributionStatus.REJECTED)
            .where(StatementRow.source_id == source_id)
            .order_by(ContributionRow.created_at, ContributionRow.id)
        )
        return [
            (StatementId(statement), mappers.contribution_to_domain(item))
            for item, statement, _ in rows
        ]

    async def current_for_statement(
        self, statement_id: StatementId, created_by: ContributionId
    ) -> Contribution | None:
        published_correction = and_(
            ContributionRow.kind == ContributionKind.CORRECT_STATEMENT,
            ContributionRow.target_type == "statement",
            ContributionRow.target_id == statement_id,
            ContributionRow.status == ContributionStatus.PUBLISHED,
        )
        row = await self._session.scalar(
            select(ContributionRow)
            .where(or_(ContributionRow.id == created_by, published_correction))
            .order_by(
                ContributionRow.decided_at.desc().nulls_last(),
                ContributionRow.created_at.desc(),
                ContributionRow.id.desc(),
            )
            .limit(1)
        )
        return None if row is None else mappers.contribution_to_domain(row)

    async def list_for_contributor(
        self, contributor_id: UserId, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        query = select(ContributionRow).where(
            ContributionRow.contributor_id == contributor_id,
            ContributionRow.batch_id.is_(None),  # the batch stands for them (S37)
        )
        if after is not None:
            query = query.where(
                tuple_(ContributionRow.created_at, ContributionRow.id)
                < tuple_(literal(after.created_at), literal(after.contribution_id))
            )
        # Read on ix_contribution_contributor_id_created_at (migration 0033), backwards.
        rows = await self._session.scalars(
            query.order_by(ContributionRow.created_at.desc(), ContributionRow.id.desc()).limit(
                max(1, min(limit, MAX_PAGE_SIZE))
            )
        )
        return [mappers.contribution_to_domain(row) for row in rows]

    async def get_for_contributor(
        self, contribution_id: ContributionId, contributor_id: UserId
    ) -> Contribution | None:
        return await self._of_contributor(contribution_id, contributor_id, lock=False)

    async def all_of_contributor(self, contributor_id: UserId) -> Sequence[Contribution]:
        # Read on ix_contribution_contributor_id_created_at (migration 0033).
        rows = await self._session.scalars(
            select(ContributionRow)
            .where(ContributionRow.contributor_id == contributor_id)
            .order_by(ContributionRow.created_at, ContributionRow.id)
        )
        return [mappers.contribution_to_domain(row) for row in rows]

    async def lock_waiting(self, contributor_id: UserId) -> Sequence[Contribution]:
        rows = await self._session.scalars(
            select(ContributionRow)
            .where(
                ContributionRow.contributor_id == contributor_id,
                ContributionRow.status.in_(
                    (ContributionStatus.SUBMITTED, ContributionStatus.AWAITING_REVIEW)
                ),
            )
            .order_by(ContributionRow.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return [mappers.contribution_to_domain(row) for row in rows]

    async def recent(
        self, contributor_id: UserId, *, since: datetime
    ) -> tuple[int, datetime | None]:
        return await self._recent(contributor_id, *_ONE_BY_ONE, since=since)

    async def recent_batches(
        self, contributor_id: UserId, *, since: datetime
    ) -> tuple[int, datetime | None]:
        return await self._recent(
            contributor_id, ContributionRow.kind == ContributionKind.IMPORT_BATCH, since=since
        )

    async def _recent(
        self, contributor_id: UserId, *where: ColumnElement[bool], since: datetime
    ) -> tuple[int, datetime | None]:
        row = (
            await self._session.execute(
                select(func.count(), func.min(ContributionRow.created_at)).where(
                    ContributionRow.contributor_id == contributor_id,
                    ContributionRow.created_at >= since,
                    *where,
                )
            )
        ).one()
        return int(row[0]), row[1]

    async def lock_for_contributor(
        self, contribution_id: ContributionId, contributor_id: UserId
    ) -> Contribution | None:
        return await self._of_contributor(contribution_id, contributor_id, lock=True)

    async def _of_contributor(
        self, contribution_id: ContributionId, contributor_id: UserId, *, lock: bool
    ) -> Contribution | None:
        query = select(ContributionRow).where(
            ContributionRow.id == contribution_id,
            ContributionRow.contributor_id == contributor_id,
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        row = await self._session.scalar(query)
        return None if row is None else mappers.contribution_to_domain(row)

    async def next_to_check(
        self, *, now: datetime, policy: RetryPolicy, skip: Collection[ContributionId] = ()
    ) -> Contribution | None:
        step = PipelineStepRow
        # verification_queue.due_at, in SQL. The contributions that wait are found by their
        # status (ix_contribution_status); their order is computed from their steps, which no
        # index serves: they are sorted.
        pause = case(
            *(
                (step.attempts == attempts, literal(policy.pause_after(attempts)))
                for attempts in range(1, len(policy.backoff_s))
            ),
            else_=literal(policy.pause_after(len(policy.backoff_s))),
        )
        due = case(
            (step.id.is_(None), ContributionRow.created_at),
            (step.status == PipelineStepStatus.RUNNING, step.updated_at + literal(policy.lease)),
            (step.status == PipelineStepStatus.FAILED, step.updated_at + pause),
            else_=None,
        )
        query = (
            select(ContributionRow)
            .join(AppUserRow, AppUserRow.id == ContributionRow.contributor_id)
            .outerjoin(
                step,
                and_(
                    step.entity_type == CONTRIBUTION_ENTITY,
                    step.entity_id == ContributionRow.id,
                    step.step == VERIFY_STEP,
                ),
            )
            .where(
                ContributionRow.status == ContributionStatus.SUBMITTED,
                ContributionRow.kind == ContributionKind.ADD_STATEMENT,
                AppUserRow.deleted_at.is_(None),
                due <= now,
            )
            .order_by(due, ContributionRow.created_at, ContributionRow.id)
            .limit(1)
        )
        if skip:
            query = query.where(ContributionRow.id.not_in(list(skip)))
        row = await self._session.scalar(query)
        return None if row is None else mappers.contribution_to_domain(row)

    def _batches_for_review(self) -> ColumnElement[bool]:
        appealed = exists(
            select(AppealRow.id).where(
                AppealRow.contribution_id == ContributionRow.id,
                AppealRow.status == AppealStatus.OPEN,
            )
        )
        return and_(
            ContributionRow.kind == ContributionKind.IMPORT_BATCH,
            or_(
                ContributionRow.status == ContributionStatus.AWAITING_REVIEW,
                and_(ContributionRow.status == ContributionStatus.HIDDEN_MODERATED, appealed),
            ),
        )

    async def batches_for_review(
        self, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        query = select(ContributionRow).where(self._batches_for_review())
        if after is not None:
            query = query.where(
                tuple_(ContributionRow.created_at, ContributionRow.id)
                > tuple_(literal(after.created_at), literal(after.contribution_id))
            )
        rows = await self._session.scalars(
            query.order_by(ContributionRow.created_at, ContributionRow.id).limit(
                max(1, min(limit, MAX_PAGE_SIZE))
            )
        )
        return [mappers.contribution_to_domain(row) for row in rows]

    async def count_batches_for_review(self) -> int:
        counted = await self._session.scalar(
            select(func.count()).select_from(ContributionRow).where(self._batches_for_review())
        )
        return int(counted or 0)

    async def batch_history(
        self, contributor_id: UserId, *, since: datetime
    ) -> Sequence[tuple[ContributionId, datetime, ContributionStatus]]:
        rows = await self._session.execute(
            select(ContributionRow.id, ContributionRow.created_at, ContributionRow.status)
            .where(
                ContributionRow.contributor_id == contributor_id,
                ContributionRow.kind == ContributionKind.IMPORT_BATCH,
                ContributionRow.created_at >= since,
            )
            .order_by(ContributionRow.created_at.desc(), ContributionRow.id.desc())
        )
        return [
            (ContributionId(id_), created_at, ContributionStatus(status))
            for id_, created_at, status in rows
        ]

    async def batches_to_sample(self) -> Sequence[tuple[ContributionId, UserId]]:
        rows = await self._session.execute(
            select(ContributionRow.id, ContributionRow.contributor_id)
            .join(AppUserRow, AppUserRow.id == ContributionRow.contributor_id)
            .where(
                ContributionRow.status == ContributionStatus.SUBMITTED,
                ContributionRow.kind == ContributionKind.IMPORT_BATCH,
                AppUserRow.deleted_at.is_(None),
            )
            .order_by(ContributionRow.created_at, ContributionRow.id)
        )
        return [(ContributionId(id_), UserId(user)) for id_, user in rows.all()]

    async def held_for_review(
        self, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        return await self._of_persons(
            ContributionKind.ADD_STATEMENT, ContributionStatus.AWAITING_REVIEW, after, limit
        )

    async def proposed_persons(
        self, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        return await self._of_persons(
            ContributionKind.ADD_PERSON, ContributionStatus.SUBMITTED, after, limit
        )

    async def _of_persons(
        self,
        kind: ContributionKind,
        status: ContributionStatus,
        after: ContributionCursor | None,
        limit: int,
    ) -> Sequence[Contribution]:
        """A page of the contributions of ``kind`` in ``status`` by persons' accounts, oldest
        first, from just after ``after``."""
        query = (
            select(ContributionRow)
            .join(AppUserRow, AppUserRow.id == ContributionRow.contributor_id)
            .where(
                ContributionRow.kind == kind,
                ContributionRow.status == status,
                AppUserRow.kind == UserKind.HUMAN,
            )
        )
        if after is not None:
            query = query.where(
                tuple_(ContributionRow.created_at, ContributionRow.id)
                > tuple_(literal(after.created_at), literal(after.contribution_id))
            )
        rows = await self._session.scalars(
            query.order_by(ContributionRow.created_at, ContributionRow.id).limit(
                max(1, min(limit, MAX_PAGE_SIZE))
            )
        )
        return [mappers.contribution_to_domain(row) for row in rows]

    async def count_held(self) -> int:
        return await self._count_of_persons(
            ContributionKind.ADD_STATEMENT, ContributionStatus.AWAITING_REVIEW
        )

    async def count_proposed_persons(self) -> int:
        return await self._count_of_persons(
            ContributionKind.ADD_PERSON, ContributionStatus.SUBMITTED
        )

    async def _count_of_persons(self, kind: ContributionKind, status: ContributionStatus) -> int:
        """How many contributions of ``kind`` in ``status`` persons' accounts sent: what
        ``_of_persons`` pages through."""
        counted = await self._session.scalar(
            select(func.count())
            .select_from(ContributionRow)
            .join(AppUserRow, AppUserRow.id == ContributionRow.contributor_id)
            .where(
                ContributionRow.kind == kind,
                ContributionRow.status == status,
                AppUserRow.kind == UserKind.HUMAN,
            )
        )
        return int(counted or 0)

    @staticmethod
    def _imports_for_review() -> ColumnElement[bool]:
        bots = select(AppUserRow.id).where(AppUserRow.kind == UserKind.BOT)
        return and_(
            ContributionRow.status == ContributionStatus.AWAITING_REVIEW,
            ContributionRow.contributor_id.in_(bots),
        )

    async def imports_for_review(
        self, *, after: ContributionCursor | None, limit: int
    ) -> Sequence[Contribution]:
        query = select(ContributionRow).where(self._imports_for_review())
        if after is not None:
            query = query.where(
                tuple_(ContributionRow.created_at, ContributionRow.id)
                > tuple_(literal(after.created_at), literal(after.contribution_id))
            )
        rows = await self._session.scalars(
            query.order_by(ContributionRow.created_at, ContributionRow.id).limit(
                max(1, min(limit, MAX_PAGE_SIZE))
            )
        )
        return [mappers.contribution_to_domain(row) for row in rows]

    async def held_imports(self) -> int:
        counted = await self._session.scalar(
            select(func.count()).select_from(ContributionRow).where(self._imports_for_review())
        )
        return int(counted or 0)

    async def record_of(self, contributor: AppUser) -> ContributorRecord:
        # Its proposals sent one by one: neither its batches nor what they published (S37).
        mine = and_(ContributionRow.contributor_id == contributor.id, *_ONE_BY_ONE)
        published_new = (
            select(func.count(func.distinct(StatementRow.contribution_id)))
            .join(ContributionRow, ContributionRow.id == StatementRow.contribution_id)
            .where(mine, ContributionRow.kind == ContributionKind.ADD_STATEMENT)
            .scalar_subquery()
        )
        moderated = (
            select(func.count())
            .select_from(StatementRow)
            .where(
                StatementRow.contributor_id == contributor.id,
                StatementRow.visibility.in_(_MODERATED),
                ~select(ContributionRow.id)
                .where(
                    ContributionRow.id == StatementRow.contribution_id,
                    ContributionRow.batch_id.is_not(None),
                )
                .exists(),
            )
            .scalar_subquery()
        )
        contradicted = (
            select(func.max(VerificationCheckRow.created_at))
            .join(ContributionRow, ContributionRow.id == VerificationCheckRow.contribution_id)
            .where(
                mine,
                VerificationCheckRow.kind.in_(_CONTRADICTING),
                VerificationCheckRow.result == CheckResult.FAIL,
            )
            .scalar_subquery()
        )
        # A refusal an appeal reopened still counts, from its decision, until it is answered
        # (S25c): reversed, it no longer does; upheld, it counts from the first decision again.
        appealed = (
            select(AppealRow.id)
            .join(ModerationActionRow, ModerationActionRow.id == AppealRow.decision_id)
            .where(
                AppealRow.contribution_id == ContributionRow.id,
                AppealRow.status == AppealStatus.OPEN,
                ModerationActionRow.target_type == DecisionTarget.CONTRIBUTION,
            )
            .exists()
        )
        refused = (
            select(func.max(ContributionRow.decided_at))
            .where(
                mine,
                or_(
                    ContributionRow.status.in_(
                        (ContributionStatus.AUTO_REJECTED, ContributionStatus.REJECTED)
                    ),
                    appealed,
                ),
            )
            .scalar_subquery()
        )
        row = (
            await self._session.execute(select(published_new, moderated, contradicted, refused))
        ).one()
        return ContributorRecord(
            kind=contributor.kind,
            created_at=contributor.created_at,
            published_new=int(row[0]),
            moderated_statements=int(row[1]),
            last_contradiction_at=row[2],
            last_refusal_at=row[3],
        )

    async def count_children(
        self, batch_ids: Collection[ContributionId]
    ) -> Mapping[ContributionId, int]:
        if not batch_ids:
            return {}
        # Read on ix_contribution_batch_id (migration 0040).
        rows = await self._session.execute(
            select(ContributionRow.batch_id, func.count())
            .where(ContributionRow.batch_id.in_(batch_ids))
            .group_by(ContributionRow.batch_id)
        )
        return {
            ContributionId(batch_id): int(count) for batch_id, count in rows if batch_id is not None
        }

    async def add(self, contribution: Contribution) -> Contribution:
        self._session.add(mappers.contribution_to_row(contribution))
        await _flush(self._session)
        return contribution

    async def set_status(self, contribution: Contribution) -> Contribution:
        # The application role may change these columns only (migration 0033).
        written = await self._session.scalar(
            update(ContributionRow)
            .where(ContributionRow.id == contribution.id)
            .values(
                status=contribution.status,
                decided_at=contribution.decided_at,
                decision_reason=contribution.decision_reason,
            )
            .returning(ContributionRow.id)
            .execution_options(synchronize_session="fetch")
        )
        if written is None:
            raise NotFoundError(f"contribution {contribution.id} does not exist")
        return contribution


class SqlVerificationCheckRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, check: VerificationCheck) -> VerificationCheck:
        self._session.add(mappers.verification_check_to_row(check))
        await _flush(self._session)
        return check

    async def of_contributions(
        self, contribution_ids: Collection[ContributionId]
    ) -> Sequence[VerificationCheck]:
        rows = await self._session.scalars(
            select(VerificationCheckRow)
            .where(VerificationCheckRow.contribution_id.in_(list(contribution_ids)))
            .order_by(VerificationCheckRow.created_at, VerificationCheckRow.id)
        )
        return [mappers.verification_check_to_domain(row) for row in rows]

    async def contradicted_words(
        self, wikidata_qids: Collection[str]
    ) -> Sequence[ContradictedWords]:
        if not wikidata_qids:
            return []
        rows = await self._session.execute(
            _CONTRADICTED_WORDS,
            {
                "qids": sorted(wikidata_qids),
                "kinds": [CheckKind.TEXT_MATCH.value, CheckKind.SPEAKER_IDENTITY.value],
                "fail": CheckResult.FAIL.value,
                "alone": ContributionKind.ADD_STATEMENT.value,
                "batch": ContributionKind.IMPORT_BATCH.value,
            },
        )
        return [ContradictedWords(row.qid, row.url, row.words) for row in rows]


# A proposal's payload is its entry; a batch's holds its entries, each with its line, which the
# check of a sampled line names in its details.
_CONTRADICTED_WORDS = text(
    """
    SELECT c.payload #>> '{person,wikidata_qid}' AS qid,
           c.payload #>> '{source,url}' AS url,
           c.payload ->> 'text' AS words
    FROM verification_check k JOIN contribution c ON c.id = k.contribution_id
    WHERE c.kind = :alone AND k.kind = ANY(:kinds) AND k.result = :fail
      AND c.payload #>> '{person,wikidata_qid}' = ANY(:qids)
    UNION ALL
    SELECT e #>> '{entry,person,wikidata_qid}', e #>> '{entry,source,url}', e #>> '{entry,text}'
    FROM verification_check k JOIN contribution c ON c.id = k.contribution_id
    CROSS JOIN LATERAL jsonb_array_elements(c.payload -> 'entries') AS e
    WHERE c.kind = :batch AND k.kind = ANY(:kinds) AND k.result = :fail
      AND e ->> 'line' = k.details ->> 'line'
      AND e #>> '{entry,person,wikidata_qid}' = ANY(:qids)
    """
)


class SqlPipelineStepRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, entity_type: str, entity_id: UUID, step: str) -> PipelineStep | None:
        row = await self._session.scalar(
            select(PipelineStepRow)
            .where(
                PipelineStepRow.entity_type == entity_type,
                PipelineStepRow.entity_id == entity_id,
                PipelineStepRow.step == step,
            )
            .execution_options(populate_existing=True)
        )
        return None if row is None else mappers.pipeline_step_to_domain(row)

    async def save(self, step: PipelineStep) -> PipelineStep:
        changed = {
            "status": step.status,
            "attempts": step.attempts,
            "last_error": step.last_error,
            "updated_at": step.updated_at,
        }
        await _write(
            self._session,
            pg_insert(PipelineStepRow)
            .values(
                id=step.id,
                entity_type=step.entity_type,
                entity_id=step.entity_id,
                step=step.step,
                **changed,
            )
            .on_conflict_do_update(
                index_elements=["entity_type", "entity_id", "step"], set_=changed
            ),
        )
        return step

    async def attempts(
        self, entity_type: str, entity_ids: Collection[UUID], step: str
    ) -> Mapping[UUID, int]:
        rows = await self._session.execute(
            select(PipelineStepRow.entity_id, PipelineStepRow.attempts).where(
                PipelineStepRow.entity_type == entity_type,
                PipelineStepRow.entity_id.in_(list(entity_ids)),
                PipelineStepRow.step == step,
            )
        )
        return {row.entity_id: row.attempts for row in rows}


class SqlContributionEvidenceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, contribution_id: ContributionId) -> ContributionEvidence | None:
        row = await self._session.get(ContributionEvidenceRow, contribution_id)
        return None if row is None else mappers.contribution_evidence_to_domain(row)

    async def add(self, evidence: ContributionEvidence) -> ContributionEvidence:
        self._session.add(mappers.contribution_evidence_to_row(evidence))
        await _flush(self._session)
        return evidence


class SqlBatchSampleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, batch_id: ContributionId) -> BatchSample | None:
        row = await self._session.get(BatchSampleRow, batch_id)
        return None if row is None else mappers.batch_sample_to_domain(row)

    async def add(self, sample: BatchSample) -> BatchSample:
        self._session.add(mappers.batch_sample_to_row(sample))
        await _flush(self._session)
        return sample


# The seed of the decisions' advisory locks: apart from the searches' (0), the forms' (1, 2) and
# the accounts' (3, 4) on the same hash.
_DECISION_LOCK_SEED = 5
_HOLD = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, CAST(:seed AS bigint)))")
_HOLD_SHARED = text(
    "SELECT pg_advisory_xact_lock_shared(hashtextextended(:key, CAST(:seed AS bigint)))"
)


class SqlAdvisoryLocks:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def hold(self, keys: Sequence[str]) -> None:
        for key in keys:
            await self._session.execute(_HOLD, {"key": key, "seed": _DECISION_LOCK_SEED})

    async def hold_shared(self, keys: Sequence[str]) -> None:
        for key in keys:
            await self._session.execute(_HOLD_SHARED, {"key": key, "seed": _DECISION_LOCK_SEED})


class SqlUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: UserId) -> AppUser | None:
        row = await self._session.get(AppUserRow, user_id)
        return None if row is None else mappers.app_user_to_domain(row)

    async def get_by_handle(self, handle: str) -> AppUser | None:
        row = await self._session.scalar(select(AppUserRow).where(AppUserRow.handle == handle))
        return None if row is None else mappers.app_user_to_domain(row)

    async def add(self, user: AppUser) -> AppUser:
        self._session.add(mappers.app_user_to_row(user))
        await _flush(self._session)
        return user

    async def add_with_address(
        self, user: AppUser, *, email_hash: str, email_encrypted: bytes
    ) -> AppUser:
        row = mappers.app_user_to_row(user)
        row.email_hash = email_hash
        row.email_encrypted = email_encrypted
        self._session.add(row)
        await _flush(self._session)
        return user

    async def set_address(
        self, user_id: UserId, *, email_hash: str, email_encrypted: bytes
    ) -> None:
        await _write(
            self._session,
            update(AppUserRow)
            .where(AppUserRow.id == user_id)
            .values(email_hash=email_hash, email_encrypted=email_encrypted),
        )

    async def get_by_email_hash(self, email_hash: str) -> AppUser | None:
        row = await self._session.scalar(
            select(AppUserRow).where(
                AppUserRow.email_hash == email_hash, AppUserRow.deleted_at.is_(None)
            )
        )
        return None if row is None else mappers.app_user_to_domain(row)

    async def address_of(self, user_id: UserId) -> bytes | None:
        stored = await self._session.scalar(
            select(AppUserRow.email_encrypted).where(AppUserRow.id == user_id)
        )
        return None if stored is None else bytes(stored)

    async def email_hash_of(self, user_id: UserId) -> str | None:
        found: str | None = await self._session.scalar(
            select(AppUserRow.email_hash).where(AppUserRow.id == user_id)
        )
        return found

    async def lock(self, user_id: UserId) -> AppUser | None:
        row = await self._session.get(
            AppUserRow, user_id, with_for_update=True, populate_existing=True
        )
        return None if row is None else mappers.app_user_to_domain(row)

    async def hold(self, user_id: UserId) -> AppUser | None:
        # FOR NO KEY UPDATE: waits for a deletion (FOR UPDATE) and for another change of the
        # account's contributions; never for an insert that points at the account (KEY SHARE).
        row = await self._session.get(
            AppUserRow, user_id, with_for_update={"key_share": True}, populate_existing=True
        )
        return None if row is None else mappers.app_user_to_domain(row)

    async def set_public_profile(self, user_id: UserId, *, public: bool) -> None:
        await _write(
            self._session,
            update(AppUserRow).where(AppUserRow.id == user_id).values(public_profile=public),
        )

    async def set_roles(self, user_id: UserId, roles: Sequence[str]) -> None:
        await _write(
            self._session,
            update(AppUserRow).where(AppUserRow.id == user_id).values(roles=list(roles)),
        )

    async def anonymize(self, user: AppUser) -> None:
        await _write(
            self._session,
            update(AppUserRow)
            .where(AppUserRow.id == user.id, AppUserRow.deleted_at.is_(None))
            .values(
                handle=user.handle,
                public_profile=user.public_profile,
                deleted_at=user.deleted_at,
                email_hash=None,
                email_encrypted=None,
            )
            .execution_options(synchronize_session="fetch"),
        )

    async def encrypted_addresses(self, *, lock: bool) -> Sequence[tuple[UUID, bytes]]:
        query = (
            select(AppUserRow.id, AppUserRow.email_encrypted)
            .where(AppUserRow.email_encrypted.is_not(None))
            .order_by(AppUserRow.id)
        )
        # FOR NO KEY UPDATE: the address is rewritten, never the keys a session or an
        # acceptance points at; those may still be written meanwhile (no deadlock with an
        # opening that holds its link).
        rows = await self._session.execute(query.with_for_update(key_share=True) if lock else query)
        return [(found, bytes(stored)) for found, stored in rows if stored is not None]

    async def set_encrypted_address(self, row_id: UUID, stored: bytes) -> None:
        await self._session.execute(
            update(AppUserRow).where(AppUserRow.id == row_id).values(email_encrypted=stored)
        )


class SqlAuditLog:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self,
        action: str,
        *,
        actor_id: UserId | None = None,
        target_type: str | None = None,
        target_id: UUID | None = None,
        details: Mapping[str, object] | None = None,
    ) -> None:
        self._session.add(
            AuditEventRow(
                actor_id=actor_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=dict(details or {}),
            )
        )
        await _flush(self._session)

    async def happened(self, action: str, *, details: Mapping[str, object]) -> bool:
        found = await self._session.scalar(
            select(AuditEventRow.id)
            .where(AuditEventRow.action == action, AuditEventRow.details.contains(dict(details)))
            .limit(1)
        )
        return found is not None

    async def of_actor(self, actor_id: UserId) -> Sequence[AuditEntry]:
        rows = await self._session.scalars(
            select(AuditEventRow)
            .where(AuditEventRow.actor_id == actor_id)
            .order_by(AuditEventRow.created_at, AuditEventRow.id)
        )
        return [
            AuditEntry(
                action=row.action,
                created_at=row.created_at,
                target_type=row.target_type,
                target_id=row.target_id,
                details=row.details,
            )
            for row in rows
        ]
