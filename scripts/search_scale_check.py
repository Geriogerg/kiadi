# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scale check of the search SQL of S07 on synthetic passages, in a throwaway container.

    cd backend && uv run python ../scripts/search_scale_check.py [300000]

Starts its own PostgreSQL (``pgvector/pgvector:pg18``, testcontainers, as the integration
tests do), migrates it, then writes 578 fictional persons and N passages: random words of the
synthetic search corpus (``tests/fixtures/search``) and random vectors (a worst case for HNSW).
Passages per person follow a power law (the largest gets about 4 %), plus one person with 20.
Then runs the full-text and vector searches of ``paroles.adapters.db.search`` under EXPLAIN
ANALYZE, as the application role, for the largest, a median and the rarest person: execution
times, whether the plan uses the HNSW index, and how many rows it returns. Never touches the
development database.
"""

import asyncio
import importlib.util
import json
import random
import re
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from alembic import command
from paroles.adapters.db.search import apply_settings, lexical_query, vector_query
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.domain.entities import AppUser, Contribution, Person, Source
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    PersonKind,
    SourceKind,
    UserKind,
)
from paroles.domain.ids import PersonId, uuid7
from paroles.domain.search import SearchFilters
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings
from sqlalchemy import text
from testcontainers.postgres import PostgresContainer

TOTAL = int(sys.argv[1]) if len(sys.argv) > 1 else 300_000
PERSONS = 577
MODEL = "synthetic/random@1"
NOW = datetime(2026, 12, 7, tzinfo=UTC)
BACKEND = Path(__file__).resolve().parents[1] / "backend"

spec = importlib.util.spec_from_file_location(
    "itconf", BACKEND / "tests/integration/conftest.py"
)
itconf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(itconf)

rows = [
    json.loads(line)
    for line in (BACKEND / "tests/fixtures/search/corpus.jsonl")
    .read_text()
    .splitlines()
]
VOCAB = sorted(
    {w.lower() for r in rows for w in re.findall(r"[^\W\d_]{3,}", r["text"])}
)
QUERIES = [
    json.loads(line)["query"]
    for line in (BACKEND / "tests/fixtures/search/queries.jsonl")
    .read_text()
    .splitlines()
]


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


async def create_entities(app_url: str, owner_url: str) -> dict[str, object]:
    settings = Settings(
        _env_file=None, database_url=owner_url, app_database_url=app_url
    )
    engine = create_engine(settings)
    uow = SqlUnitOfWork(create_session_factory(engine))
    author = AppUser(
        id=uuid7(), kind=UserKind.BOT, handle="bot:echelle", created_at=NOW
    )
    context = ChangeContext(author_id=author.id, reason="scale check")
    source = Source(
        id=uuid7(),
        kind=SourceKind.PARLIAMENT_RECORD,
        canonical_url="https://exemple.example/seance/1",
        layer=DataLayer.CURATED,
        origin=OriginKind.BULK_IMPORT,
        external_id="echelle",
    )
    contribution = Contribution(
        id=uuid7(),
        contributor_id=author.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload={},
        created_at=NOW,
        status=ContributionStatus.PUBLISHED,
    )
    async with uow:
        await uow.users.add(author)
        for n in range(PERSONS + 1):
            name = "Personne Rare" if n == PERSONS else f"Personne {n:03d}"
            await uow.persons.add(
                Person(
                    id=PersonId(uuid7()),
                    display_name=name,
                    kind=PersonKind.POLITICIAN,
                    layer=DataLayer.CURATED,
                    wikidata_qid=f"Q{900000000 + n}",
                ),
                context,
            )
        await uow.sources.add(source, context)
        await uow.contributions.add(contribution)
        await uow.commit()
    await engine.dispose()
    return {"source": source.id, "contribution": contribution.id}


BULK = """
CREATE TEMP TABLE persons_ord AS
    SELECT id, (row_number() OVER (ORDER BY display_name) - 1)::int AS n FROM person;
INSERT INTO embedding_index (model_id) VALUES ('{model}');
DROP INDEX ix_passage_embedding;
DROP INDEX ix_passage_tsv;
INSERT INTO statement (source_id, person_id, text, language, verification_level, visibility, layer, contribution_id,
                       text_sha256, spoken_at, spoken_at_precision)
SELECT %(source)s, p.id, st.body, 'fr', 'official', 'public', 'curated', %(contribution)s,
       encode(sha256(convert_to(st.body, 'UTF8')), 'hex'), timestamptz '2024-07-18' + (st.i %% 800) * interval '1 day', 'day'
FROM staging AS st JOIN persons_ord AS p ON p.n = st.person_n;
INSERT INTO passage (statement_id, ordinal, text, language, person_id, layer, verification_level, visibility,
                     segmenter_version, spoken_at, char_start, char_end, embedding, embedding_model)
SELECT s.id, 0, s.text, 'fr', s.person_id, s.layer, s.verification_level, s.visibility, '1', s.spoken_at,
       0, length(s.text),
       (SELECT array_agg(random()::real - 0.5::real) FROM generate_series(1, 1024 + 0 * length(s.text)))::halfvec(1024),
       '{model}'
