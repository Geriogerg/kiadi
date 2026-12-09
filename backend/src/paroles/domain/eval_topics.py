# SPDX-License-Identifier: AGPL-3.0-or-later
"""The evaluation of themes (roadmap S14, docs/07-evaluation.md): ``evals/datasets/topics_v1``.

A sample of passages is drawn, annotated by hand with the themes of the taxonomy (several per
passage, or none), then cut in two halves: ``dev`` to choose the threshold, ``test`` (locked)
to read the figure once. A system is measured by its micro-F1: every (passage, theme) decision
counts the same. Macro-F1 averages the themes the gold labels use.
"""

import hashlib
import random
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from paroles.domain.eval_retrieval import ConfigName
from paroles.domain.eval_set import EvalSetError, _Record
from paroles.domain.eval_stance import Measure
from paroles.domain.ir_metrics import bootstrap_groups
from paroles.domain.registry import TopicSlug


class PoolPassage(_Record):
    """A passage the sample may draw."""

    passage_id: UUID
    person_id: UUID
    text: str


class SampledPassage(_Record):
    """A passage to annotate (``sample.jsonl``): a short excerpt of a public record."""

    passage_id: UUID
    text: str


class TopicItem(_Record):
    """An annotated passage (``dev.jsonl``, ``test.jsonl``): its gold themes, maybe none."""

    passage_id: UUID
    text: str
    topics: tuple[TopicSlug, ...] = ()


class TopicsConfig(_Record):
    """One system to evaluate, read from ``evals/configs/topics/<name>.yaml``: similarity to
    centroids with a threshold and, with ``arbiter``, an LLM for the themes within ``margin``
    of it (paid)."""

    name: ConfigName
    embedder: Literal["qwen3-embedding-0.6b", "bge-m3"]
    threshold: float = Field(ge=-1, le=1)
    arbiter: bool = False
    margin: float = Field(default=0.0, ge=0, le=1)
    resamples: int = Field(default=1000, ge=1)
    seed: int = 42

    @model_validator(mode="after")
    def _margin_with_arbiter(self) -> Self:
        if (self.margin > 0) != self.arbiter:
            raise ValueError("a margin and an arbiter come together, or not at all")
        return self


class TopicFigures(_Record):
    """One theme: how many gold labels and predictions name it, and how well they agree.
    A figure that cannot be computed (nothing predicted, nothing to find) is None, never 0."""

    slug: str
    support: int
    predicted: int
    true_positives: int
    precision: float | None
    recall: float | None
    f1: float | None


class TopicsMetrics(_Record):
    """``metrics`` holds micro_f1, micro_precision, micro_recall and macro_f1 with their 95 %
    bootstrap interval over passages; a figure that cannot be computed is absent."""

    passages: int
    true_positives: int
    false_positives: int
    false_negatives: int
    without_gold_topic: int
    without_predicted_topic: int
    metrics: dict[str, Measure]
    per_topic: tuple[TopicFigures, ...]
    arbitrated: int = 0
    errors: int = 0
    cost_eur: float = 0.0


class TopicsEvalResult(_Record):
    """One run, as written to ``evals/results/<date>_<revision>_<dataset>-<split>_<config>.json``.

    ``systems`` holds the method version, the taxonomy version, the embedding model and, with
    an arbiter, its model and prompt version.
    """

    task: Literal["topics"] = "topics"
    config: TopicsConfig
    dataset: str
    split: Literal["dev", "test"]
    split_sha256: str
    git_revision: str
    run_at: AwareDatetime
    systems: dict[str, str]
    report: TopicsMetrics


type _Pair = tuple[frozenset[str], frozenset[str]]  # (gold, predicted) of one passage


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else numerator / denominator


def _counts(pairs: Iterable[_Pair]) -> tuple[Counter[str], Counter[str], Counter[str]]:
    """Per theme: gold labels, predictions, and those both agree on."""
    support: Counter[str] = Counter()
    predicted: Counter[str] = Counter()
    agreed: Counter[str] = Counter()
    for gold, guess in pairs:
        support.update(gold)
        predicted.update(guess)
        agreed.update(gold & guess)
    return support, predicted, agreed


def _f1(agreed: int, predicted: int, support: int) -> float | None:
    """2·TP / (predicted + gold): None when there is nothing to find and nothing found."""
    return _ratio(2 * agreed, predicted + support)


def _micro_f1(pairs: Sequence[_Pair]) -> float | None:
    support, predicted, agreed = _counts(pairs)
    return _f1(agreed.total(), predicted.total(), support.total())


def _micro_precision(pairs: Sequence[_Pair]) -> float | None:
    _, predicted, agreed = _counts(pairs)
    return _ratio(agreed.total(), predicted.total())


def _micro_recall(pairs: Sequence[_Pair]) -> float | None:
    support, _, agreed = _counts(pairs)
    return _ratio(agreed.total(), support.total())


