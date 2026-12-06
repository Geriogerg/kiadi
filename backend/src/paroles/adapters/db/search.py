# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SQL of search (roadmap S07): the vector index of passages.

Every vector belongs to the model of ``embedding_index`` (foreign key, migration 0012). Only
public passages get a vector: the two searches (default and "include unverifiable") look at
nothing else, and hidden text never leaves the database to be embedded elsewhere.
"""

from collections.abc import Mapping, Sequence

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db.models import EMBEDDING_DIMENSIONS, EmbeddingIndexRow, PassageRow
from paroles.domain.enums import Visibility
from paroles.domain.errors import ConflictError
from paroles.domain.ids import PassageId
from paroles.ports.search import Vector

_STORE = text(
    f"""
    UPDATE passage AS p
    SET embedding = v.embedding, embedding_model = :model
    FROM unnest(
        CAST(:ids AS uuid[]), CAST(:vectors AS halfvec({EMBEDDING_DIMENSIONS})[])
    ) AS v (id, embedding)
    WHERE p.id = v.id AND p.embedding IS NULL AND p.visibility = 'public'
    RETURNING p.id
    """  # noqa: S608 (a constant, not a value)
)


def _literal(vector: Vector) -> str:
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


class SqlVectorIndex:
    dimensions = EMBEDDING_DIMENSIONS

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def model(self) -> str | None:
        return await self._session.scalar(select(EmbeddingIndexRow.model_id))

    async def replace_model(self, model_id: str) -> None:
        # The row stays locked until the commit: two replacements cannot interleave.
        current = await self._session.scalar(select(EmbeddingIndexRow.model_id).with_for_update())
        if current is None:
            await self._session.execute(insert(EmbeddingIndexRow).values(model_id=model_id))
            return
        if current == model_id:
            return
        # Clear first: the foreign key refuses a new model while a vector of the old one is left.
        await self._session.execute(
            update(PassageRow)
            .where(PassageRow.embedding_model.is_not(None))
            .values(embedding=None, embedding_model=None)
        )
        await self._session.execute(
            update(EmbeddingIndexRow).values(model_id=model_id, created_at=func.now())
        )

    async def missing(
        self, *, after: PassageId | None, limit: int
    ) -> Sequence[tuple[PassageId, str]]:
        query = select(PassageRow.id, PassageRow.text).where(
            PassageRow.embedding.is_(None), PassageRow.visibility == Visibility.PUBLIC
        )
        if after is not None:
            query = query.where(PassageRow.id > after)
        rows = await self._session.execute(query.order_by(PassageRow.id).limit(limit))
        return [(PassageId(passage_id), passage_text) for passage_id, passage_text in rows]

    async def store(self, model_id: str, vectors: Mapping[PassageId, Vector]) -> int:
        if not vectors:
            return 0
        try:
            written = await self._session.scalars(
                _STORE,
                {
                    "model": model_id,
                    "ids": list(vectors),
                    "vectors": [_literal(vector) for vector in vectors.values()],
                },
            )
        except IntegrityError as exc:
            raise ConflictError(
                f"{model_id} is not the model of the vector index (it may have been replaced "
                "meanwhile): its vectors were not stored"
            ) from exc
        return len(written.all())
