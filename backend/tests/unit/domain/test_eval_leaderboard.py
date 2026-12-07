# SPDX-License-Identifier: AGPL-3.0-or-later
"""The leaderboard of both tasks: a Position table next to the retrieval one (roadmap S10)."""

from datetime import UTC, datetime

from paroles.domain.eval_leaderboard import render_leaderboard
from paroles.domain.eval_retrieval import (
    Interval,
    RetrievalConfig,
    RetrievalMetrics,
    RetrievalResult,
)
from paroles.domain.eval_stance import Measure, StanceConfig, StanceEvalResult, StanceMetrics

DAY = datetime(2027, 1, 10, tzinfo=UTC)


def retrieval(name: str, split: str = "dev") -> RetrievalResult:
    value = Interval(value=0.6, low=0.55, high=0.65)
    return RetrievalResult(
        config=RetrievalConfig(name=name, retriever="lexical"),
        dataset="v1",
        split=split,
        split_sha256="0" * 64,
        git_revision="abc1234",
        run_at=DAY,
        systems={},
        report=RetrievalMetrics(
            hypotheses=1,
            evaluated=1,
            without_relevant=(),
            metrics={"recall@20": value},
            latency_ms={},
            per_hypothesis=(),
        ),
    )


def stance(
    name: str,
    *,
    macro: float,
    flip: float,
    cost: float,
    split: str = "dev",
    run_at: datetime = DAY,
) -> StanceEvalResult:
    def measure(value: float) -> Measure:
        return Measure(value=value, low=value - 0.05, high=value + 0.05)

    return StanceEvalResult(
        config=StanceConfig(name=name, classifier="majority", majority_label="nuanced"),
        dataset="v1",
        split=split,
        split_sha256="0" * 64,
        git_revision="def5678",
        run_at=run_at,
        systems={"engine": "majority", "engine_version": "majority@1", "prompt_version": "x"},
        report=StanceMetrics(
            cases=40,
            hypotheses=8,
            errors=1,
            metrics={"macro_f1": measure(macro), "critical_flip_rate": measure(flip)},
            per_class={},
            confusion={},
            flags={},
            cost_eur=cost * 2,
            cost_per_search_eur=cost,
            latency_ms={"p95": measure(900.0)},
            per_case=(),
        ),
    )


# S10-T42
def test_a_position_table_follows_the_retrieval_table_of_its_split() -> None:
    results: dict[str, RetrievalResult | StanceEvalResult] = {
        "lexical.json": retrieval("lexical"),
        "old-small.json": stance(
            "mistral-small", macro=0.9, flip=0.0, cost=0.01, run_at=datetime(2027, 1, 1, tzinfo=UTC)
        ),
        "small.json": stance("mistral-small", macro=0.74, flip=0.02, cost=0.004),
        "nli.json": stance("nli", macro=0.41, flip=0.11, cost=0.0),
        "test-small.json": stance("mistral-small", macro=0.7, flip=0.01, cost=0.004, split="test"),
    }

    page = render_leaderboard(results)

    assert page == render_leaderboard(dict(reversed(results.items())))
    dev, test = page.split("## v1 · test")
    search, position = dev.split("### Position")
    assert "### Recherche" in search
    assert "lexical" in search
    assert "old-small.json" not in page  # replaced by the newer run of the same config
    rows = {line.split(" | ")[0]: line for line in position.splitlines() if line.startswith("| ")}
    assert "Macro-F1" in rows["| Configuration"]
    assert "Inversions critiques" in rows["| Configuration"]
    assert "**0.740** [0.690–0.790]" in rows["| mistral-small"]  # best macro-F1
    assert "**0.020**" in rows["| mistral-small"]  # fewest flips
    assert "**0.0000**" in rows["| nli"]  # cheapest search
    assert "[JSON](small.json)" in rows["| mistral-small"]
    assert "### Recherche" not in test
    assert "### Position" in test
    assert "test-small.json" in test
