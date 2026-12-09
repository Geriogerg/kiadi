# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pool of candidate passages to annotate (roadmap S08, docs/07-evaluation.md §7.1).

Synthetic corpus of fictional persons (``tests/fixtures/search/README.md``), fake embedder,
as the application role.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.application.build_pool import BuildPool
from paroles.application.passage_context import PassageContexts
from paroles.application.search_passages import SearchPassages
from paroles.cli import eval as eval_cli
from paroles.cli.main import app as cli
from paroles.domain.entities import Person
from paroles.domain.enums import (
    SourceKind,
)
from paroles.domain.errors import NotFoundError
from paroles.domain.eval_retrieval import HEADLINE_K
from paroles.domain.eval_set import JudgedItem, dump_jsonl
from paroles.domain.ids import PassageId, StatementId
from paroles.domain.search import SearchFilters

pytestmark = pytest.mark.integration

SOURCE_URL = "https://exemple.example/seance/1"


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
async def test_pool_is_union_dedup_shuffled_with_snapshots(uow_factory: Any, sitting: Any) -> None:
    persons, embedder = sitting.persons, sitting.embedder
    hypotheses = sitting.hypotheses(6)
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


# R11: the annotator reads what the classifier reads, a missing context included.
async def test_pool_items_and_classifier_read_the_same_context(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    person = sitting.persons["A"]
    async with session_factory() as session:
        # Someone out of the registry speaks just before the second statement of A.
        gap = await session.scalar(
            text(
                "SELECT id FROM statement WHERE person_id = :person ORDER BY start_ms OFFSET 1"
                " LIMIT 1"
            ),
            {"person": person.id},
        )
        await session.execute(
            text("UPDATE statement SET start_ms = start_ms + 500 WHERE id = :id"), {"id": gap}
        )
        await session.commit()

    # k above the passages of A: every passage of A is a candidate.
    pool = await BuildPool(uow_factory, sitting.embedder, k=200).run(
        sitting.hypotheses(1), existing=(), seed=1
    )
    async with uow_factory() as uow:
        passages = await uow.passages.get_many([item.passage_id for item in pool.items])
        after_gap = (await uow.passages.list_for_statement(StatementId(gap)))[0]
    inputs = await PassageContexts(uow_factory).inputs(list(passages.values()))

    read = {item.passage_id: (item.context_before, item.context_after) for item in pool.items}
    assert read == {
        passage_id: (given.context_before, given.context_after)
        for passage_id, given in inputs.items()
    }
    assert read[after_gap.id][0] == ()


# 13
async def test_pool_rerun_adds_only_new_candidates_and_origins_kept_apart(
    uow_factory: Any, sitting: Any
) -> None:
    embedder = sitting.embedder
    hypotheses = sitting.hypotheses(6)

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


# S09 T39
async def test_pool_with_reranker_adds_its_ranking_to_origins(
    uow_factory: Any, sitting: Any, overlap_reranker: Any
) -> None:
    embedder = sitting.embedder
    hypotheses = sitting.hypotheses(4)
    reranker = overlap_reranker()
    system = f"hybrid:{embedder.model_id}+rerank:{reranker.model_id}"

    plain = await BuildPool(uow_factory, embedder, k=3).run(hypotheses, existing=(), seed=1)
    pool = await BuildPool(uow_factory, embedder, k=3, reranker=reranker).run(
        hypotheses, existing=(), seed=1
    )

    assert all(system not in origin.ranks for origin in plain.origins)
    ranks = {origin.item_id: origin.ranks for origin in pool.origins}
    by_item = {item.item_id: item for item in pool.items}
    by_qid = {str(p.wikidata_qid): p for p in sitting.persons.values()}
    for hypothesis in hypotheses:
        hits = await SearchPassages(uow_factory, embedder, reranker=overlap_reranker()).run(
            by_qid[hypothesis.person_qid].id, hypothesis.text, SearchFilters(), limit=3
        )
        reranked = {
            by_item[item_id].passage_id: item_ranks[system]
            for item_id, item_ranks in ranks.items()
            if system in item_ranks and by_item[item_id].hypothesis_id == hypothesis.id
        }
        assert reranked == {hit.passage.id: rank for rank, hit in enumerate(hits, start=1)}
    # Passages only the reranker proposed join the pool.
    assert {(i.hypothesis_id, i.passage_id) for i in plain.items} < {
        (i.hypothesis_id, i.passage_id) for i in pool.items
    }


async def test_pool_refuses_unknown_persons_before_any_search(
    uow_factory: Any, sitting: Any
) -> None:
    embedder = sitting.embedder
    hypotheses = sitting.hypotheses(6)
    unknown = [h.model_copy(update={"person_qid": "Q1"}) for h in hypotheses[:2]]

    with pytest.raises(NotFoundError, match="Q1"):
        await BuildPool(uow_factory, embedder, k=5).run([*hypotheses, *unknown], existing=())


# R13: the headline metric is recall@20, so the pool is judged down to rank 20 of each system.
async def test_the_pool_goes_as_deep_as_the_headline_metric(uow_factory: Any, sitting: Any) -> None:
    hypotheses = sitting.hypotheses(2)
    by_qid = {str(p.wikidata_qid): p for p in sitting.persons.values()}

    pool = await BuildPool(uow_factory, sitting.embedder).run(hypotheses, existing=())

    for hypothesis in hypotheses:
        person = by_qid[hypothesis.person_qid]
        pooled = {i.passage_id for i in pool.items if i.hypothesis_id == hypothesis.id}
        deep = await systems_top(uow_factory, sitting.embedder, person, hypothesis.text, HEADLINE_K)
        shallow = await systems_top(uow_factory, sitting.embedder, person, hypothesis.text, 10)
        assert pooled == deep
        assert shallow < deep


async def test_the_cli_pool_goes_as_deep_as_the_headline_metric(
    uow_factory: Any,
    sitting: Any,
    commands_use_test_database: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    commands_use_test_database.setattr(eval_cli, "load_embedder", lambda *_, **__: sitting.embedder)
    dataset = tmp_path / "v1"
    dataset.mkdir()
    hypotheses = sitting.hypotheses(2)
    (dataset / "hypotheses.jsonl").write_text("".join(dump_jsonl(hypotheses)), encoding="utf-8")

    command = ["eval", "build-pool", "--dataset", str(dataset), "--seed", "1"]
    result = await asyncio.to_thread(CliRunner().invoke, cli, command)

    assert result.exit_code == 0, result.output
    items = (dataset / "items.jsonl").read_text(encoding="utf-8").splitlines()
    deep = await BuildPool(uow_factory, sitting.embedder, k=HEADLINE_K).run(hypotheses, existing=())
    assert len(items) == len(deep.items)


async def test_cli_build_pool_appends_items_and_origins(
    uow_factory: Any,
    sitting: Any,
    commands_use_test_database: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    embedder = sitting.embedder
    commands_use_test_database.setattr(eval_cli, "load_embedder", lambda *_, **__: embedder)
    dataset = tmp_path / "v1"
    dataset.mkdir()
    hypotheses = sitting.hypotheses(6)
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


# Review fix E: the CLI wires --reranker, and a configured reranker is not used without it.
async def test_cli_build_pool_adds_the_reranked_system_only_with_the_option(
    sitting: Any,
    commands_use_test_database: pytest.MonkeyPatch,
    overlap_reranker: Any,
    tmp_path: Path,
) -> None:
    embedder = sitting.embedder
    reranker = overlap_reranker()
    asked: list[str | None] = []

    def load(*_: Any, name: str | None = None, **__: Any) -> Any:
        asked.append(name)
        return None if name in (None, "none") else reranker

    commands_use_test_database.setattr(eval_cli, "load_embedder", lambda *_, **__: embedder)
    commands_use_test_database.setattr(eval_cli, "load_reranker", load)
    # Even once a reranker is switched on for the search, the pool only uses one when asked.
    commands_use_test_database.setenv("PAROLES_RERANKER", "bge-reranker-v2-m3")
    dataset = tmp_path / "v1"
    dataset.mkdir()
    hypotheses = sitting.hypotheses(3)
    (dataset / "hypotheses.jsonl").write_text("".join(dump_jsonl(hypotheses)), encoding="utf-8")
    system = f"hybrid:{embedder.model_id}+rerank:{reranker.model_id}"

    def build(*options: str) -> Any:
        command = ["eval", "build-pool", "--dataset", str(dataset), "--k", "3", *options]
        return CliRunner().invoke(cli, command)

    def systems() -> set[str]:
        lines = (dataset / "origins.jsonl").read_text(encoding="utf-8").splitlines()
        return {name for line in lines for name in json.loads(line)["ranks"]}

    plain = await asyncio.to_thread(build)
    assert plain.exit_code == 0, plain.output
    assert system not in systems()
    reranked = await asyncio.to_thread(build, "--reranker", "bge-reranker-v2-m3")
    assert reranked.exit_code == 0, reranked.output
    assert system in systems()
    assert asked == ["none", "bge-reranker-v2-m3"]
