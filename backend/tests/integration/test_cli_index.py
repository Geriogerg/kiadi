# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles index …` and `paroles search` end to end (roadmap S07).

Synthetic text, a fictional person, the fake embedder in place of a real model. The commands
run in a thread: they start their own event loop.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.vector_files import vector_line
from paroles.cli import index
from paroles.cli.main import app as cli
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    PersonKind,
    SourceKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import PassageId, PersonId, StatementId, uuid7
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
SPEECHES = (
    "Le gouvernement veut repousser l'âge de départ à la retraite de deux ans.",
    "Les retraités modestes attendent depuis longtemps une revalorisation des pensions.",
    "Le musée municipal ouvrira désormais ses portes chaque dimanche matin.",
)


@pytest.fixture
def use_embedder(migrated_url: str, app_url: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Point the commands at the test database; make them load ``embedder``."""
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)

    def use(embedder: Any) -> None:
        monkeypatch.setattr(index, "load_embedder", lambda *_, **__: embedder)

    return use


async def invoke(*args: str) -> Result:
    return await asyncio.to_thread(CliRunner().invoke, cli, list(args))


async def say(
    session_factory: async_sessionmaker[AsyncSession], *speeches: str, **overrides: Any
) -> Person:
    """A fictional person and one statement of theirs per speech, each one passage."""
    uow = SqlUnitOfWork(session_factory)
    author = AppUser(
        id=uuid7(), kind=UserKind.BOT, handle=f"bot:t{uuid7().hex[-12:]}", created_at=NOW
    )
    person = Person(
        id=PersonId(uuid7()),
        display_name="Personne Exemple",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=f"Q{uuid7().int % 10**9 + 1}",
    )
    source = Source(
        id=uuid7(),
        kind=SourceKind.PARLIAMENT_RECORD,
        canonical_url="https://exemple.example/seance/1",
        layer=DataLayer.CURATED,
        origin=OriginKind.BULK_IMPORT,
        external_id=str(uuid7()),
    )
    contribution = Contribution(
        id=uuid7(),
        contributor_id=author.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload={},
        created_at=NOW,
        status=ContributionStatus.PUBLISHED,
    )
    context = ChangeContext(author_id=author.id, reason="test")
    async with uow:
        await uow.users.add(author)
        await uow.persons.add(person, context)
        await uow.sources.add(source, context)
        await uow.contributions.add(contribution)
        for speech in speeches:
            values: dict[str, Any] = {
                "id": StatementId(uuid7()),
                "source_id": source.id,
                "person_id": person.id,
                "text": speech,
                "language": "fr",
                "layer": DataLayer.CURATED,
                "verification_level": VerificationLevel.OFFICIAL,
                "visibility": Visibility.PUBLIC,
                "contribution_id": contribution.id,
            }
            stored = await uow.statements.add(Statement(**(values | overrides)), context)
            await uow.passages.replace_for_statement(stored.id, segment_statement(stored))
        await uow.commit()
    return person


async def stored_vectors(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, tuple[str | None, str | None]]:
    """Text of each passage -> (its model, its vector as text)."""
    async with session_factory() as session:
        rows = await session.execute(
            text("SELECT text, embedding_model, embedding::text FROM passage")
        )
        return {passage_text: (model, vector) for passage_text, model, vector in rows}


# T45
async def test_index_embed_fills_the_vectors_and_reports_counts(
    session_factory: async_sessionmaker[AsyncSession], hashing_embedder: Any, use_embedder: Any
) -> None:
    await say(session_factory, *SPEECHES)
    await say(
        session_factory,
        "Un propos masqué sur la retraite.",
        visibility=Visibility.HIDDEN_PENDING,
        verification_level=VerificationLevel.PENDING,
    )
    use_embedder(hashing_embedder())

    first = await invoke("index", "embed", "--batch", "2")
    second = await invoke("index", "embed")

    assert first.exit_code == 0, first.output
    assert "3 passages embedded with test/hashing@1" in first.output
    vectors = await stored_vectors(session_factory)
    assert {speech: vectors[speech][0] for speech in SPEECHES} == dict.fromkeys(
        SPEECHES, "test/hashing@1"
    )
    assert vectors["Un propos masqué sur la retraite."] == (None, None)
    assert second.exit_code == 0, second.output
    assert "0 passages embedded with test/hashing@1" in second.output


# T46
async def test_index_embed_with_another_model_exits_1_and_names_replace(
    session_factory: async_sessionmaker[AsyncSession], hashing_embedder: Any, use_embedder: Any
) -> None:
    await say(session_factory, *SPEECHES)
    use_embedder(hashing_embedder("test/a@1"))
    assert (await invoke("index", "embed")).exit_code == 0
    use_embedder(hashing_embedder("test/b@1"))

    refused = await invoke("index", "embed")
    vectors_after_refusal = await stored_vectors(session_factory)
    replaced = await invoke("index", "embed", "--replace")

    assert refused.exit_code == 1
    assert "holds vectors of test/a@1; embedding with test/b@1 needs --replace" in refused.output
    assert {model for model, _ in vectors_after_refusal.values()} == {"test/a@1"}
    assert replaced.exit_code == 0, replaced.output
    assert "vectors of test/a@1 cleared; 3 passages embedded with test/b@1" in replaced.output
    assert {model for model, _ in (await stored_vectors(session_factory)).values()} == {"test/b@1"}


HIDDEN = "Un propos masqué sur la retraite."


# T47
async def test_export_embed_file_import_gives_the_same_vectors_as_embed(
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
    use_embedder: Any,
    tmp_path: Path,
) -> None:
    await say(session_factory, *SPEECHES)
    await say(
        session_factory,
        HIDDEN,
        visibility=Visibility.HIDDEN_PENDING,
        verification_level=VerificationLevel.PENDING,
    )
    use_embedder(hashing_embedder())
    texts, vectors = tmp_path / "texts.jsonl", tmp_path / "vectors.jsonl"

    exported = await invoke("index", "export-texts", "--out", str(texts))
    embedded = await invoke("index", "embed-file", str(texts), "--out", str(vectors))
    imported = await invoke("index", "import-vectors", str(vectors))
    through_files = await stored_vectors(session_factory)

    assert exported.exit_code == 0, exported.output
    assert f"3 passages to embed written to {texts}" in exported.output
    assert "masqué" not in texts.read_text(encoding="utf-8")  # hidden text never leaves
    assert embedded.exit_code == 0, embedded.output
    assert imported.exit_code == 0, imported.output
    assert "3 vectors of test/hashing@1 stored, 0 skipped" in imported.output
    # The same passages embedded straight from the database get the same vectors.
    async with session_factory() as session:
        await session.execute(text("UPDATE passage SET embedding = NULL, embedding_model = NULL"))
        await session.commit()
    assert (await invoke("index", "embed")).exit_code == 0
    assert await stored_vectors(session_factory) == through_files
    assert through_files[HIDDEN] == (None, None)


# T48
async def test_import_vectors_skips_unknown_passages_and_refuses_another_model(
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
    use_embedder: Any,
    tmp_path: Path,
) -> None:
    await say(session_factory, *SPEECHES)
    embedder = hashing_embedder()
    use_embedder(embedder)
    texts, vectors = tmp_path / "texts.jsonl", tmp_path / "vectors.jsonl"
    assert (await invoke("index", "export-texts", "--out", str(texts))).exit_code == 0
    assert (await invoke("index", "embed-file", str(texts), "--out", str(vectors))).exit_code == 0
    first_line = vectors.read_text(encoding="utf-8").splitlines()[0]
    with vectors.open("a", encoding="utf-8") as sink:  # a passage cut again since the export
        sink.write(vector_line(PassageId(uuid7()), embedder.model_id, [1.0] + [0.0] * 1023))

    # A malformed line: the file is refused before anything is written.
    broken = tmp_path / "broken.jsonl"
    broken.write_text(first_line + "\n{not json\n", encoding="utf-8")
    refused_file = await invoke("index", "import-vectors", str(broken))
    assert refused_file.exit_code == 1
    assert "line 2: not a JSON object" in refused_file.output
    assert {model for model, _ in (await stored_vectors(session_factory)).values()} == {None}
    async with session_factory() as session:  # not even the model of the index
        assert await session.scalar(text("SELECT count(*) FROM embedding_index")) == 0

    imported = await invoke("index", "import-vectors", str(vectors))
    assert imported.exit_code == 0, imported.output
    assert "3 vectors of test/hashing@1 stored, 1 skipped" in imported.output

    other = tmp_path / "other.jsonl"
    other.write_text(first_line.replace("test/hashing@1", "test/other@1") + "\n", encoding="utf-8")
    refused_model = await invoke("index", "import-vectors", str(other))
    assert refused_model.exit_code == 1
    assert "holds vectors of test/hashing@1; importing vectors of test/other@1 needs --replace" in (
        refused_model.output
    )


# T49
async def test_search_command_prints_ranked_passages_with_their_statement(
    session_factory: async_sessionmaker[AsyncSession], hashing_embedder: Any, use_embedder: Any
) -> None:
    person = await say(
        session_factory,
        *SPEECHES,
        spoken_at=datetime(2024, 3, 1, tzinfo=UTC),
        spoken_at_precision=DatePrecision.MONTH,
    )
    use_embedder(hashing_embedder())
    assert (await invoke("index", "embed")).exit_code == 0
    qid = str(person.wikidata_qid)

    found = await invoke("search", qid, "Repousser l'âge de départ à la retraite", "--limit", "2")

    assert found.exit_code == 0, found.output
    lines = found.output.splitlines()
    assert len(lines) == 4
    assert lines[0].startswith("1. ")
    assert "2024-03 · https://exemple.example/seance/1 · statement " in lines[0]
    assert "2024-03-01" not in found.output  # the day is not known
    assert lines[1].strip() == SPEECHES[0]
    assert lines[2].startswith("2. ")
    assert lines[3].strip() == SPEECHES[1]

    before = await invoke("search", qid, "retraite", "--to", "2024-02-29")
    assert (before.exit_code, before.output.strip()) == (0, "No passage found")

    unknown = await invoke("search", "Q1", "retraite")
    assert unknown.exit_code == 1
    assert "no person with Wikidata ID Q1" in unknown.output


class MuseumReranker:
    """Prefers passages about the museum: an order the hybrid search would never give."""

    model_id = "test/museum@1"
    prompt_version = None

    def score(self, query: str, texts: Any) -> list[float]:
        return [1.0 if "musée" in text else 0.0 for text in texts]


# S09 T40
async def test_search_command_with_reranker_prints_the_reranked_order(
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
    use_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person = await say(session_factory, *SPEECHES)
    use_embedder(hashing_embedder())
    assert (await invoke("index", "embed")).exit_code == 0
    asked: list[str | None] = []

    def load(*_: Any, name: str | None = None, **__: Any) -> Any:
        asked.append(name)
        return None if name in (None, "none") else MuseumReranker()

    monkeypatch.setattr(index, "load_reranker", load)
    query = "Repousser l'âge de départ à la retraite"
    qid = str(person.wikidata_qid)

    plain = await invoke("search", qid, query, "--limit", "3")
    reranked = await invoke(
        "search", qid, query, "--limit", "3", "--reranker", "bge-reranker-v2-m3"
    )

    assert plain.exit_code == 0, plain.output
    assert plain.output.splitlines()[1].strip() == SPEECHES[0]
    assert "rerank" not in plain.output
    assert reranked.exit_code == 0, reranked.output
    lines = reranked.output.splitlines()
    assert lines[1].strip() == SPEECHES[2]
    assert "rerank 1.000" in lines[0]
    assert lines[3].strip() == SPEECHES[0]
    assert asked == [None, "bge-reranker-v2-m3"]
