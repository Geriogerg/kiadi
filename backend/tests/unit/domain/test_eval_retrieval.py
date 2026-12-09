# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retrieval evaluation: configs, qrels, report, reranker verdict, leaderboard (S09)."""

import math
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from paroles.domain.enums import SourceKind
from paroles.domain.errors import InvariantViolationError
from paroles.domain.eval_leaderboard import render_leaderboard
from paroles.domain.eval_retrieval import (
    Interval,
    RetrievalConfig,
    RetrievalMetrics,
    RetrievalResult,
    measure_retrieval,
    qrels_from_items,
    reranker_verdict,
)
from paroles.domain.eval_set import EvalSetError, JudgedItem, Label, Relevance


def p(n: int) -> UUID:
    return UUID(int=n)


# T10
def test_config_requires_an_embedder_for_dense_and_hybrid_only() -> None:
    hybrid = RetrievalConfig(name="h", retriever="hybrid", embedder="qwen3-embedding-0.6b")
    assert hybrid.ks == (5, 10, 20, 50)
    assert hybrid.depth == 50
    assert hybrid.reranker is None
    assert RetrievalConfig(name="l", retriever="lexical").embedder is None

    for bad in [
        {"retriever": "dense"},
        {"retriever": "hybrid"},
        {"retriever": "lexical", "embedder": "bge-m3"},
        {"retriever": "dense", "embedder": "bge-m3", "reranker": "bge-reranker-v2-m3"},
        {"retriever": "lexical", "ks": [5, 5]},
        {"retriever": "lexical", "ks": [0, 5]},
        {"retriever": "lexical", "ks": []},
        {"retriever": "lexical", "min_relevance": 0},
        {"retriever": "lexical", "unknown": 1},
        {"retriever": "vectors", "embedder": "bge-m3"},
    ]:
        with pytest.raises(ValidationError):
            RetrievalConfig(name="x", **bad)


def test_config_sorts_its_ks_and_names_are_slugs() -> None:
    config = RetrievalConfig(name="lexical-1", retriever="lexical", ks=[20, 5])

    assert config.ks == (5, 20)
    with pytest.raises(ValidationError):
        RetrievalConfig(name="Bad Name", retriever="lexical")


def item(hypothesis: str, passage: int, relevance: int | None) -> JudgedItem:
    gold = None
    if relevance is not None:
        stance = None if relevance == 0 else "supports"
        gold = Label(relevance=Relevance(relevance), stance=stance)
    return JudgedItem(
        item_id=f"i-{passage:012x}",
        hypothesis_id=hypothesis,
        person_qid="Q1",
        passage_id=p(passage),
        statement_id=p(1000 + passage),
        segmenter_version="s@1",
        text="Texte synthétique.",
        source_url="https://exemple.example/1",
        source_kind=SourceKind.PARLIAMENT_RECORD,
        gold=gold,
    )


# T11
def test_qrels_come_from_gold_labels_of_the_split_items() -> None:
    qrels = qrels_from_items([item("h1", 1, 2), item("h1", 2, 0), item("h2", 3, 1)])

    assert qrels == {"h1": {p(1): 2, p(2): 0}, "h2": {p(3): 1}}
    with pytest.raises(EvalSetError, match="i-000000000004"):
        qrels_from_items([item("h1", 1, 2), item("h1", 4, None)])


