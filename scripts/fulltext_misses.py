# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many hypotheses of an evaluation set the full-text search finds nothing for (R12, M-07).

    cd backend && uv run python ../scripts/fulltext_misses.py [--dataset ../evals/datasets/v1]

Runs the full-text half of the hybrid search (``LexicalIndex.search``, the default filters) for
each hypothesis of ``hypotheses.jsonl`` against its person, and counts those without a single
hit. Read-only, as the application role, on the database of the settings. Prints counts and
hypothesis IDs only: no text of a hypothesis or a passage. Hypotheses whose person has no
searchable passage in the database are counted apart: no search can find anything for them.

Measure, never tune: the figures go into an ADR. Never run it on a test split to choose words.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.domain.enums import PersonStatus
from paroles.domain.search import RETRIEVAL_VERSION, SearchFilters
from paroles.settings import get_settings
from sqlalchemy import text


async def main(dataset: Path, limit: int) -> None:
    lines = (dataset / "hypotheses.jsonl").read_text(encoding="utf-8").splitlines()
    hypotheses = [json.loads(line) for line in lines if line.strip()]
    engine = create_engine(get_settings())
    factory = create_session_factory(engine)
    misses: list[str] = []
    absent: list[str] = []
    try:
        for hypothesis in hypotheses:
            async with SqlUnitOfWork(factory) as uow:
                person = await uow.persons.get_by_wikidata_qid(hypothesis["person_qid"])
                if person is None or person.status is not PersonStatus.ACTIVE:
                    absent.append(hypothesis["id"])
                    continue
                async with factory() as session:
                    searchable = await session.scalar(
                        text(
                            "SELECT count(*) FROM passage WHERE person_id = :id AND is_searchable"
                        ),
                        {"id": person.id},
                    )
                if not searchable:
                    absent.append(hypothesis["id"])
                    continue
                found = await uow.lexical_index.search(
                    person.id, hypothesis["text"], SearchFilters(), limit=limit
                )
            if not found:
                misses.append(hypothesis["id"])
    finally:
        await engine.dispose()
    searched = len(hypotheses) - len(absent)
    sys.stdout.write(
        f"retrieval: {RETRIEVAL_VERSION}\n"
        f"hypotheses: {len(hypotheses)}\n"
        f"person without searchable passages: {len(absent)}\n"
        f"searched: {searched}, without a full-text hit: {len(misses)}\n"
        f"no person: {' '.join(absent) or '-'}\n"
        f"no hit: {' '.join(misses) or '-'}\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", type=Path, default=Path("../evals/datasets/v1"))
    parser.add_argument("--limit", type=int, default=100)
    arguments = parser.parse_args()
    asyncio.run(main(arguments.dataset, arguments.limit))
