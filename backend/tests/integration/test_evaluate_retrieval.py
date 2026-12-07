# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rankings of each evaluated system on the synthetic sitting (roadmap S09).

Fake embedder and fake reranker; fictional persons (``tests/fixtures/search/README.md``).
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.application.evaluate_retrieval import EvaluateRetrieval
from paroles.application.search_passages import SearchPassages
from paroles.domain.errors import ConfigurationError, NotFoundError
from paroles.domain.eval_retrieval import RetrievalConfig, measure_retrieval
from paroles.domain.search import SearchFilters

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "search"


def config(retriever: str, **values: Any) -> RetrievalConfig:
    if retriever != "lexical":
        values.setdefault("embedder", "hashing")
    return RetrievalConfig(name=retriever, retriever=retriever, ks=[5, 10], **values)


def fixture_rows(name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (FIXTURES / name).read_text(encoding="utf-8").splitlines()]


async def person_of(uow_factory: Any, qid: str) -> Any:
    async with uow_factory() as uow:
        return await uow.persons.get_by_wikidata_qid(qid)


# T24
async def test_lexical_config_ranks_by_full_text_only(uow_factory: Any, sitting: Any) -> None:
    hypotheses = sitting.hypotheses(4)

    run = await EvaluateRetrieval(uow_factory, config("lexical")).run(hypotheses)

    assert set(run.rankings) == {h.id for h in hypotheses}
    for hypothesis in hypotheses:
        person = await person_of(uow_factory, hypothesis.person_qid)
        async with uow_factory() as uow:
            expected = await uow.lexical_index.search(
                person.id, hypothesis.text, SearchFilters(), limit=10
            )
        assert run.rankings[hypothesis.id] == tuple(expected)
        assert run.rankings[hypothesis.id]


# T25
async def test_dense_config_ranks_by_vectors_and_refuses_another_model_than_the_index(
    uow_factory: Any, sitting: Any, hashing_embedder: Any
) -> None:
    hypotheses = sitting.hypotheses(3)
    embedder = sitting.embedder

    run = await EvaluateRetrieval(uow_factory, config("dense"), embedder=embedder).run(hypotheses)

    for hypothesis in hypotheses:
        person = await person_of(uow_factory, hypothesis.person_qid)
        async with uow_factory() as uow:
            expected = await uow.vector_index.search(
                person.id,
                embedder.model_id,
                embedder.embed_query(hypothesis.text),
                SearchFilters(),
                limit=10,
            )
        assert run.rankings[hypothesis.id] == tuple(expected)
        assert len(expected) == 10
    other = hashing_embedder("test/other@1")
    with pytest.raises(ConfigurationError, match="test/other@1") as refused:
        await EvaluateRetrieval(uow_factory, config("dense"), embedder=other).run(hypotheses)
    # Review fix I: the hint fits `eval retrieval`, which takes its embedder from the config.
    assert "paroles index embed --model hashing --replace" in str(refused.value)
    assert "PAROLES_EMBEDDER" not in str(refused.value)
    with pytest.raises(ConfigurationError, match="embedder"):
        EvaluateRetrieval(uow_factory, config("dense"))


# T26
async def test_hybrid_ranking_equals_search_passages_at_depth_max_k(
    uow_factory: Any, sitting: Any
) -> None:
    hypotheses = sitting.hypotheses(3)
    embedder = sitting.embedder

    run = await EvaluateRetrieval(
        uow_factory, config("hybrid", candidates=40), embedder=embedder
    ).run(hypotheses)

    for hypothesis in hypotheses:
        person = await person_of(uow_factory, hypothesis.person_qid)
        hits = await SearchPassages(uow_factory, embedder, candidates=40).run(
            person.id, hypothesis.text, SearchFilters(), limit=10
        )
        assert run.rankings[hypothesis.id] == tuple(hit.passage.id for hit in hits)