FROM statement AS s;
"""


def staged_rows() -> list[tuple[int, int, str]]:
    """(i, person index, text): persons 0..576 by a power law, then 20 passages of the rare one."""
    generator = random.Random(11)
    rows = []
    for i in range(TOTAL):
        person = min(PERSONS - 1, int(PERSONS * generator.random() ** 2))
        rows.append((i, person, " ".join(generator.choices(VOCAB, k=60 + i % 120))))
    rows += [
        (TOTAL + i, PERSONS, " ".join(generator.choices(VOCAB, k=100)))
        for i in range(20)
    ]
    return rows


def bulk(owner_dsn: str, ids: dict[str, object]) -> None:
    with psycopg.connect(owner_dsn, autocommit=True) as connection:
        start = time.perf_counter()
        connection.execute("SET maintenance_work_mem = '1GB'")
        params = {**ids}
        with connection.transaction():
            connection.execute(
                "CREATE TEMP TABLE staging (i int, person_n int, body text) ON COMMIT DROP"
            )
            with connection.cursor().copy(
                "COPY staging (i, person_n, body) FROM STDIN"
            ) as copy:
                for row in staged_rows():
                    copy.write_row(row)
            log("staging rows copied")
            for statement in BULK.format(model=MODEL, persons=PERSONS).split(";\n"):
                if statement.strip():
                    connection.execute(statement, params)
                    log(statement.strip().splitlines()[0][:70])
        log(f"rows written in {time.perf_counter() - start:.0f} s")
        start = time.perf_counter()
        connection.execute("SET max_parallel_maintenance_workers = 6")
        connection.execute("CREATE INDEX ix_passage_tsv ON passage USING gin (tsv)")
        log(f"GIN index in {time.perf_counter() - start:.0f} s")
        start = time.perf_counter()
        connection.execute(
            "CREATE INDEX ix_passage_embedding ON passage USING hnsw (embedding halfvec_cosine_ops)"
            " WITH (m = 16, ef_construction = 64)"
        )
        log(f"HNSW index in {time.perf_counter() - start:.0f} s")
        connection.execute("VACUUM ANALYZE")
        sizes = connection.execute(
            "SELECT pg_size_pretty(pg_relation_size('ix_passage_embedding')),"
            " pg_size_pretty(pg_total_relation_size('passage')), (SELECT count(*) FROM passage)"
        ).fetchone()
        log(f"HNSW index {sizes[0]}, passage table {sizes[1]}, {sizes[2]} passages")


async def measure(app_url: str, owner_url: str) -> None:
    settings = Settings(
        _env_file=None, database_url=owner_url, app_database_url=app_url
    )
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    generator = random.Random(7)
    async with factory() as session:
        counts = list(
            await session.execute(
                text(
                    "SELECT person_id, count(*) FROM passage GROUP BY person_id ORDER BY count(*) DESC"
                )
            )
        )
    picks = {
        "largest": counts[0],
        "median": counts[len(counts) // 2],
        "smallest (rare)": counts[-1],
    }
    for label, (person_id, n) in picks.items():
        lexical_ms, vector_ms, found, uses_hnsw = [], [], [], 0
        for query_text in QUERIES[:12]:
            vector = [generator.gauss(0, 1) for _ in range(1024)]
            for kind, query in (
                (
                    "lexical",
                    lexical_query(
                        PersonId(person_id), query_text, SearchFilters(), limit=100
                    ),
                ),
                (
                    "vector",
                    vector_query(
                        PersonId(person_id), MODEL, vector, SearchFilters(), limit=100
                    ),
                ),
            ):
                async with factory() as session, session.begin():
                    await apply_settings(session, query)
                    plan = list(
                        await session.scalars(
                            text("EXPLAIN (ANALYZE, BUFFERS) " + query.sql),
                            dict(query.params),
                        )
                    )
                ms = float(
                    next(
                        line for line in plan if line.startswith("Execution Time")
                    ).split()[2]
                )
                if kind == "lexical":
                    lexical_ms.append(ms)
                else:
                    vector_ms.append(ms)
                    uses_hnsw += any(
                        "using ix_passage_embedding on" in line for line in plan
                    )
                    top = next(
                        line for line in plan if "rows=" in line and "actual" in line
                    )
                    found.append(int(float(top.split("rows=")[2].split()[0])))
        log(
            f"{label}: {n} passages | full text median {statistics.median(lexical_ms):.1f} ms, max {max(lexical_ms):.1f} ms"
            f" | vector median {statistics.median(vector_ms):.1f} ms, max {max(vector_ms):.1f} ms,"
            f" HNSW in {uses_hnsw}/12 plans, rows returned min {min(found)}"
        )
        if label == "largest":
            print("\n".join(plan[:40]))
    await engine.dispose()


def main() -> None:
    with PostgresContainer(itconf.POSTGRES_IMAGE, driver="psycopg").with_kwargs(
        shm_size="2g", mem_limit="6g"
    ) as server:
        itconf.create_app_role(server)
        owner_url = server.get_connection_url()
        command.upgrade(itconf.alembic_config(owner_url), "head")
        app_url = itconf.as_app_role(owner_url)
        log(f"migrated; {len(VOCAB)} words of vocabulary; {TOTAL} statements to write")
        ids = asyncio.run(create_entities(app_url, owner_url))
        owner_dsn = owner_url.replace("postgresql+psycopg://", "postgresql://")
        bulk(owner_dsn, ids)
        asyncio.run(measure(app_url, owner_url))


if __name__ == "__main__":
    main()
