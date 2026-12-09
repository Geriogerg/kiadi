# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hybrid search: what a search may be filtered by, and the fusion of its rankings (S07).

The full-text index and the vector index each rank the passages of a person; reciprocal rank
fusion (RRF) merges the two rankings without comparing their scores, which are on different
scales: an item gets ``1 / (k + rank)`` from each ranking that holds it (ranks start at 1).
"""

import math
import re
import unicodedata
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date

from paroles.domain.entities import Passage
from paroles.domain.enums import SourceKind
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import TopicId
from paroles.domain.segmentation import MIN_WORDS

RRF_K = 60
# The hybrid search and its fusion; raised when either changes what a search finds.
# @2 (R12, ADR-0022): the full-text query leaves out the person's names and STANCE_WORDS.
RETRIEVAL_VERSION = "hybrid-rrf@2"

# Words that say what the person thinks of the subject, not the subject (R12, ADR-0022), in the
# shapes of the hypotheses of evals/datasets/v1, accents and case left out. The person's own
# passages seldom hold them: in the full-text query they only put half of its words out of
# reach. Part of RETRIEVAL_VERSION: changing the list raises it.
_STANCE_FORMS = (
    "veut veulent voudrait voudraient vouloir",
    "souhaite souhaitent souhaiterait souhaiteraient",
    "soutient soutiennent soutiendrait soutiendraient soutenir",
    "favorable favorables defavorable defavorables",
    "oppose opposee opposes opposees contre",
    "pense pensent trouve trouvent estime estiment croit croient considere considerent",
    "pret prete prets pretes",
    "accepte acceptent accepterait accepteraient refuse refusent refuserait refuseraient",
    "pourrait pourraient",
    "partisan partisane partisans partisanes hostile hostiles",
)
STANCE_WORDS = frozenset(word for forms in _STANCE_FORMS for word in forms.split())
_QUERY_WORD = re.compile(r"\w+")


def _folded(word: str) -> str:
    """Lower case, without accents: ``Élise`` and ``elise`` are one word."""
    decomposed = unicodedata.normalize("NFKD", word.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def full_text_words(query: str, *, names: Iterable[str]) -> str:
    """What the full-text search looks for in ``query``: every word but the person's names and
    the stance words (R12).

    A word of any of ``names`` (the person's attribution names and search aliases) is left out
    wherever it stands, alone or with the others; only whole words, accents and case aside.
    The rest of the query is kept as it is, for the full-text parser.
    """
    left_out = STANCE_WORDS | {
        _folded(word) for name in names for word in _QUERY_WORD.findall(name)
    }
    return _QUERY_WORD.sub(
        lambda word: " " if _folded(word.group()) in left_out else word.group(), query
    )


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
