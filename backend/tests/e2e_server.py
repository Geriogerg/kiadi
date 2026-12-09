# SPDX-License-Identifier: AGPL-3.0-or-later
"""A whole API for the end-to-end tests of the web app (roadmap S12).

A real PostgreSQL in a container with every migration, the fictional sitting of
``tests/fixtures/search`` (speakers "Personne A" and "Personne B", synthetic text), and fakes in
place of the models: the hashing embedder, a scripted stance classifier and a scripted summary
writer. No model is loaded, nothing is paid, nothing leaves the machine.

Playwright starts it (``frontend/playwright.config.ts``)::

    uv run python tests/e2e_server.py --port 8010 --origin http://127.0.0.1:3010

What the script decides, so that the pages have something of each kind to show:

- the passages of "Personne A" get, in turn, "pour", "pour", "contre", "nuancé" and "hors
  sujet", with their first sentence as the evidence;
- every passage of "Personne B" is "pour": a search about them leaves the "Contre" column empty.
"""

import argparse
import asyncio
import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import uvicorn
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api.app import create_app
from paroles.api.deps import ClaimModels
from paroles.application.embed_passages import EmbedPassages
from paroles.domain.enums import StanceLabel
from paroles.domain.summary import Summary, SummaryPassage, SummarySentence
from paroles.settings import Settings

TESTS = Path(__file__).resolve().parent
LABELS_OF_A = (
    StanceLabel.SUPPORTS,
    StanceLabel.SUPPORTS,
    StanceLabel.CONTRADICTS,
    StanceLabel.NUANCED,
    StanceLabel.OFF_TOPIC,
)
# A sentence per label, citing its passage and quoting nothing (a quotation or a figure would
# have to be found word for word in the passage).
SENTENCES = {
    StanceLabel.SUPPORTS: "Un passage va dans le sens de l'hypothèse.",
    StanceLabel.CONTRADICTS: "Un passage va à l'encontre de l'hypothèse.",
    StanceLabel.NUANCED: "Un passage nuance l'hypothèse.",
}
SUMMARY_SENTENCES = 3


def _load(name: str, path: Path) -> ModuleType:
    """A test helper module by its path: ``tests`` is not a package."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fakes = _load("paroles_test_fakes", TESTS / "conftest.py")
database = _load("paroles_test_database", TESTS / "integration" / "conftest.py")


def first_sentence(passage: str) -> str:
    """The evidence of a scripted label: whole words of the passage."""
    return passage.split(". ", maxsplit=1)[0].rstrip(".")


def summarize(passages: Sequence[SummaryPassage]) -> Summary:
    return Summary(
        tuple(
            SummarySentence(SENTENCES[item.label], passage_ids=(item.passage_id,))
            for item in passages[:SUMMARY_SENTENCES]
        )
    )


async def prepare(app_url: str) -> ClaimModels:
    """Load the sitting, fill the vector index, and script a label for each passage."""
    engine = create_async_engine(app_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        persons = await database.load_sitting(SqlUnitOfWork(session_factory))
        embedder = fakes.HashingEmbedder()
        await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder).run()
        async with session_factory() as session:
            rows = await session.execute(
                text("SELECT person_id, text FROM passage ORDER BY spoken_at, id")
            )
            script: dict[str, Any] = {}
            turn = 0
            for row in rows:
                label = StanceLabel.SUPPORTS
                if row.person_id == persons["A"].id:
                    label = LABELS_OF_A[turn % len(LABELS_OF_A)]
                    turn += 1
                evidence = None if label is StanceLabel.OFF_TOPIC else first_sentence(row.text)
                script[row.text] = (label, evidence, 0.9)
    finally:
        await engine.dispose()
    return ClaimModels(
        embedder=embedder,
        classifier=fakes.ScriptedStanceClassifier(script),
        writer=fakes.ScriptedSummaryWriter(summarize),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument(
        "--origin", default="http://127.0.0.1:3010", help="the web app, allowed by CORS"
    )
    arguments = parser.parse_args()

    with PostgresContainer(database.POSTGRES_IMAGE, driver="psycopg") as container:
        database.create_app_role(container)
        owner_url = container.get_connection_url()
        command.upgrade(database.alembic_config(owner_url), "head")
        app_url = database.as_app_role(owner_url)
        models = asyncio.run(prepare(app_url))
        settings = Settings(
            _env_file=None,
            env="test",
            database_url=owner_url,
            app_database_url=app_url,
            api_cors_origins=[arguments.origin],
            fingerprint_salt="e2e-not-a-secret",
            claim_rate_limit=1000,  # every test searches from the same address
        )
        app = create_app(settings, claims=models)
        uvicorn.run(app, host="127.0.0.1", port=arguments.port, access_log=False)


if __name__ == "__main__":
    main()
