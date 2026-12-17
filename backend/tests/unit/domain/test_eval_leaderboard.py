# SPDX-License-Identifier: AGPL-3.0-or-later
"""The leaderboard of both tasks: a Position table next to the retrieval one (roadmap S10)."""

from datetime import UTC, datetime

from paroles.domain.eval_leaderboard import Result, render_leaderboard
from paroles.domain.eval_retrieval import (
    Interval,
    RetrievalConfig,
    RetrievalMetrics,
    RetrievalResult,
)
from paroles.domain.eval_stance import Measure, StanceConfig, StanceEvalResult, StanceMetrics
from paroles.domain.eval_topics import TopicsConfig, TopicsEvalResult, TopicsMetrics
from paroles.domain.eval_verification import (
    VerificationConfig,
    VerificationEvalResult,
    VerificationMetrics,
)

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


def topics(
    name: str, *, micro: float, cost: float = 0.0, arbiter: bool = False
) -> TopicsEvalResult:
    def measure(value: float) -> Measure:
        return Measure(value=value, low=value - 0.05, high=value + 0.05)

    return TopicsEvalResult(
        config=TopicsConfig(
            name=name,
            embedder="qwen3-embedding-0.6b",
            threshold=0.5,
            arbiter=arbiter,
            margin=0.05 if arbiter else 0.0,
        ),
        dataset="topics_v1",
        split="dev",
        split_sha256="0" * 64,
        git_revision="abc1234",
        run_at=DAY,
        systems={"method_version": "centroid-0123456789ab"},
        report=TopicsMetrics(
            passages=100,
            true_positives=60,
            false_positives=20,
            false_negatives=20,
            without_gold_topic=30,
            without_predicted_topic=25,
            metrics={"micro_f1": measure(micro), "macro_f1": measure(micro - 0.1)},
            per_topic=(),
            arbitrated=40 if arbiter else 0,
            cost_eur=cost,
        ),
    )


# S14
def test_the_leaderboard_has_a_topics_table() -> None:
    results: dict[str, RetrievalResult | StanceEvalResult | TopicsEvalResult] = {
        "lexical.json": retrieval("lexical"),
        "centroid.json": topics("centroid", micro=0.71),
        "arbiter.json": topics("centroid-arbiter", micro=0.78, cost=0.012, arbiter=True),
    }

    page = render_leaderboard(results)

    themes, search = page.split("## topics_v1 · dev")[1].split("## v1 · dev")
    assert "### Recherche" in search
    assert "### Thèmes" in themes
    assert "### Recherche" not in themes
    rows = {line.split(" | ")[0]: line for line in themes.splitlines() if line.startswith("| ")}
    assert "Micro-F1" in rows["| Configuration"]
    assert "**0.780** [0.730–0.830]" in rows["| centroid-arbiter"]  # best micro-F1
    assert "0.710 [0.660–0.760]" in rows["| centroid"]
    assert "0.610" in rows["| centroid"]  # macro-F1
    assert "30 / 25" in rows["| centroid"]  # passages without a theme: gold / predicted
    assert "**0.0000**" in rows["| centroid"]  # cheapest
    assert "0.0120" in rows["| centroid-arbiter"]
    assert "[JSON](arbiter.json)" in rows["| centroid-arbiter"]


def verification(name: str, rate: float, recall: float) -> VerificationEvalResult:
    def figure(value: float) -> Measure:
        return Measure(value=value, low=max(0.0, value - 0.05), high=value + 0.05)

    return VerificationEvalResult(
        config=VerificationConfig(name=name),
        dataset="verification_text_v1",
        split="dev",
        split_sha256="0" * 64,
        git_revision="abc1234",
        run_at=DAY,
        systems={"method_version": "verbatim/1"},
        report=VerificationMetrics(
            cases=300,
            metrics={
                "false_positive_rate": figure(rate),
                "in_scope_recall": figure(recall),
                "recall": figure(recall / 2),
                "review_share": figure(0.4),
                "agreement": figure(0.8),
            },
            per_category=(),
            safety_count=7,
            false_positives=(),
            known_limit_passes=(),
        ),
        misses=(),
    )


def test_the_leaderboard_has_a_verification_table() -> None:
    results: dict[str, Result] = {
        "strict.json": verification("strict", rate=0.0, recall=0.85),
        "loose.json": verification("loose", rate=0.02, recall=0.95),
    }

    page = render_leaderboard(results)

    section = page.split("## verification_text_v1 · dev")[1]
    assert "### Vérification" in section
    rows = {line.split(" | ")[0]: line for line in section.splitlines() if line.startswith("| ")}
    assert "Faux positifs (cas écrits)" in rows["| Configuration"]
    assert "**0.000** [0.000–0.050]" in rows["| strict"]  # the lowest false positive rate
    assert "**0.950** [0.900–1.000]" in rows["| loose"]  # the highest in-scope recall
    assert "| 7 |" in rows["| strict"]  # what a reader could be shown wrongly
    assert "[JSON](loose.json)" in rows["| loose"]
