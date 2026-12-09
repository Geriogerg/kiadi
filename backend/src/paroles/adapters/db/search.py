# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SQL of search (roadmap S07): full text and vectors of the passages of one person.

Both searches look only at what the public may see of a person: public passages, searchable
ones unless unverifiable content is asked for (ADR-0009). Every vector belongs to the model of
``embedding_index`` (foreign key, migration 0012), and the vector search names the model of its
query too. Only public passages get a vector: hidden text never leaves the database to be
embedded elsewhere.

Each search is a :class:`SearchQuery`, a statement with its parameters, so that the statement
that runs is the statement ``EXPLAIN`` shows (``scripts/explain_search.py``).
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import exists, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db import mappers
from paroles.adapters.db.models import (
    EMBEDDING_DIMENSIONS,
    EmbeddingIndexRow,
    PassageRow,
    PersonRow,
)
from paroles.domain.enums import PersonStatus, Visibility
from paroles.domain.errors import ConflictError
from paroles.domain.ids import PassageId, PersonId
from paroles.domain.search import SearchFilters, full_text_words
from paroles.ports.search import Vector

# The stop words of PostgreSQL's French list (tsearch_data/french.stop), then common words it
# leaves out. `paroles_fr` removes accents before the stemmer looks for stop words, so the
# accented ones ("à", "été", "même") are kept as lexemes ("a", "ete", "meme"), and "les" becomes
# "le": a query that kept them would match almost every passage. The query drops them first.
_STOP_WORDS = """
au aux avec ce ces dans de des du elle en et eux il je la le leur lui ma mais me même mes moi mon
ne nos notre nous on ou par pas pour qu que qui sa se ses son sur ta te tes toi ton tu un une vos
votre vous c d j l à m n s t y été étée étées étés étant étante étants étantes suis es est sommes
êtes sont serai seras sera serons serez seront serais serait serions seriez seraient étais était
étions étiez étaient fus fut fûmes fûtes furent sois soit soyons soyez soient fusse fusses fût
fussions fussiez fussent ayant ayante ayantes ayants eu eue eues eus ai as avons avez ont aurai
auras aura aurons aurez auront aurais aurait aurions auriez auraient avais avait avions aviez
avaient eut eûmes eûtes eurent aie aies ait ayons ayez aient eusse eusses eût eussions eussiez
eussent
les a où être avoir cet cette dont leurs ça cela ceci
"""
_FRENCH_STOP_WORDS = frozenset(_STOP_WORDS.split())
_WORD = re.compile(r"\w+")
# A word as the segmenter counts it (`str.split`): a run of characters other than spaces,
# no-break spaces included (PostgreSQL's `\s` leaves them out, and French puts them before
# `?`, `!`, `:` and `;`).
_SQL_WORD = "[^\\s\u00a0\u202f\u2007\u2009]+"


def _without_stop_words(query: str) -> str:
    return _WORD.sub(
        lambda word: " " if word.group().lower() in _FRENCH_STOP_WORDS else word.group(), query
    )


@dataclass(frozen=True, slots=True)
class SearchQuery:
    """A statement, its parameters and the settings it runs with (for its transaction only).

    Values are always parameters, never in the text.
    """

    sql: str
    params: Mapping[str, Any]
    settings: Mapping[str, str] = field(default_factory=dict)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=UTC)


def _where(person_id: PersonId, filters: SearchFilters) -> tuple[str, dict[str, Any]]:
    """The conditions both searches share, on the passage ``p``.

    Days are UTC days, as dates are shown (``domain/dates.py``). A passage without a date is
    left out by any date filter: nothing says it falls in the range.
    """
    params: dict[str, Any] = {"person_id": person_id}
    clauses = [
        "p.person_id = :person_id",
        # Public, and verifiable unless asked for (ADR-0009): never hidden or removed content.
        "p.visibility = 'public'" if filters.include_unverifiable else "p.is_searchable",
        # Nothing of a person who is not active (proposed or rejected): evaluated once.
        "EXISTS (SELECT 1 FROM person AS pe WHERE pe.id = :person_id AND pe.status = 'active')",
    ]
    if filters.spoken_from is not None:
        clauses.append("p.spoken_at >= :spoken_from")
        params["spoken_from"] = _midnight(filters.spoken_from)
    if filters.spoken_to is not None:
        clauses.append("p.spoken_at < :spoken_before")
        params["spoken_before"] = _midnight(filters.spoken_to + timedelta(days=1))
    if filters.source_kinds:
        clauses.append(
            "EXISTS (SELECT 1 FROM statement AS s JOIN source AS so ON so.id = s.source_id"
            " WHERE s.id = p.statement_id AND so.kind = ANY(:source_kinds))"
        )
        params["source_kinds"] = sorted(kind.value for kind in filters.source_kinds)
    if filters.min_statement_words:
        # The words of the statement, read on the passage row (R11): a join to `statement` made
        # PostgreSQL count the words of every statement at each search. A statement under
        # MIN_WORDS words is never cut, so its one passage holds all its words, and a passage
        # with a neighbour comes from a longer statement (the minimum is at most MIN_WORDS).
        clauses.append(
            "(p.prev_passage_id IS NOT NULL OR p.next_passage_id IS NOT NULL"
            " OR regexp_count(p.text, :word) >= :min_words)"
        )
        params |= {"word": _SQL_WORD, "min_words": filters.min_statement_words}
    if filters.topic_ids:
        clauses.append(
            "EXISTS (SELECT 1 FROM passage_topic AS pt"
            " WHERE pt.passage_id = p.id AND pt.topic_id = ANY(:topic_ids))"
        )
        params["topic_ids"] = sorted(filters.topic_ids)
    return " AND ".join(clauses), params