# T27
async def test_hybrid_with_reranker_uses_its_order(
    uow_factory: Any, sitting: Any, overlap_reranker: Any
) -> None:
    hypotheses = sitting.hypotheses(3)
    embedder, reranker = sitting.embedder, overlap_reranker()
    reranked = config("hybrid", reranker="overlap", rerank_depth=8)

    run = await EvaluateRetrieval(uow_factory, reranked, embedder=embedder, reranker=reranker).run(
        hypotheses
    )

    for hypothesis in hypotheses:
        person = await person_of(uow_factory, hypothesis.person_qid)
        hits = await SearchPassages(
            uow_factory, embedder, reranker=overlap_reranker(), rerank_depth=8
        ).run(person.id, hypothesis.text, SearchFilters(), limit=10)
        assert run.rankings[hypothesis.id] == tuple(hit.passage.id for hit in hits)
    assert {query for query, _ in reranker.calls} == {h.text for h in hypotheses}
    assert run.systems == {
        "embedder": embedder.model_id,
        "reranker": reranker.model_id,
    }
    with pytest.raises(ConfigurationError, match="reranker"):
        EvaluateRetrieval(uow_factory, reranked, embedder=embedder)


# T28
async def test_each_hypothesis_gets_its_latency_from_the_clock(
    uow_factory: Any, sitting: Any
) -> None:
    hypotheses = sitting.hypotheses(3)
    readings = iter([0.0, 1.0, 3.0, 6.0, 10.0, 15.0])
    calls: list[float] = []

    def clock() -> float:
        calls.append(reading := next(readings))
        return reading

    run = await EvaluateRetrieval(uow_factory, config("lexical"), clock=clock).run(hypotheses)

    assert [run.latencies[h.id] for h in hypotheses] == [1.0, 3.0, 5.0]
    assert len(calls) == 6  # two readings per hypothesis; the warm-up is not timed


# T29
async def test_unknown_person_is_refused_before_any_search(
    uow_factory: Any, sitting: Any, overlap_reranker: Any
) -> None:
    hypotheses = sitting.hypotheses(2)
    unknown = hypotheses[1].model_copy(update={"id": "v1-999", "person_qid": "Q1"})
    reranker = overlap_reranker()
    reranked = config("hybrid", reranker="overlap")

    with pytest.raises(NotFoundError, match="Q1"):
        await EvaluateRetrieval(
            uow_factory, reranked, embedder=sitting.embedder, reranker=reranker
        ).run([*hypotheses, unknown])
    assert reranker.calls == []


# T30
async def test_fixture_lexical_queries_reach_recall_at_5_of_one(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    hypotheses = sitting.hypotheses(kind="lexical")
    queries = [q for q in fixture_rows("queries.jsonl") if q["kind"] == "lexical"]
    corpus = {row["key"]: row["text"] for row in fixture_rows("corpus.jsonl")}
    async with session_factory() as session:
        passages = (await session.execute(text("SELECT id, text FROM passage"))).all()

    def relevant(passage_text: str, keys: list[str]) -> bool:
        """The passage holds a whole sentence of an expected text (some straddle statements)."""
        sentences = [s for key in keys for s in re.split(r"(?<=[.!?])\s+", corpus[key])]
        return any(sentence in passage_text for sentence in sentences)

    # The passages of each expected text: graded 2, nothing else judged.
    qrels = {
        hypothesis.id: {
            passage_id: 2
            for passage_id, passage_text in passages
            if relevant(passage_text, query["expected"])
        }
        for hypothesis, query in zip(hypotheses, queries, strict=True)
    }
    assert all(qrels.values())
    hybrid = config("hybrid", resamples=20)

    run = await EvaluateRetrieval(uow_factory, hybrid, embedder=sitting.embedder).run(hypotheses)
    report = measure_retrieval(hybrid, run.rankings, qrels, run.latencies)

    assert report.evaluated == len(hypotheses) == 12
    assert report.metrics["recall@5"].value == pytest.approx(1.0)
    assert report.metrics["mrr"].value > 0.5
