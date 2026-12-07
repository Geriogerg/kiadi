# SPDX-License-Identifier: AGPL-3.0-or-later
"""EXPLAIN ANALYZE of the two searches of S07, and the time a whole search takes.

    cd backend && uv run python ../scripts/explain_search.py [--persons 3] [--plans]

For the persons with the most searchable passages and five hypotheses, runs the full-text
search and the vector search under EXPLAIN (ANALYZE, BUFFERS): the same statements, parameters
and settings as the application (``paroles.adapters.db.search``). Prints their execution times
in the database, the time to embed a query, and the time of a whole search (embedding, both
searches, fusion, reading the passages). ``--plans`` prints the plans too.

Needs the `ml` extra and vectors of the configured model (``paroles index embed``). Connects as
the application role. Prints no text of any passage.
"""

import argparse
import asyncio
import statistics
import time

from paroles.adapters.db.search import (
    SearchQuery,
    apply_settings,
    lexical_query,
    vector_query,
)
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.ml.embedders import load_embedder
from paroles.application.search_passages import CANDIDATES, SearchPassages
from paroles.domain.ids import PersonId
from paroles.domain.search import SearchFilters
from paroles.settings import get_settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

HYPOTHESES = (
    "Il faut repousser l'âge de départ à la retraite",
    "Les centrales nucléaires sont indispensables à notre indépendance énergétique",
    "Le salaire minimum doit augmenter",
    "Le budget de la défense doit augmenter chaque année",
    "Les hôpitaux manquent de moyens dans les territoires ruraux",
)


async def explain(session: AsyncSession, query: SearchQuery) -> tuple[float, list[str]]:
    """Execution time in milliseconds, and the plan."""
    await apply_settings(session, query)
    rows = await session.scalars(
        text("EXPLAIN (ANALYZE, BUFFERS) " + query.sql), dict(query.params)
    )
    plan = list(rows)
    line = next(line for line in plan if line.startswith("Execution Time"))
    return float(line.split()[2]), plan


def summary(name: str, values: list[float]) -> str:
    return (
        f"{name}: median {statistics.median(values):.1f} ms, max {max(values):.1f} ms "
        f"({len(values)} runs)"
    )


async def main(persons: int, *, plans: bool) -> None:
    settings = get_settings()
    embedder = load_embedder(settings)
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            index_model = await session.scalar(
                text("SELECT model_id FROM embedding_index")
            )
            counts = await session.execute(
                text(
                    "SELECT p.person_id, pe.wikidata_qid, count(*) AS passages,"
                    " count(p.embedding) AS vectors"
                    " FROM passage AS p JOIN person AS pe ON pe.id = p.person_id"
                    " WHERE p.is_searchable GROUP BY p.person_id, pe.wikidata_qid"
                    " ORDER BY passages DESC LIMIT :n"
                ),
                {"n": persons},
            )
            largest = list(counts)
            total = await session.scalar(text("SELECT count(*) FROM passage"))
        print(
            f"model of the index: {index_model}; model of the queries: {embedder.model_id}"
        )
        if index_model != embedder.model_id:
            raise SystemExit(
                "run `paroles index embed` with the configured model first"
            )
        print(
            f"{total} passages; persons: "
            + ", ".join(
                f"{qid} ({n} passages, {v} vectors)" for _, qid, n, v in largest
            )
        )

        start = time.perf_counter()
        embedder.embed_query("Première requête : le modèle se charge.")
        print(
            f"model loaded and first query embedded in {time.perf_counter() - start:.1f} s"
        )
        embed_ms: list[float] = []
        vectors = {}
        for hypothesis in HYPOTHESES:
            start = time.perf_counter()
            vectors[hypothesis] = embedder.embed_query(hypothesis)
            embed_ms.append((time.perf_counter() - start) * 1000)

        lexical_ms: list[float] = []
        vector_ms: list[float] = []
        whole_ms: list[float] = []
        search = SearchPassages(lambda: SqlUnitOfWork(session_factory), embedder)
        for person_id, qid, _, _ in largest:
            for hypothesis in HYPOTHESES:
                filters = SearchFilters()
                queries = {
                    "full text": lexical_query(
                        PersonId(person_id), hypothesis, filters, limit=CANDIDATES
                    ),
                    "vector": vector_query(
                        PersonId(person_id),
                        embedder.model_id,
                        vectors[hypothesis],
                        filters,
                        limit=CANDIDATES,
                    ),
                }
                for kind, query in queries.items():
                    async with session_factory() as session, session.begin():
                        ms, plan = await explain(session, query)
                    (lexical_ms if kind == "full text" else vector_ms).append(ms)
                    if plans:
                        print(f"\n--- {kind}, {qid}, {hypothesis!r}: {ms:.1f} ms")
                        print("\n".join(plan))
                start = time.perf_counter()
                await search.run(
                    PersonId(person_id), hypothesis, SearchFilters(), limit=20
                )
                whole_ms.append((time.perf_counter() - start) * 1000)

        print()
        print(summary("query embedding (CPU)", embed_ms))
        print(summary("full-text search, in the database", lexical_ms))
        print(summary("vector search, in the database", vector_ms))
        print(
            summary(
                "whole search (embedding, both searches, fusion, passages)", whole_ms
            )
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--persons", type=int, default=3, help="Persons with the most passages."
    )
    parser.add_argument("--plans", action="store_true", help="Print every plan.")
    arguments = parser.parse_args()
    asyncio.run(main(arguments.persons, plans=arguments.plans))