# `plainto_tsquery` stems the words and joins them with AND: a whole hypothesis would then find
# almost nothing. Its text form quotes every lexeme, so replacing its AND operators with OR
# touches nothing else: the index finds the passages holding any word of the query.
# Any word is too little: the common words of debates ("doivent", "faut", "plus") then match
# dozens of passages, and fusion ranks every passage both searches found above one that only the
# vectors found, however close. So a passage must hold at least half of the query's words
# (rounded up), as `minimum_should_match` does elsewhere: ts_delete removes the query's words
# from the passage's, and the difference in length counts those it held. Those holding more of
# them, closer together, rank first.
_LEXICAL = """
SELECT p.id
FROM passage AS p
CROSS JOIN (
    SELECT
        CAST(
            replace(CAST(plainto_tsquery('paroles_fr', :query) AS text), ' & ', ' | ') AS tsquery
        ) AS words,
        tsvector_to_array(to_tsvector('paroles_fr', :query)) AS lexemes
) AS q
WHERE {where}
    AND p.tsv @@ q.words
    AND 2 * (length(p.tsv) - length(ts_delete(p.tsv, q.lexemes))) >= cardinality(q.lexemes)
ORDER BY ts_rank_cd(p.tsv, q.words) DESC, p.id
LIMIT :limit
"""


def lexical_query(
    person_id: PersonId, query: str, filters: SearchFilters, *, limit: int
) -> SearchQuery:
    where, params = _where(person_id, filters)
    return SearchQuery(
        _LEXICAL.format(where=where),
        params | {"query": _without_stop_words(query), "limit": limit},
    )


_VECTOR = f"""
WITH nearest AS MATERIALIZED (
    SELECT p.id, p.embedding <=> CAST(:vector AS halfvec({EMBEDDING_DIMENSIONS})) AS distance
    FROM passage AS p
    WHERE {{where}} AND p.embedding_model = :model
    ORDER BY distance
    LIMIT :limit
)
SELECT id FROM nearest ORDER BY distance + 0, id
"""  # noqa: S608 (constants only: values are bound parameters)


def vector_query(
    person_id: PersonId, model_id: str, vector: Vector, filters: SearchFilters, *, limit: int
) -> SearchQuery:
    """The ``limit`` passages nearest to ``vector``.

    The HNSW index filters after it scans: it stops at ``hnsw.ef_search`` rows (40 by default),
    and those of other persons are then dropped. An iterative scan goes on until ``limit`` rows
    pass the filter (or ``hnsw.max_scan_tuples``, 20 000, are visited). Relaxed order may return
    them slightly out of order; the materialized CTE sorts them again (``+ 0`` keeps PostgreSQL
    17+ from reusing the index order), as the pgvector README recommends.
    """
    where, params = _where(person_id, filters)
    return SearchQuery(
        _VECTOR.format(where=where),
        params | {"model": model_id, "vector": _literal(vector), "limit": limit},
        {"hnsw.iterative_scan": "relaxed_order", "hnsw.ef_search": str(min(max(limit, 40), 1000))},
    )


async def apply_settings(session: AsyncSession, query: SearchQuery) -> None:
    """Set the settings of ``query`` for the current transaction only (``SET LOCAL``)."""
    for name, value in query.settings.items():
        await session.execute(
            text("SELECT set_config(:name, :value, true)"), {"name": name, "value": value}
        )


async def run(session: AsyncSession, query: SearchQuery) -> list[PassageId]:
    await apply_settings(session, query)
    rows = await session.scalars(text(query.sql), dict(query.params))
    return [PassageId(passage_id) for passage_id in rows]


class SqlLexicalIndex:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search(
        self, person_id: PersonId, query: str, filters: SearchFilters, *, limit: int
    ) -> Sequence[PassageId]:
        """The person's names and the stance words are not looked for (R12): a query left
        without a word finds nothing."""
        row = await self._session.get(PersonRow, person_id)
        if row is None:
            return []
        person = mappers.person_to_domain(row)
        words = full_text_words(query, names=[*person.attribution_names(), *person.search_aliases])
        if not _WORD.search(_without_stop_words(words)):
            return []
        return await run(self._session, lexical_query(person_id, words, filters, limit=limit))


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

    async def claim_model(self, model_id: str) -> str | None:
        # A first model is inserted; a second transaction inserting at once waits for the first
        # to end, then finds the row. Either way the row stays locked until the commit.
        inserted = await self._session.scalar(
            insert(EmbeddingIndexRow)
            .values(model_id=model_id)
            .on_conflict_do_nothing(index_elements=[EmbeddingIndexRow.id])
            .returning(EmbeddingIndexRow.model_id)
        )
        if inserted is not None:
            return None
        return await self._session.scalar(select(EmbeddingIndexRow.model_id).with_for_update())

    async def replace_model(self, model_id: str) -> None:
        current = await self.claim_model(model_id)
        if current is None or current == model_id:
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
            PassageRow.embedding.is_(None),
            PassageRow.visibility == Visibility.PUBLIC,
            # The text of a person who is not active (proposed, rejected) is never sent away.
            exists().where(
                PersonRow.id == PassageRow.person_id, PersonRow.status == PersonStatus.ACTIVE
            ),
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

    async def search(
        self,
        person_id: PersonId,
        model_id: str,
        vector: Vector,
        filters: SearchFilters,
        *,
        limit: int,
    ) -> Sequence[PassageId]:
        return await run(
            self._session, vector_query(person_id, model_id, vector, filters, limit=limit)
        )