# T12
def test_report_averages_over_hypotheses_with_relevant_passages() -> None:
    config = RetrievalConfig(name="l", retriever="lexical", ks=[5, 10, 20], resamples=50)
    rankings = {"h1": [p(3), p(1), p(4), p(2)], "h2": [p(5)], "h3": [p(7)]}
    qrels = {"h1": {p(1): 2, p(2): 1, p(3): 0}, "h2": {p(5): 2}, "h3": {p(6): 0}}
    latencies = {"h1": 0.1, "h2": 0.2, "h3": 0.6}

    report = measure_retrieval(config, rankings, qrels, latencies)

    h1_ndcg = (2 / math.log2(3) + 1 / math.log2(5)) / (2 + 1 / math.log2(3))
    assert report.hypotheses == 3
    assert report.evaluated == 2
    assert report.without_relevant == ("h3",)
    means = {name: estimate.value for name, estimate in report.metrics.items()}
    assert means == pytest.approx(
        {
            "recall@5": 1.0,
            "recall@10": 1.0,
            "recall@20": 1.0,
            "precision@5": 0.3,
            "precision@10": 0.15,
            "ndcg@10": (h1_ndcg + 1) / 2,
            "mrr": 0.75,
            "judged@10": 0.875,
            "judged@20": 0.875,
        }
    )
    assert report.latency_ms["p50"].value == pytest.approx(200)
    assert report.latency_ms["p95"].value == pytest.approx(560)
    for estimate in [*report.metrics.values(), *report.latency_ms.values()]:
        assert estimate.low <= estimate.value + 1e-9
        assert estimate.value <= estimate.high + 1e-9
    h1 = next(h for h in report.per_hypothesis if h.hypothesis_id == "h1")
    assert h1.ranking == (p(3), p(1), p(4), p(2))
    assert h1.relevant == 2
    assert h1.latency_ms == pytest.approx(100)
    assert h1.metrics["mrr"] == pytest.approx(0.5)
    h3 = next(h for h in report.per_hypothesis if h.hypothesis_id == "h3")
    assert h3.metrics == {}


def test_report_needs_a_ranking_and_a_latency_for_every_hypothesis() -> None:
    config = RetrievalConfig(name="l", retriever="lexical")
    with pytest.raises(InvariantViolationError, match="h2"):
        measure_retrieval(config, {"h1": [p(1)]}, {"h1": {p(1): 2}, "h2": {}}, {"h1": 0.1})


def result(
    name: str,
    *,
    ndcg: float = 0.5,
    recall: float = 0.6,
    p95_ms: float = 1000.0,
    run_at: datetime = datetime(2027, 1, 10, tzinfo=UTC),
    reranker: str | None = None,
    embedder: str | None = "qwen3-embedding-0.6b",
    retriever: str = "hybrid",
    split: str = "dev",
    dataset: str = "v1",
    min_relevance: int = 1,
    empty: bool = False,
) -> RetrievalResult:
    def interval(value: float) -> Interval:
        return Interval(value=value, low=value - 0.05, high=value + 0.05)

    config: dict[str, Any] = {
        "name": name,
        "retriever": retriever,
        "min_relevance": min_relevance,
    }
    if retriever != "lexical":
        config["embedder"] = embedder
    if reranker:
        config["reranker"] = reranker
    return RetrievalResult(
        config=RetrievalConfig(**config),
        dataset=dataset,
        split=split,
        split_sha256="0" * 64,
        git_revision="abc1234",
        run_at=run_at,
        systems={},
        report=RetrievalMetrics(
            hypotheses=10,
            evaluated=9,
            without_relevant=("h10",),
            metrics={}
            if empty
            else {
                "recall@20": interval(recall),
                "ndcg@10": interval(ndcg),
                "precision@5": interval(0.3),
                "mrr": interval(0.7),
                "judged@10": interval(0.9),
            },
            latency_ms={"p50": interval(p95_ms / 2), "p95": interval(p95_ms)},
            per_hypothesis=(),
        ),
    )


# R13
def test_judged_is_reported_to_the_depth_of_the_headline_recall() -> None:
    config = RetrievalConfig(name="l", retriever="lexical", ks=[20], resamples=10)
    ranking = [p(n) for n in range(1, 21)]
    qrels = {"h1": {p(n): 1 for n in range(1, 11)}}

    report = measure_retrieval(config, {"h1": ranking}, qrels, {"h1": 0.1})

    assert report.metrics["judged@10"].value == pytest.approx(1.0)
    assert report.metrics["judged@20"].value == pytest.approx(0.5)


