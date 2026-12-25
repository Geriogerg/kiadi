# SPDX-License-Identifier: AGPL-3.0-or-later
"""The profile of a person read from PostgreSQL (roadmap S14)."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db import mappers
from paroles.adapters.db.models import (
    AppUserRow,
    PassageRow,
    PassageTopicRow,
    PersonRow,
    PublisherRow,
    SourceRow,
    StatementRow,
    TopicRow,
)
from paroles.adapters.db.repositories import PUBLIC_STATEMENT
from paroles.domain.entities import profile_shown
from paroles.domain.enums import (
    DatePrecision,
    PersonStatus,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import PersonId, UserId
from paroles.domain.profile import (
    ContributedStatement,
    ContributorCounts,
    Coverage,
    CoveredPerson,
    Excerpt,
    SpokenDate,
    TimelineCursor,
    TimelineEntry,
    TimelineFilters,
    TopicCount,
    TopicRef,
    by_label,
    excerpt_of,
)

# What a default list shows of a person (principle 4): the same rule as `passage.is_searchable`.
_LISTED = (*PUBLIC_STATEMENT, StatementRow.verification_level != VerificationLevel.UNVERIFIABLE)
# What moderation hid or removed: counted on a contributor's profile, never shown (S24).
_MODERATED = (Visibility.HIDDEN_MODERATED, Visibility.REMOVED_LEGAL)


def _carries(slug: str) -> Any:
    """A searchable passage of the statement carries the theme."""
    return exists().where(
        PassageRow.statement_id == StatementRow.id,
        PassageRow.is_searchable,
        PassageTopicRow.passage_id == PassageRow.id,
        PassageTopicRow.topic_id
        == select(TopicRow.id).where(TopicRow.slug == slug).scalar_subquery(),
    )


def timeline_query(
    person_id: PersonId, filters: TimelineFilters, *, after: TimelineCursor | None, limit: int
) -> Select[
    StatementRow, SourceRow, str | None, str | None, UserKind | None, bool | None, datetime | None
]:
    """The statements of one page, in the order of ``ix_statement_person_id_spoken_at``."""
    query = (
        select(
            StatementRow,
            SourceRow,
            PublisherRow.name,
            AppUserRow.handle,
            AppUserRow.kind,
            AppUserRow.public_profile,
            AppUserRow.deleted_at,
        )
        .join(SourceRow, SourceRow.id == StatementRow.source_id)
        .outerjoin(PublisherRow, PublisherRow.id == SourceRow.publisher_id)
        .outerjoin(AppUserRow, AppUserRow.id == StatementRow.contributor_id)
        .where(StatementRow.person_id == person_id, *_LISTED)
    )
    if filters.topic is not None:
        query = query.where(_carries(filters.topic))
    # A comparison leaves out the statements without a date.
    if filters.since is not None:
        query = query.where(StatementRow.spoken_at >= datetime.combine(filters.since, time(), UTC))
    if filters.until is not None:
        day_after = datetime.combine(filters.until + timedelta(days=1), time(), UTC)
        query = query.where(StatementRow.spoken_at < day_after)
    if filters.source_kind is not None:
        query = query.where(SourceRow.kind == filters.source_kind)
    if after is not None:
        query = query.where(_after(after))
    return query.order_by(StatementRow.spoken_at.desc().nulls_last(), StatementRow.id.desc()).limit(
        limit
    )


def _after(after: TimelineCursor) -> ColumnElement[bool]:
    """The statements after the cursor, in the order of a timeline: newest first, the undated
    ones last."""
    if after.spoken_at is None:
        return and_(StatementRow.spoken_at.is_(None), StatementRow.id < after.statement_id)
    return or_(
        StatementRow.spoken_at < after.spoken_at,
        and_(
            StatementRow.spoken_at == after.spoken_at,
            StatementRow.id < after.statement_id,
        ),
        StatementRow.spoken_at.is_(None),
    )


def spoken_bound_query(
    person_id: PersonId, *, last: bool
) -> Select[datetime | None, DatePrecision | None]:
    """The newest (``last``) or the oldest dated statement a default list shows of a person."""
    # The order of `ix_statement_person_id_spoken_at`, read forwards or backwards: no sort.
    order = (
        (StatementRow.spoken_at.desc().nulls_last(), StatementRow.id.desc())
        if last
        else (StatementRow.spoken_at.asc().nulls_first(), StatementRow.id.asc())
    )
    return (
        select(StatementRow.spoken_at, StatementRow.spoken_at_precision)
        .where(StatementRow.person_id == person_id, *_LISTED, StatementRow.spoken_at.is_not(None))
        .order_by(*order)
        .limit(1)
    )


def covered_query(limit: int) -> Select[PersonRow, int, int]:
    """The persons with a listed statement, how many each has, and how many persons in all."""
    counts = (
        select(StatementRow.person_id, func.count().label("statements"))
        .where(*_LISTED)
        .group_by(StatementRow.person_id)
        .subquery()
    )
    return (
        select(PersonRow, counts.c.statements, func.count().over())
        .join(counts, counts.c.person_id == PersonRow.id)
        .order_by(
            counts.c.statements.desc(),
            func.unaccent(func.lower(PersonRow.display_name)),
            PersonRow.id,
        )
        .limit(limit)
    )


class SqlProfileReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def coverage(self, person_id: PersonId) -> Coverage:
        listed = (StatementRow.person_id == person_id, *_LISTED)
        statements = await self._session.scalar(select(func.count()).where(*listed))
        passages = await self._session.scalar(
            select(func.count()).where(PassageRow.person_id == person_id, PassageRow.is_searchable)
        )
        return Coverage(
            statements=statements or 0,
            passages=passages or 0,
            first=await self._spoken(spoken_bound_query(person_id, last=False)),
            last=await self._spoken(spoken_bound_query(person_id, last=True)),
        )

    async def _spoken(
        self, ordered: Select[datetime | None, DatePrecision | None]
    ) -> SpokenDate | None:
        row = (await self._session.execute(ordered)).first()
        if row is None or row[0] is None or row[1] is None:
            return None
        return SpokenDate(row[0], row[1])

    async def covered(self, *, limit: int) -> tuple[Sequence[CoveredPerson], int]:
        rows = (await self._session.execute(covered_query(limit))).all()
        persons = [
            CoveredPerson(mappers.person_to_domain(row), statements) for row, statements, _ in rows
        ]
        return persons, rows[0][2] if rows else 0

    async def topic_counts(self, person_id: PersonId) -> Sequence[TopicCount]:
        rows = await self._session.execute(
            select(TopicRow.slug, TopicRow.label_fr, TopicRow.definition_fr, func.count())
            .join(PassageTopicRow, PassageTopicRow.topic_id == TopicRow.id)
            .join(PassageRow, PassageRow.id == PassageTopicRow.passage_id)
            .where(PassageRow.person_id == person_id, PassageRow.is_searchable)
            .group_by(TopicRow.id)
        )
        return [
            TopicCount(slug=slug, label=label, definition=definition, passages=count)
            for slug, label, definition, count in rows
        ]

    async def has_topic(self, slug: str) -> bool:
        found = await self._session.scalar(select(TopicRow.id).where(TopicRow.slug == slug))
        return found is not None

    async def timeline(
        self,
        person_id: PersonId,
        filters: TimelineFilters,
        *,
        after: TimelineCursor | None,
        limit: int,
    ) -> Sequence[TimelineEntry]:
        rows = (
            await self._session.execute(
                timeline_query(person_id, filters, after=after, limit=limit)
            )
        ).all()
        if not rows:
            return []
        labelled = await self._session.execute(
            select(
                PassageRow.statement_id,
                PassageRow.char_start,
                PassageRow.char_end,
                TopicRow.slug,
                TopicRow.label_fr,
            )
            .join(PassageTopicRow, PassageTopicRow.passage_id == PassageRow.id)
            .join(TopicRow, TopicRow.id == PassageTopicRow.topic_id)
            .where(
                PassageRow.statement_id.in_([row[0].id for row in rows]), PassageRow.is_searchable
            )
            .order_by(PassageRow.statement_id, PassageRow.ordinal)
        )
        topics: dict[UUID, dict[str, TopicRef]] = defaultdict(dict)
        # The first passage of each statement that carries the theme asked for.
        carrying: dict[UUID, tuple[int | None, int | None]] = {}
        for statement_id, char_start, char_end, slug, label in labelled:
            topics[statement_id][slug] = TopicRef(slug, label)
            if slug == filters.topic:
                carrying.setdefault(statement_id, (char_start, char_end))
        return [
            TimelineEntry(
                statement=mappers.statement_to_domain(statement),
                source=mappers.source_to_domain(source),
                excerpt=_excerpt(statement.text, carrying.get(statement.id)),
                publisher=publisher,
                contributor=handle,
                contributor_profile=profile_shown(
                    kind, public_profile=bool(public), deleted=deleted_at is not None
                ),
                topics=by_label(list(topics[statement.id].values())),
            )
            for statement, source, publisher, handle, kind, public, deleted_at in rows
        ]

    async def contributor_counts(self, contributor_id: UserId) -> ContributorCounts:
        brought = StatementRow.contributor_id == contributor_id
        published = await self._session.scalar(select(func.count()).where(brought, *_LISTED))
        moderated = await self._session.scalar(
            select(func.count()).where(brought, StatementRow.visibility.in_(_MODERATED))
        )
        return ContributorCounts(published=published or 0, moderated=moderated or 0)

    async def contributed(
        self, contributor_id: UserId, *, after: TimelineCursor | None, limit: int
    ) -> Sequence[ContributedStatement]:
        query = (
            select(StatementRow, SourceRow, PublisherRow.name, PersonRow.display_name)
            .join(SourceRow, SourceRow.id == StatementRow.source_id)
            .join(PersonRow, PersonRow.id == StatementRow.person_id)
            .outerjoin(PublisherRow, PublisherRow.id == SourceRow.publisher_id)
            # _LISTED, with the person joined: its EXISTS would find no table of its own.
            .where(
                StatementRow.contributor_id == contributor_id,
                StatementRow.visibility == Visibility.PUBLIC,
                PersonRow.status == PersonStatus.ACTIVE,
                StatementRow.verification_level != VerificationLevel.UNVERIFIABLE,
            )
        )
        if after is not None:
            query = query.where(_after(after))
        rows = await self._session.execute(
            query.order_by(
                StatementRow.spoken_at.desc().nulls_last(), StatementRow.id.desc()
            ).limit(limit)
        )
        return [
            ContributedStatement(
                statement=mappers.statement_to_domain(statement),
                source=mappers.source_to_domain(source),
                excerpt=excerpt_of(statement.text),
                person_name=person_name,
                publisher=publisher,
            )
            for statement, source, publisher, person_name in rows
        ]


def _excerpt(text: str, span: tuple[int | None, int | None] | None) -> Excerpt:
    """The passage at ``span``, else the start of the statement (a passage cut before character
    positions were kept has none)."""
    if span is None or span[0] is None or span[1] is None:
        return excerpt_of(text)
    return excerpt_of(text, start=span[0], end=span[1])
