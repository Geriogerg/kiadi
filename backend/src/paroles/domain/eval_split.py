# SPDX-License-Identifier: AGPL-3.0-or-later
"""The dev/test split of the evaluation set (roadmap S08, docs/07-evaluation.md §7.1).

A hypothesis and all its items go to one split: no leakage between dev and test. Hypotheses are
assigned one by one, largest first (ties in an order drawn from the seed), each to the split
that keeps every stratum closest to the target ratio. The strata are the gold labels crossed
with the source kinds, the items, the hypotheses, and the sensitive and out-of-corpus
hypotheses. Same items, hypotheses and seed: same split.
"""

import random
import re
from collections import Counter
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass

from paroles.domain.eval_gold import settle_gold
from paroles.domain.eval_set import Hypothesis, JudgedItem

_DEV, _TEST = 0, 1
# Words in a row that a prompt example and a passage must share to count as a quote (R13).
QUOTE_WORDS = 8
_WORD = re.compile(r"\w+")


@dataclass(frozen=True, slots=True)
class Split:
    dev: tuple[JudgedItem, ...]
    test: tuple[JudgedItem, ...]
    dev_hypotheses: tuple[str, ...]
    test_hypotheses: tuple[str, ...]


def split_by_hypothesis(
    items: Sequence[JudgedItem],
    hypotheses: Sequence[Hypothesis],
    *,
    test_ratio: float,
    seed: int,
) -> Split:
    """Split items with a gold label into dev and test, about ``test_ratio`` of them in test.

    Raises:
        ValueError: If the ratio is not strictly between 0 and 1, an item has no gold label
            or one its labels no longer give, or an item's hypothesis is not among
            ``hypotheses``; or if dev or test would hold no item.
    """
    if not 0 < test_ratio < 1:
        raise ValueError(f"test_ratio must be between 0 and 1, got {test_ratio}")
    known = {hypothesis.id for hypothesis in hypotheses}
    for item, settled in zip(items, settle_gold(items).items, strict=True):
        if item.gold is None:
            raise ValueError(f"{item.item_id} has no gold label: settle it first")
        if settled.gold != item.gold:
            raise ValueError(
                f"{item.item_id}: its gold label is not what its labels give (labels changed "
                "since, or a conflict): run `paroles eval gold` first"
            )
        if item.hypothesis_id not in known:
            raise ValueError(f"{item.item_id} is about an unknown hypothesis {item.hypothesis_id}")

    grouped: dict[str, list[JudgedItem]] = {hypothesis.id: [] for hypothesis in hypotheses}
    for item in items:
        grouped[item.hypothesis_id].append(item)
    strata = {h.id: _strata(h, grouped[h.id]) for h in hypotheses}
    totals: Counter[Hashable] = Counter()
    for counts in strata.values():
        totals.update(counts)
    ratios = (1 - test_ratio, test_ratio)

    order = sorted(hypotheses, key=lambda hypothesis: hypothesis.id)
    rng = random.Random(seed)  # noqa: S311 (a reproducible split, not a secret)
    rng.shuffle(order)
    order.sort(key=lambda hypothesis: -strata[hypothesis.id]["items"])  # stable: keeps ties

    filled: tuple[Counter[Hashable], Counter[Hashable]] = (Counter(), Counter())
    chosen: dict[str, int] = {}
    for hypothesis in order:
        counts = strata[hypothesis.id]

        def cost(side: int, counts: Counter[Hashable] = counts) -> float:
            return sum(
                ((filled[s][key] + (counts[key] if s == side else 0) - ratios[s] * total) / total)
                ** 2
                for key, total in totals.items()
                for s in (_DEV, _TEST)
            )

        dev_cost, test_cost = cost(_DEV), cost(_TEST)
        if dev_cost == test_cost:
            side = _TEST if rng.random() < test_ratio else _DEV
        else:
            side = _TEST if test_cost < dev_cost else _DEV
        filled[side].update(counts)
        chosen[hypothesis.id] = side

    dev = tuple(item for item in items if chosen[item.hypothesis_id] == _DEV)
    test = tuple(item for item in items if chosen[item.hypothesis_id] == _TEST)
    for name, kept in (("dev", dev), ("test", test)):
        if not kept:
            raise ValueError(
                f"the split leaves no item in {name}: annotate more hypotheses, or change the "
                "ratio (a test split is written once)"
            )
    return Split(
        dev=dev,
        test=test,
        dev_hypotheses=tuple(sorted(h for h, side in chosen.items() if side == _DEV)),
        test_hypotheses=tuple(sorted(h for h, side in chosen.items() if side == _TEST)),
    )


def _strata(hypothesis: Hypothesis, items: Sequence[JudgedItem]) -> Counter[Hashable]:
    """The strata of one hypothesis and its own items."""
    counts: Counter[Hashable] = Counter({"hypotheses": 1})
    if hypothesis.sensitive:
        counts["sensitive"] += 1
    if not hypothesis.expected_in_corpus:
        counts["out_of_corpus"] += 1
    for item in items:
        if item.gold is None:  # checked by the caller
            continue
        counts["items"] += 1
        label = item.gold.stance or "off_subject"
        counts["label", str(label), str(item.source_kind)] += 1
    return counts


def leaked_examples(
    examples: str, items: Iterable[JudgedItem], *, test: Iterable[JudgedItem]
) -> tuple[str, ...]:
    """The items whose passage the prompt examples quote while its statement is in ``test``.

    Few-shot examples come from dev passages only (docs/07-evaluation.md §7.3); a dev passage of
    a statement the test split also holds would show the classifier part of what it is measured
    on (roadmap R13). A quote is a run of ``QUOTE_WORDS`` words in common, case aside. Only the
    passages of the set's files are seen: an example taken elsewhere is not checked.
    """
    quoted = _runs(examples)
    tested = {item.statement_id for item in test}
    return tuple(
        sorted(
            {
                item.item_id
                for item in items
                if item.statement_id in tested and _runs(item.text) & quoted
            }
        )
    )


def _runs(text: str) -> set[tuple[str, ...]]:
    words = _WORD.findall(text.casefold())
    return {tuple(words[i : i + QUOTE_WORDS]) for i in range(len(words) - QUOTE_WORDS + 1)}