def test_the_leaderboard_shows_judged_at_20() -> None:
    page = render_leaderboard({"a.json": result("hybrid")})

    header = next(line for line in page.splitlines() if line.startswith("| Configuration"))
    assert "judged@20" in header


# T13
def test_reranker_verdict_needs_two_ndcg_points_and_p95_under_3s() -> None:
    base = result("hybrid", ndcg=0.50)

    kept = reranker_verdict(base, result("rr", ndcg=0.52, p95_ms=2900, reranker="bge"))
    small = reranker_verdict(base, result("rr", ndcg=0.519, p95_ms=2900, reranker="bge"))
    slow = reranker_verdict(base, result("rr", ndcg=0.60, p95_ms=3000, reranker="bge"))

    assert kept.kept
    assert kept.ndcg_gain == pytest.approx(0.02)
    assert not small.kept
    assert "nDCG@10" in small.reason
    assert not slow.kept
    assert "p95" in slow.reason


# T14
def test_leaderboard_shows_latest_result_per_config_with_best_in_bold() -> None:
    older = datetime(2027, 1, 1, tzinfo=UTC)
    results = {
        "2027-01-01_abc1234_hybrid.json": result("hybrid", ndcg=0.9, run_at=older),
        "2027-01-10_abc1234_hybrid.json": result("hybrid", ndcg=0.50, p95_ms=400),
        "2027-01-10_abc1234_lexical.json": result(
            "lexical", retriever="lexical", recall=0.4, ndcg=0.40, p95_ms=50
        ),
        "2027-01-10_abc1234_rerank.json": result(
            "rerank", reranker="bge-reranker-v2-m3", ndcg=0.55, p95_ms=2500
        ),
        "2027-01-10_abc1234_lexical-test.json": result(
            "lexical", retriever="lexical", split="test"
        ),
    }

    page = render_leaderboard(results)

    assert page == render_leaderboard(dict(reversed(results.items())))
    assert "2027-01-01_abc1234_hybrid.json" not in page  # replaced by a newer run
    dev, test = page.split("## v1 · test")
    assert "## v1 · dev" in dev
    rows = {line.split("|")[1].strip(): line for line in dev.splitlines() if line.startswith("| ")}
    assert "**0.550**" in rows["rerank"]  # best nDCG@10
    assert "**0.600**" in rows["hybrid"]  # best recall@20 (tied with rerank)
    assert "**0.600**" in rows["rerank"]
    assert "**50**" in rows["lexical"]  # lowest p95
    assert "0.400" in rows["lexical"]
    assert "**0.400**" not in rows["lexical"]
    assert "(2027-01-10_abc1234_lexical.json)" in rows["lexical"]
    assert "rerank" in dev.split("Reranker")[-1]
    assert "+0.050" in dev
    assert "conservé" in dev
    assert "lexical" in test


def test_leaderboard_without_results_says_so() -> None:
    page = render_leaderboard({})

    assert page.startswith("# ")
    assert "Aucun résultat" in page


# Review fix C
def test_leaderboard_renders_runs_without_any_evaluable_hypothesis() -> None:
    results = {
        "a.json": result("hybrid", empty=True),
        "b.json": result("rerank", reranker="bge-reranker-v2-m3", empty=True),
    }

    page = render_leaderboard(results)
    verdict = reranker_verdict(results["a.json"], results["b.json"])

    assert not verdict.kept
    assert "nDCG@10" in verdict.reason
    assert "non retenu" in page
    assert "| hybrid | – |" in page


# Review fix D
def test_leaderboard_separates_configs_of_different_relevance_thresholds() -> None:
    results = {
        "a.json": result("hybrid", recall=0.60),
        "b.json": result("hybrid-direct", recall=0.85, min_relevance=2),
    }

    page = render_leaderboard(results)

    loose, strict = page.split("## v1 · dev · pertinent si grade ≥ 2")
    assert "## v1 · dev" in loose
    assert "**0.600**" in loose
    assert "hybrid-direct" not in loose
    assert "**0.850**" in strict