def _macro_f1(pairs: Sequence[_Pair]) -> float | None:
    """The mean F1 of the themes the gold labels name; None if they name none."""
    support, predicted, agreed = _counts(pairs)
    scores = [2 * agreed[slug] / (predicted[slug] + support[slug]) for slug in support]
    return None if not scores else sum(scores) / len(scores)


_FIGURES = {
    "micro_f1": _micro_f1,
    "micro_precision": _micro_precision,
    "micro_recall": _micro_recall,
    "macro_f1": _macro_f1,
}


def measure_topics(
    config: TopicsConfig,
    gold: Sequence[TopicItem],
    predicted: Mapping[UUID, Collection[str]],
    *,
    arbitrated: int = 0,
    errors: int = 0,
    cost_eur: float = 0.0,
) -> TopicsMetrics:
    """The figures of a system on annotated passages.

    Raises:
        EvalSetError: If a passage has no prediction.
    """
    missing = [str(item.passage_id) for item in gold if item.passage_id not in predicted]
    if missing:
        raise EvalSetError(f"no prediction for {len(missing)} passages: {', '.join(missing[:5])}")
    pairs: list[_Pair] = [
        (frozenset(item.topics), frozenset(predicted[item.passage_id])) for item in gold
    ]
    support, guessed, agreed = _counts(pairs)
    metrics: dict[str, Measure] = {}
    for name, statistic in _FIGURES.items():
        # One group per passage: the themes of a passage are not independent decisions.
        estimate = bootstrap_groups(
            [[pair] for pair in pairs], statistic, resamples=config.resamples, seed=config.seed
        )
        if estimate is not None:
            metrics[name] = Measure(
                value=estimate.value,
                low=estimate.low,
                high=estimate.high,
                undefined=estimate.undefined,
            )
    return TopicsMetrics(
        passages=len(gold),
        true_positives=agreed.total(),
        false_positives=guessed.total() - agreed.total(),
        false_negatives=support.total() - agreed.total(),
        without_gold_topic=sum(1 for truth, _ in pairs if not truth),
        without_predicted_topic=sum(1 for _, guess in pairs if not guess),
        metrics=metrics,
        per_topic=tuple(
            TopicFigures(
                slug=slug,
                support=support[slug],
                predicted=guessed[slug],
                true_positives=agreed[slug],
                precision=_ratio(agreed[slug], guessed[slug]),
                recall=_ratio(agreed[slug], support[slug]),
                f1=None if support[slug] == 0 else _f1(agreed[slug], guessed[slug], support[slug]),
            )
            for slug in sorted(support.keys() | guessed.keys())
        ),
        arbitrated=arbitrated,
        errors=errors,
        cost_eur=cost_eur,
    )


def draw_sample(
    pool: Sequence[PoolPassage], *, size: int, seed: int, exclude: Collection[UUID] = ()
) -> list[SampledPassage]:
    """At most ``size`` passages of the pool, each person in turn so that the most talkative
    does not fill the sample. The same pool, seed and exclusions give the same sample, whatever
    the order of the pool."""
    rng = random.Random(seed)  # noqa: S311 (a reproducible sample, not a secret)
    left_out = set(exclude)
    by_person: dict[UUID, list[PoolPassage]] = defaultdict(list)
    for passage in sorted(pool, key=lambda item: item.passage_id):
        if passage.passage_id not in left_out:
            by_person[passage.person_id].append(passage)
    persons = sorted(by_person)
    rng.shuffle(persons)
    for person in persons:
        rng.shuffle(by_person[person])
    drawn: list[SampledPassage] = []
    while len(drawn) < size and any(by_person[person] for person in persons):
        for person in persons:
            if by_person[person] and len(drawn) < size:
                passage = by_person[person].pop()
                drawn.append(SampledPassage(passage_id=passage.passage_id, text=passage.text))
    return drawn


def split_halves(items: Sequence[TopicItem]) -> tuple[list[TopicItem], list[TopicItem]]:
    """``(dev, test)``: two halves by the hash of the passage ID, so a passage falls on the
    same side whatever the order of the file. ``test`` is the smaller one for an odd count."""
    ordered = sorted(items, key=lambda item: hashlib.sha256(item.passage_id.bytes).hexdigest())
    half = len(ordered) // 2
    return ordered[half:], ordered[:half]


def check_gold(items: Sequence[TopicItem], slugs: Collection[str]) -> None:
    """Refuse a set annotated with another taxonomy, or a passage annotated twice.

    Raises:
        EvalSetError: Naming the themes the taxonomy lacks, or the repeated passages.
    """
    seen = Counter(item.passage_id for item in items)
    repeated = sorted(str(passage_id) for passage_id, count in seen.items() if count > 1)
    if repeated:
        raise EvalSetError(f"passages annotated twice: {', '.join(repeated)}")
    unknown = sorted({slug for item in items for slug in item.topics} - set(slugs))
    if unknown:
        raise EvalSetError(
            f"gold labels name themes the taxonomy lacks: {', '.join(unknown)}. The set was "
            "annotated with another taxonomy: annotate again, or restore these themes"
        )
