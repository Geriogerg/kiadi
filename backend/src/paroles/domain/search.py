# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hybrid search: what a search may be filtered by, and the fusion of its rankings (S07).

The full-text index and the vector index each rank the passages of a person; reciprocal rank
fusion (RRF) merges the two rankings without comparing their scores, which are on different
scales: an item gets ``1 / (k + rank)`` from each ranking that holds it (ranks start at 1).
"""

import math
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field
from datetime import date

from paroles.domain.entities import Passage
from paroles.domain.enums import SourceKind
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import TopicId
from paroles.domain.segmentation import MIN_WORDS

RRF_K = 60
# The hybrid search and its fusion; raised when either changes what a search finds.
RETRIEVAL_VERSION = "hybrid-rrf@1"


@dataclass(frozen=True, slots=True)
class Fused[T: Hashable]:
    """One item of the fused ranking, with its rank in each input ranking (None if absent)."""

    item: T
    score: float
    ranks: tuple[int | None, ...]


def reciprocal_rank_fusion[T: Hashable](
    rankings: Sequence[Sequence[T]], *, k: int = RRF_K
) -> list[Fused[T]]:
    """Merge rankings, best first.

    Equal scores are ordered by the item's best rank, then by the first ranking that gives it
    that rank, so the result depends only on the rankings.

    Raises:
        InvariantViolationError: If ``k`` is below 1 or a ranking holds an item twice.
    """
    if k < 1:
        raise InvariantViolationError(f"k must be at least 1, got {k}")
    ranks: dict[T, list[int | None]] = {}
    for index, ranking in enumerate(rankings):
        for rank, item in enumerate(ranking, start=1):
            item_ranks = ranks.setdefault(item, [None] * len(rankings))
            if item_ranks[index] is not None:
                raise InvariantViolationError(f"ranking {index} holds {item!r} twice")
            item_ranks[index] = rank
    fused = [
        Fused(
            item=item,
            # fsum is exactly rounded: equal sets of ranks give equal scores, in any order.
            score=math.fsum(1 / (k + rank) for rank in item_ranks if rank is not None),
            ranks=tuple(item_ranks),
        )
        for item, item_ranks in ranks.items()
    ]
    return sorted(fused, key=_order)


def _order(hit: Fused[Hashable]) -> tuple[float, int, int]:
    best = min(rank for rank in hit.ranks if rank is not None)
    return (-hit.score, best, hit.ranks.index(best))


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchFilters:
    """What a search is narrowed to, on top of its person. Dates are inclusive.

    ``include_unverifiable`` opts in to public content whose source could not be checked
    (ADR-0009); the default search leaves it out. An empty set of source kinds or topics means
    any kind or topic; several mean any of them. ``min_statement_words`` leaves out the
    passages of statements of fewer words (0: none); the claim search sets it from its method.
    It goes up to ``MIN_WORDS``: no shorter statement is cut in several passages, so the
    minimum can be read on each passage.
    """

    include_unverifiable: bool = False
    spoken_from: date | None = None
    spoken_to: date | None = None
    source_kinds: frozenset[SourceKind] = field(default_factory=frozenset)
    topic_ids: frozenset[TopicId] = field(default_factory=frozenset)
    min_statement_words: int = 0

    def __post_init__(self) -> None:
        if not 0 <= self.min_statement_words <= MIN_WORDS:
            raise InvariantViolationError(f"min_statement_words must be from 0 to {MIN_WORDS}")
        if (
            self.spoken_from is not None
            and self.spoken_to is not None
            and self.spoken_to < self.spoken_from
        ):
            raise InvariantViolationError("spoken_to must not be before spoken_from")


@dataclass(frozen=True, slots=True)
class SearchHit:
    """A passage found by a search: its fused score and its rank in each search (None if absent).

    ``rerank_score`` is the reranker's score, None if no reranker read the passage.
    """

    passage: Passage
    score: float
    lexical_rank: int | None
    semantic_rank: int | None
    rerank_score: float | None = None
