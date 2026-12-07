# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pool of candidate passages to annotate (roadmap S08, docs/07-evaluation.md §7.1).

Synthetic corpus of fictional persons (``tests/fixtures/search/README.md``), fake embedder,
as the application role.
"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.build_pool import BuildPool
from paroles.application.embed_passages import EmbedPassages
from paroles.application.search_passages import SearchPassages
from paroles.cli import eval as eval_cli
from paroles.cli.main import app as cli
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    PersonKind,
    SourceKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import NotFoundError
from paroles.domain.eval_set import Hypothesis, JudgedItem, Phrasing, dump_jsonl
from paroles.domain.ids import PassageId, PersonId, StatementId, uuid7
from paroles.domain.search import SearchFilters
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "search"
NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
SOURCE_URL = "https://exemple.example/seance/1"
MERGED = 3  # the first statements of A, said as one long statement: several passages


async def load_sitting(uow: SqlUnitOfWork) -> dict[str, Person]:
    """The corpus as one sitting, statements in file order, a second apart."""
    rows = [
        json.loads(line)
        for line in (FIXTURES / "corpus.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    first_of_a = [i for i, row in enumerate(rows) if row["person"] == "A"][:MERGED]
    merged = " ".join(rows[i]["text"] for i in first_of_a)
    rows = [{"person": "A", "text": merged}] + [
        row for i, row in enumerate(rows) if i not in first_of_a
    ]
    author = AppUser(id=uuid7(), kind=UserKind.BOT, handle="bot:exemple", created_at=NOW)
    context = ChangeContext(author_id=author.id, reason="test")
    persons: dict[str, Person] = {}
    async with uow:
        await uow.users.add(author)
        for name in sorted({row["person"] for row in rows}):
            person = Person(
                id=PersonId(uuid7()),
                display_name=f"Personne {name}",
                kind=PersonKind.POLITICIAN,
                layer=DataLayer.CURATED,
                wikidata_qid=f"Q{uuid7().int % 10**9 + 1}",
            )
            await uow.persons.add(person, context)
            persons[name] = person
        source = Source(
            id=uuid7(),
            kind=SourceKind.PARLIAMENT_RECORD,
            canonical_url=SOURCE_URL,
            layer=DataLayer.CURATED,
            origin=OriginKind.BULK_IMPORT,
            external_id="seance-1",
        )
        contribution = Contribution(
            id=uuid7(),
            contributor_id=author.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={},
            created_at=NOW,
            status=ContributionStatus.PUBLISHED,
        )
        await uow.sources.add(source, context)
        await uow.contributions.add(contribution)
        for second, row in enumerate(rows):
            statement = await uow.statements.add(
                Statement(
                    id=StatementId(uuid7()),
                    source_id=source.id,
                    person_id=persons[row["person"]].id,
                    text=row["text"],
                    language="fr",
                    layer=DataLayer.CURATED,
                    verification_level=VerificationLevel.OFFICIAL,
                    visibility=Visibility.PUBLIC,
                    contribution_id=contribution.id,
                    start_ms=second * 1000,
                    end_ms=second * 1000 + 999,
                ),
                context,
            )
            await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    return persons


def hypotheses_for(persons: dict[str, Person]) -> list[Hypothesis]:
    queries = [
        json.loads(line)
        for line in (FIXTURES / "queries.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    return [
        Hypothesis(
            id=f"v1-{n:03d}",
            person_qid=str(persons[query["person"]].wikidata_qid),
            text=query["query"],
            sensitive=False,
            expected_in_corpus=True,
            phrasing=Phrasing.AFFIRMATIVE,
        )
        for n, query in enumerate(queries[:6])
    ]


@pytest.fixture
def uow_factory(session_factory: async_sessionmaker[AsyncSession]) -> Any:
    return lambda: SqlUnitOfWork(session_factory)


@pytest.fixture
async def sitting(uow_factory: Any, hashing_embedder: Any) -> tuple[dict[str, Person], Any]:
    persons = await load_sitting(uow_factory())
    embedder = hashing_embedder()
    await EmbedPassages(uow_factory, embedder).run()
    return persons, embedder


async def systems_top(
    uow_factory: Any, embedder: Any, person: Person, query: str, k: int
) -> set[PassageId]:
    """The union of the top k of each system, asked directly."""
    filters = SearchFilters()
    async with uow_factory() as uow:
        lexical = await uow.lexical_index.search(person.id, query, filters, limit=k)
        dense = await uow.vector_index.search(
            person.id, embedder.model_id, embedder.embed_query(query), filters, limit=k
        )
    hybrid = await SearchPassages(uow_factory, embedder).run(person.id, query, filters, limit=k)
    return {*lexical, *dense, *(hit.passage.id for hit in hybrid)}


# 12
async def test_pool_is_union_dedup_shuffled_with_snapshots(
    uow_factory: Any, sitting: tuple[dict[str, Person], Any]
) -> None:
    persons, embedder = sitting
    hypotheses = hypotheses_for(persons)
    by_qid = {str(p.wikidata_qid): p for p in persons.values()}

    pool = await BuildPool(uow_factory, embedder, k=5).run(hypotheses, existing=(), seed=1)

    for hypothesis in hypotheses:
        items = [i for i in pool.items if i.hypothesis_id == hypothesis.id]
        expected = await systems_top(
            uow_factory, embedder, by_qid[hypothesis.person_qid], hypothesis.text, k=5
        )
        assert [i.passage_id for i in items] != []
        assert len({i.passage_id for i in items}) == len(items)  # no duplicates
        assert {i.passage_id for i in items} == expected
    # Same inputs and seed: same order. Another seed: the candidates in another order.
    again = await BuildPool(uow_factory, embedder, k=5).run(hypotheses, existing=(), seed=1)
    assert again.items == pool.items
    other = await BuildPool(uow_factory, embedder, k=5).run(hypotheses, existing=(), seed=2)
    assert {i.item_id for i in other.items} == {i.item_id for i in pool.items}
    assert [i.item_id for i in other.items] != [i.item_id for i in pool.items]

    async with uow_factory() as uow:
        passages = await uow.passages.get_many([i.passage_id for i in pool.items])
    for item in pool.items:
        passage = passages[PassageId(item.passage_id)]
        assert item.text == passage.text
        assert item.statement_id == passage.statement_id
        assert (item.char_start, item.char_end) == (passage.char_start, passage.char_end)
        assert item.segmenter_version == passage.segmenter_version
        assert item.source_url == SOURCE_URL
        assert item.source_kind is SourceKind.PARLIAMENT_RECORD
        assert item.annotations == ()

    # Context: the neighbouring passage in the statement, or across statements in the sitting,
    # named after its speaker when it is someone else.
    async with uow_factory() as uow:
        # k above the passages of A: every passage of A is a candidate.
        retirement = await BuildPool(uow_factory, embedder, k=200).run(
            hypotheses[:1], existing=(), seed=1
        )
        statements = {i.statement_id for i in retirement.items}
        long_one = [await uow.passages.list_for_statement(StatementId(sid)) for sid in statements]
    several = next(passages for passages in long_one if len(passages) > 1)
    second = next(i for i in retirement.items if i.passage_id == several[1].id)
    assert second.context_before == (several[0].text,)
    first = next(i for i in retirement.items if i.passage_id == several[0].id)
    assert first.context_before == ()  # the sitting starts with it
    assert first.context_after == (several[1].text,)
    others = [i for i in retirement.items if i.passage_id not in {p.id for p in several}]
    assert any(
        context.startswith(("Personne A : ", "Personne B : "))
        for item in others
        for context in (*item.context_before, *item.context_after)
    )


# 13
async def test_pool_rerun_adds_only_new_candidates_and_origins_kept_apart(
    uow_factory: Any, sitting: tuple[dict[str, Person], Any]
) -> None:
    persons, embedder = sitting
    hypotheses = hypotheses_for(persons)

    small = await BuildPool(uow_factory, embedder, k=3).run(hypotheses, existing=(), seed=1)
    existing = [JudgedItem.model_validate(i.model_dump()) for i in small.items]
    larger = await BuildPool(uow_factory, embedder, k=6).run(
        hypotheses, existing=existing, seed=1, existing_origins=small.origins
    )
    fresh = await BuildPool(uow_factory, embedder, k=6).run(hypotheses, existing=(), seed=1)

    def pairs(items: Any) -> set[tuple[str, Any]]:
        return {(i.hypothesis_id, i.passage_id) for i in items}

    assert not pairs(larger.items) & pairs(small.items)
    assert pairs(larger.items) | pairs(small.items) == pairs(fresh.items)
    # Which system proposed what: in the origins only, keyed by the opaque item ID.
    ranks = {origin.item_id: origin.ranks for origin in fresh.origins}
    assert set(ranks) == {i.item_id for i in fresh.items}
    systems = {system for item_ranks in ranks.values() for system in item_ranks}
    assert systems == {"lexical", f"dense:{embedder.model_id}", f"hybrid:{embedder.model_id}"}
    assert all(1 <= rank <= 6 for item_ranks in ranks.values() for rank in item_ranks.values())
    shown = "".join(dump_jsonl(fresh.items))
    for word in ("lexical", "dense", "hybrid", "rank"):
        assert word not in shown
    # Run again with everything known: nothing new, not even an origin.
    known = [*existing, *(JudgedItem.model_validate(i.model_dump()) for i in larger.items)]
    again = await BuildPool(uow_factory, embedder, k=6).run(
        hypotheses, existing=known, seed=1, existing_origins=[*small.origins, *larger.origins]
    )
    assert again.items == ()
    assert again.origins == ()


async def test_pool_refuses_unknown_persons_before_any_search(
    uow_factory: Any, sitting: tuple[dict[str, Person], Any]
) -> None:
    persons, embedder = sitting
    hypotheses = hypotheses_for(persons)
    unknown = [h.model_copy(update={"person_qid": "Q1"}) for h in hypotheses[:2]]

    with pytest.raises(NotFoundError, match="Q1"):
        await BuildPool(uow_factory, embedder, k=5).run([*hypotheses, *unknown], existing=())


@pytest.fixture
def commands_use_test_database(
    migrated_url: str, app_url: str, monkeypatch: pytest.MonkeyPatch
) -> pytest.MonkeyPatch:
    monkeypatch.setenv("PAROLES_DATABASE_URL", migrated_url)
    monkeypatch.setenv("PAROLES_APP_DATABASE_URL", app_url)
    return monkeypatch


async def test_cli_build_pool_appends_items_and_origins(
    uow_factory: Any,
    sitting: tuple[dict[str, Person], Any],
    commands_use_test_database: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    persons, embedder = sitting
    commands_use_test_database.setattr(eval_cli, "load_embedder", lambda *_, **__: embedder)
    dataset = tmp_path / "v1"
    dataset.mkdir()
    hypotheses = hypotheses_for(persons)
    (dataset / "hypotheses.jsonl").write_text("".join(dump_jsonl(hypotheses)), encoding="utf-8")

    def build(k: int) -> Any:
        command = ["eval", "build-pool", "--dataset", str(dataset), "--k", str(k), "--seed", "1"]
        return CliRunner().invoke(cli, command)

    first = await asyncio.to_thread(build, 3)
    assert first.exit_code == 0, first.output
    items = (dataset / "items.jsonl").read_text(encoding="utf-8").splitlines()
    origins = (dataset / "origins.jsonl").read_text(encoding="utf-8").splitlines()
    assert f"{len(items)} new candidates for {len(hypotheses)} hypotheses" in first.output
    assert len(origins) == len(items)

    second = await asyncio.to_thread(build, 6)
    assert second.exit_code == 0, second.output
    grown = (dataset / "items.jsonl").read_text(encoding="utf-8").splitlines()
    assert grown[: len(items)] == items  # appended, never rewritten
    fresh = await BuildPool(uow_factory, embedder, k=6).run(hypotheses, existing=(), seed=1)
    assert len(grown) == len(fresh.items)
