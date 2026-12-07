# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retrieval evaluation (roadmap S09, docs/07-evaluation.md §7.2–7.4, ADR-0016).

A config names one system (full text, vectors or hybrid, with or without a reranker). It ranks
the passages of the person of each hypothesis of a split; the rankings are measured against the
gold relevance of that split's items (never ``qrels.jsonl``, which the lock does not cover).

Quality metrics are averaged over the hypotheses that have at least one relevant passage; the
others are counted apart. Latency covers every hypothesis. Each figure carries a percentile
bootstrap interval over hypotheses.
"""

import functools
import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from paroles.domain.errors import InvariantViolationError
from paroles.domain.eval_set import EvalSetError, JudgedItem
from paroles.domain.ir_metrics import (
    bootstrap,
    ndcg_at,
    percentile,
    precision_at,
    recall_at,
    reciprocal_rank,
)

NDCG_K = 10
JUDGED_K = 10
MAX_PRECISION_K = 10
# The bar a reranker must clear to be switched on (ADR-0004): nDCG@10 and CPU latency.
RERANKER_MIN_NDCG_GAIN = 0.02
RERANKER_MAX_P95_MS = 3000.0

ConfigName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,59}$")]


class Retriever(StrEnum):
    LEXICAL = "lexical"
    DENSE = "dense"
    HYBRID = "hybrid"


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RetrievalConfig(_Record):
    """One system to evaluate, read from ``evals/configs/<name>.yaml``.

    ``embedder`` and ``reranker`` are names of models (as in the settings). Rankings are
    ``depth`` passages long, the largest of ``ks``. A reranker reorders the first
    ``rerank_depth`` passages of the hybrid ranking.
    """

    name: ConfigName
    retriever: Retriever
    embedder: str | None = None
    reranker: str | None = None
    ks: tuple[Annotated[int, Field(ge=1)], ...] = Field(default=(5, 10, 20, 50), min_length=1)
    candidates: int = Field(default=100, ge=1)
    rerank_depth: int = Field(default=50, ge=1)
    min_relevance: int = Field(default=1, ge=1, le=2)
    resamples: int = Field(default=1000, ge=1)
    seed: int = 42

    @field_validator("ks")
    @classmethod
    def _unique_sorted(cls, ks: tuple[int, ...]) -> tuple[int, ...]:
        if len(set(ks)) != len(ks):
            raise ValueError("each k must be given once")
        return tuple(sorted(ks))

    @model_validator(mode="after")
    def _models_fit_the_retriever(self) -> Self:
        if self.retriever is Retriever.LEXICAL and self.embedder is not None:
            raise ValueError("a lexical retriever uses no embedder")
        if self.retriever is not Retriever.LEXICAL and self.embedder is None:
            raise ValueError(f"a {self.retriever} retriever needs an embedder")
        if self.reranker is not None and self.retriever is not Retriever.HYBRID:
            raise ValueError("a reranker reorders the hybrid ranking only")
        return self

    @property
    def depth(self) -> int:
        return self.ks[-1]

    def baseline_key(self) -> tuple[object, ...]:
        """What a reranked config shares with the config it is compared to (no reranker)."""
        return (self.retriever, self.embedder, self.candidates, self.ks, self.min_relevance)


class Interval(_Record):
    """A figure and its 95 % bootstrap interval."""

    value: float
    low: float
    high: float


class HypothesisResult(_Record):
    """The ranking of one hypothesis and its metrics (none without a relevant passage)."""

    hypothesis_id: str
    ranking: tuple[UUID, ...]
    relevant: int
    latency_ms: float
    metrics: dict[str, float]


class RetrievalMetrics(_Record):
    hypotheses: int
    evaluated: int
    without_relevant: tuple[str, ...]
    metrics: dict[str, Interval]
    latency_ms: dict[str, Interval]
    per_hypothesis: tuple[HypothesisResult, ...]


class RetrievalResult(_Record):
    """One run, as written to ``evals/results/<date>_<revision>_<config>.json``.

    ``systems`` holds the exact models and prompt versions that ran.
    """

    task: Literal["retrieval"] = "retrieval"
    config: RetrievalConfig
    dataset: str
    split: Literal["dev", "test"]
    split_sha256: str
    git_revision: str
    run_at: AwareDatetime
    systems: dict[str, str]
    report: RetrievalMetrics


def qrels_from_items(items: Iterable[JudgedItem]) -> dict[str, dict[UUID, int]]:
    """Graded relevance of each passage, per hypothesis, from the gold labels of the items.

    Raises:
        EvalSetError: Naming the items without a gold label.
    """
    qrels: dict[str, dict[UUID, int]] = defaultdict(dict)
    missing: list[str] = []
    for item in items:
        if item.gold is None:
            missing.append(item.item_id)
            continue
        qrels[item.hypothesis_id][item.passage_id] = int(item.gold.relevance)
    if missing:
        raise EvalSetError(f"items without a gold label: {', '.join(missing)}")
    return dict(qrels)


def _metrics(
    config: RetrievalConfig, ranking: Sequence[UUID], grades: Mapping[UUID, int]
) -> dict[str, float]:
    level = config.min_relevance
    values = {f"recall@{k}": recall_at(ranking, grades, k, min_relevance=level) for k in config.ks}
    values |= {
        f"precision@{k}": precision_at(ranking, grades, k, min_relevance=level)
        for k in config.ks
        if k <= MAX_PRECISION_K
    }
    values[f"ndcg@{NDCG_K}"] = ndcg_at(ranking, grades, NDCG_K)
    values["mrr"] = reciprocal_rank(ranking, grades, min_relevance=level)
    top = ranking[:JUDGED_K]
    values[f"judged@{JUDGED_K}"] = sum(p in grades for p in top) / len(top) if top else 1.0
    return values


def measure_retrieval(
    config: RetrievalConfig,
    rankings: Mapping[str, Sequence[UUID]],
    qrels: Mapping[str, Mapping[UUID, int]],
    latencies: Mapping[str, float],
) -> RetrievalMetrics:
    """Metrics of the rankings, with their intervals. Latencies are in seconds.

    Raises:
        InvariantViolationError: If a hypothesis has no ranking or no latency.
    """
    hypotheses = sorted(qrels.keys() | rankings.keys())
    missing = [h for h in hypotheses if h not in rankings or h not in latencies]
    if missing:
        raise InvariantViolationError(f"no ranking or latency for {', '.join(missing)}")
    per_hypothesis: list[HypothesisResult] = []
    for hypothesis_id in hypotheses:
        ranking, grades = rankings[hypothesis_id], qrels.get(hypothesis_id, {})
        relevant = sum(grade >= config.min_relevance for grade in grades.values())
        per_hypothesis.append(
            HypothesisResult(
                hypothesis_id=hypothesis_id,
                ranking=tuple(ranking),
                relevant=relevant,
                latency_ms=latencies[hypothesis_id] * 1000,
                metrics=_metrics(config, ranking, grades) if relevant else {},
            )
        )
    evaluated = [h for h in per_hypothesis if h.metrics]
    names = list(evaluated[0].metrics) if evaluated else []
    metrics = {
        name: _interval([h.metrics[name] for h in evaluated], statistics.fmean, config)
        for name in names
    }
    times = [h.latency_ms for h in per_hypothesis]
    latency = {
        f"p{q}": _interval(times, functools.partial(_percentile, q=q), config) for q in (50, 95)
    }
    return RetrievalMetrics(
        hypotheses=len(per_hypothesis),
        evaluated=len(evaluated),
        without_relevant=tuple(h.hypothesis_id for h in per_hypothesis if not h.metrics),
        metrics={name: value for name, value in metrics.items() if value is not None},
        latency_ms={name: value for name, value in latency.items() if value is not None},
        per_hypothesis=tuple(per_hypothesis),
    )


def _percentile(values: Sequence[float], q: float) -> float:
    return percentile(values, q)


def _interval(
    values: Sequence[float],
    statistic: Callable[[Sequence[float]], float],
    config: RetrievalConfig,
) -> Interval | None:
    estimate = bootstrap(values, statistic, resamples=config.resamples, seed=config.seed)
    if estimate is None:
        return None
    return Interval(value=estimate.value, low=estimate.low, high=estimate.high)


@dataclass(frozen=True, slots=True)
class RerankerVerdict:
    kept: bool
    ndcg_gain: float
    p95_ms: float
    reason: str


def reranker_verdict(baseline: RetrievalResult, candidate: RetrievalResult) -> RerankerVerdict:
    """Is the reranker of ``candidate`` worth switching on, against ``baseline`` without one?

    Kept only if it adds at least 2 points of nDCG@10 and its p95 latency stays under 3 s. Not
    kept when either figure could not be computed (no hypothesis with a relevant passage).
    """
    metric = f"ndcg@{NDCG_K}"
    before, after = baseline.report.metrics.get(metric), candidate.report.metrics.get(metric)
    p95_interval = candidate.report.latency_ms.get("p95")
    gain = math.nan if before is None or after is None else after.value - before.value
    p95 = math.nan if p95_interval is None else p95_interval.value
    reasons = []
    if math.isnan(gain):
        reasons.append("nDCG@10 non calculable (aucune hypothèse avec un passage pertinent)")
    elif round(gain, 6) < RERANKER_MIN_NDCG_GAIN:
        reasons.append(f"gain de nDCG@10 sous {RERANKER_MIN_NDCG_GAIN:.2f}")
    if math.isnan(p95):
        reasons.append("latence p95 non mesurée")
    elif p95 >= RERANKER_MAX_P95_MS:
        reasons.append(f"latence p95 d'au moins {RERANKER_MAX_P95_MS / 1000:.0f} s")
    return RerankerVerdict(
        kept=not reasons,
        ndcg_gain=gain,
        p95_ms=p95,
        reason="; ".join(reasons) or "gain suffisant et latence tenue",
    )


_QUALITY = (
    ("Recall@20", "recall@20"),
    ("nDCG@10", "ndcg@10"),
    ("P@5", "precision@5"),
    ("MRR", "mrr"),
    ("judged@10", "judged@10"),
)
_LATENCY = (("p50 (ms)", "p50"), ("p95 (ms)", "p95"))


def render_leaderboard(results: Mapping[str, RetrievalResult]) -> str:
    """``LEADERBOARD.md``: per dataset and split, the latest run of each config.

    ``results`` maps the file name of each result to it. The best figure of each column is in
    bold (highest for quality, lowest for latency); each row links to its JSON.
    """
    lines = [
        "# Classement des évaluations",
        "",
        "Généré par `paroles eval retrieval` ou `paroles eval leaderboard` : ne pas modifier à la "
        "main. Méthode : `docs/07-evaluation.md` §7.2–7.4 ; intervalles à 95 % par bootstrap sur "
        "les hypothèses.",
        "",
    ]
    if not results:
        lines.append(
            "Aucun résultat pour l'instant : lancer `paroles eval retrieval` "
            "(`docs/ops/eval-retrieval.md`)."
        )
        return "\n".join(lines) + "\n"
    latest: dict[tuple[str, str, str], tuple[str, RetrievalResult]] = {}
    for file_name, result in sorted(results.items()):
        key = (result.dataset, result.split, result.config.name)
        if key not in latest or (result.run_at, file_name) > (
            latest[key][1].run_at,
            latest[key][0],
        ):
            latest[key] = (file_name, result)
    # Configs that count relevance from another grade measure something else: their own table.
    groups: dict[tuple[str, str, int], list[tuple[str, RetrievalResult]]] = defaultdict(list)
    for (dataset, split, _), entry in sorted(latest.items()):
        groups[(dataset, split, entry[1].config.min_relevance)].append(entry)
    for (dataset, split, level), entries in sorted(groups.items()):
        threshold = "" if level == 1 else f" · pertinent si grade ≥ {level}"
        lines += [f"## {dataset} · {split}{threshold}", "", "### Recherche", ""]
        lines += _table(entries)
        lines += _verdicts(entries)
    return "\n".join(lines).rstrip("\n") + "\n"


def _table(entries: Sequence[tuple[str, RetrievalResult]]) -> list[str]:
    def quality(result: RetrievalResult, metric: str) -> Interval | None:
        return result.report.metrics.get(metric)

    def latency(result: RetrievalResult, metric: str) -> Interval | None:
        return result.report.latency_ms.get(metric)

    columns = [(title, metric, quality, max, 3) for title, metric in _QUALITY]
    columns += [(title, metric, latency, min, 0) for title, metric in _LATENCY]
    best: dict[str, str] = {}
    for _, metric, read, choose, digits in columns:
        values = [v.value for _, r in entries if (v := read(r, metric)) is not None]
        if values:
            best[metric] = _number(choose(values), digits)
    header = ["Configuration", *(c[0] for c in columns), "Date", "Révision", "Résultat"]
    rows = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---" for _ in header) + "|",
    ]
    for file_name, result in entries:
        cells = [result.config.name]
        for _, metric, read, _, digits in columns:
            interval = read(result, metric)
            if interval is None:
                cells.append("–")
                continue
            value = _number(interval.value, digits)
            shown = f"**{value}**" if best.get(metric) == value else value
            low, high = _number(interval.low, digits), _number(interval.high, digits)
            cells.append(f"{shown} [{low}–{high}]")
        cells += [
            result.run_at.date().isoformat(),
            f"`{result.git_revision}`",
            f"[JSON]({file_name})",
        ]
        rows.append("| " + " | ".join(cells) + " |")
    return [*rows, ""]


def _verdicts(entries: Sequence[tuple[str, RetrievalResult]]) -> list[str]:
    baselines = {r.config.baseline_key(): r for _, r in entries if r.config.reranker is None}
    lines: list[str] = []
    for _, result in entries:
        baseline = baselines.get(result.config.baseline_key())
        if result.config.reranker is None or baseline is None:
            continue
        verdict = reranker_verdict(baseline, result)
        decision = "conservé" if verdict.kept else "non retenu"
        gain = "–" if math.isnan(verdict.ndcg_gain) else f"{verdict.ndcg_gain:+.3f}"
        p95 = "–" if math.isnan(verdict.p95_ms) else f"{verdict.p95_ms:.0f} ms"
        lines.append(
            f"- {result.config.name} : nDCG@10 {gain} par rapport à "
            f"{baseline.config.name}, p95 {p95} → **{decision}** ({verdict.reason})"
        )
    if not lines:
        return []
    return ["Reranker (seuils : +0,02 de nDCG@10 et p95 sous 3 s, ADR-0004) :", "", *lines, ""]


def _number(value: float, digits: int) -> str:
    if math.isnan(value):
        return "–"
    return f"{value:.{digits}f}"
