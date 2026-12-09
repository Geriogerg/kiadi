# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes in PostgreSQL (roadmap S14): the taxonomy, the methods and the labels of passages."""

from collections.abc import Mapping, Sequence

from sqlalchemy import REAL, cast, delete, exists, select, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db.models import (
    PassageRow,
    PassageTopicRow,
    PersonRow,
    TopicMethodRow,
    TopicRow,
)
from paroles.domain.enums import PersonStatus, Visibility
from paroles.domain.errors import ConflictError
from paroles.domain.eval_topics import PoolPassage
from paroles.domain.ids import PassageId, TopicId
from paroles.domain.topics import Taxonomy, TopicLabel, TopicMethod
from paroles.ports.topics import UnlabelledPassage


def _conflict(exc: IntegrityError) -> ConflictError:
    # Name the constraint only: the database's detail message can quote stored values.
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    return ConflictError(
        f"the write violates constraint {constraint}" if constraint else "the write conflicts"
    )


class SqlTopicRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def sync(self, taxonomy: Taxonomy) -> Mapping[str, TopicId]:
        if not taxonomy.topics:
            return {}
        version = taxonomy.version
        written = insert(TopicRow).values(
            [
                {
                    "slug": topic.slug,
                    "label_fr": topic.label_fr,
                    "definition_fr": topic.definition_fr,
                    "taxonomy_version": version,
                }
                for topic in taxonomy.topics
            ]
        )
        rows = await self._session.execute(
            written.on_conflict_do_update(
                index_elements=[TopicRow.slug],
                set_={
                    "label_fr": written.excluded.label_fr,
                    "definition_fr": written.excluded.definition_fr,
                    "taxonomy_version": written.excluded.taxonomy_version,
                },
            ).returning(TopicRow.slug, TopicRow.id)
        )
        return {slug: TopicId(topic_id) for slug, topic_id in rows}

    async def record_method(self, method: TopicMethod) -> None:
        arbiter = method.arbiter
        await self._session.execute(
            insert(TopicMethodRow)
            .values(
                version=method.version,
                taxonomy_version=method.taxonomy_version,
                embedding_model=method.embedding_model,
                threshold=method.threshold,
                margin=method.margin,
                arbiter_engine=None if arbiter is None else arbiter.engine,
                arbiter_engine_version=None if arbiter is None else arbiter.engine_version,
                arbiter_prompt_version=None if arbiter is None else arbiter.prompt_version,
            )
            .on_conflict_do_nothing(index_elements=[TopicMethodRow.version])
        )

    async def unlabelled(
        self, method_version: str, embedding_model: str, *, after: PassageId | None, limit: int
    ) -> Sequence[UnlabelledPassage]:
        query = select(
            PassageRow.id, PassageRow.text, cast(PassageRow.embedding, ARRAY(REAL))
        ).where(
            # Vectors of another model cannot be compared to this method's centroids.
            PassageRow.embedding_model == embedding_model,
            PassageRow.visibility == Visibility.PUBLIC,
            PassageRow.topics_examined_by.is_distinct_from(method_version),
            # The text of a person who is not active (proposed, rejected) is never sent away.
            exists().where(
                PersonRow.id == PassageRow.person_id, PersonRow.status == PersonStatus.ACTIVE
            ),
        )
        if after is not None:
            query = query.where(PassageRow.id > after)
        rows = await self._session.execute(query.order_by(PassageRow.id).limit(limit))
        return [
            UnlabelledPassage(PassageId(passage_id), passage_text, vector)
            for passage_id, passage_text, vector in rows
        ]

    async def store(
        self, method_version: str, labels: Mapping[PassageId, Sequence[TopicLabel]]
    ) -> int:
        if not labels:
            return 0
        try:
            # The mark first: it locks the passages that still exist, and the others are skipped.
            marked = await self._session.scalars(
                update(PassageRow)
                .where(PassageRow.id.in_(list(labels)))
                .values(topics_examined_by=method_version)
                .returning(PassageRow.id)
            )
        except IntegrityError as exc:
            raise _conflict(exc) from exc
        passages = {PassageId(passage_id) for passage_id in marked}
        if not passages:
            return 0
        await self._session.execute(
            delete(PassageTopicRow).where(PassageTopicRow.passage_id.in_(passages))
        )
        slugs = {label.slug for passage in passages for label in labels[passage]}
        if not slugs:
            return len(passages)
        topics = dict(
            (
                await self._session.execute(
                    select(TopicRow.slug, TopicRow.id).where(TopicRow.slug.in_(slugs))
                )
            ).all()
        )
        unknown = sorted(slugs - topics.keys())
        if unknown:
            raise ConflictError(f"unknown topics: {', '.join(unknown)} (sync the taxonomy first)")
        await self._session.execute(
            insert(PassageTopicRow),
            [
                {
                    "passage_id": passage,
                    "topic_id": topics[label.slug],
                    "score": label.score,
                    "method_version": method_version,
                    "arbitrated": label.arbitrated,
                }
                for passage in passages
                for label in labels[passage]
            ],
        )
        return len(passages)

    async def annotation_pool(self) -> Sequence[PoolPassage]:
        rows = await self._session.execute(
            select(PassageRow.id, PassageRow.person_id, PassageRow.text)
            .where(
                PassageRow.is_searchable,
                exists().where(
                    PersonRow.id == PassageRow.person_id, PersonRow.status == PersonStatus.ACTIVE
                ),
            )
            .order_by(PassageRow.id)
        )
        return [
            PoolPassage(passage_id=passage_id, person_id=person_id, text=passage_text)
            for passage_id, person_id, passage_text in rows
        ]
