# SPDX-License-Identifier: AGPL-3.0-or-later
"""Segmentation of a statement into passages, the search unit (roadmap S06, ADR-0012).

A passage is a span of whole sentences of the statement, of ``MIN_WORDS`` to ``MAX_WORDS``
words. Sentences are added to a passage while it stays within ``MAX_WORDS``; a passage under
``MIN_WORDS`` takes the next sentence anyway (it then stays under ``HARD_MAX_WORDS``). A short
last passage joins the previous one when the two stay within ``HARD_MAX_WORDS``. A sentence over
``MAX_WORDS`` words is cut first, at a clause mark (``;``, ``:``, then ``,`` or an aside dash)
near an even split, else between two words. Passages are exact slices of the text, in order,
without overlap; only whitespace lies between them. A word is a run of non-whitespace
characters.
"""

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from difflib import SequenceMatcher

from paroles.domain.entities import Passage, Statement
from paroles.domain.ids import PassageId, uuid7
from paroles.domain.sentences import TextSpan, split_sentences

# Names the sentence rules and the grouping: change it whenever either changes, so that
# `paroles segment` cuts again the passages of an older version.
SEGMENTER_VERSION = "1"
MIN_WORDS = 60
MAX_WORDS = 180
HARD_MAX_WORDS = 250
# How far before an even split a long sentence may be cut at a clause mark, in words.
_CUT_WINDOW = 40
_WORD = re.compile(r"\S+")
_STRONG_MARKS = (";", ":")
_WEAK_MARKS = (",",)
_ASIDE_DASHES = frozenset({"–", "—"})


def word_count(text: str) -> int:
    return len(text.split())


def segment_statement(
    statement: Statement, new_id: Callable[[], PassageId] = lambda: PassageId(uuid7())
) -> list[Passage]:
    """The passages of a statement, chained in order, with the copies of its filter fields.

    Each passage keeps the statement's time span: the mapping of characters to milliseconds
    waits for word timestamps (audio, S05).
    """
    passages = [
        Passage(
            id=new_id(),
            statement_id=statement.id,
            person_id=statement.person_id,
            ordinal=ordinal,
            text=statement.text[span.start : span.end],
            language=statement.language,
            layer=statement.layer,
            verification_level=statement.verification_level,
            visibility=statement.visibility,
            segmenter_version=SEGMENTER_VERSION,
            char_start=span.start,
            char_end=span.end,
            start_ms=statement.start_ms,
            end_ms=statement.end_ms,
            spoken_at=statement.spoken_at,
        )
        for ordinal, span in enumerate(passage_spans(statement.text))
    ]
    return [
        replace(
            passage,
            prev_passage_id=passages[index - 1].id if index > 0 else None,
            next_passage_id=passages[index + 1].id if index + 1 < len(passages) else None,
        )
        for index, passage in enumerate(passages)
    ]


def carry_ids(old: Sequence[Passage], new: Sequence[Passage]) -> list[Passage]:
    """The new cut of a statement, where each passage whose text the old cut holds takes its ID.

    What refers to a passage (the gold labels of the evaluation set, its vector) thus outlives a
    correction elsewhere in the statement (roadmap R13). Texts are matched in order, as the
    longest common runs of the two cuts: a text the old cut holds twice gives its ID once. The
    links between passages follow the IDs.
    """
    matcher = SequenceMatcher(a=[p.text for p in old], b=[p.text for p in new], autojunk=False)
    ids = {
        new[block.b + offset].id: old[block.a + offset].id
        for block in matcher.get_matching_blocks()
        for offset in range(block.size)
    }

    def carried(passage_id: PassageId | None) -> PassageId | None:
        return None if passage_id is None else ids.get(passage_id, passage_id)

    return [
        replace(
            passage,
            id=ids.get(passage.id, passage.id),
            prev_passage_id=carried(passage.prev_passage_id),
            next_passage_id=carried(passage.next_passage_id),
        )
        for passage in new
    ]


def passage_spans(text: str) -> list[TextSpan]:
    """The passages of ``text`` as character spans, in order."""
    pieces = [piece for sentence in split_sentences(text) for piece in _fit(text, sentence)]
    groups: list[list[tuple[TextSpan, int]]] = []
    current: list[tuple[TextSpan, int]] = []
    words = 0
    for piece in pieces:
        size = word_count(text[piece.start : piece.end])
        if (
            current
            and words + size > MAX_WORDS
            and (words >= MIN_WORDS or words + size > HARD_MAX_WORDS)
        ):
            groups.append(current)
            current, words = [], 0
        current.append((piece, size))
        words += size
    if current:
        groups.append(current)
    if len(groups) > 1:
        last, previous = _size(groups[-1]), _size(groups[-2])
        if last < MIN_WORDS and previous + last <= HARD_MAX_WORDS:
            groups[-2:] = [groups[-2] + groups[-1]]
    return [TextSpan(group[0][0].start, group[-1][0].end) for group in groups]


def _size(group: list[tuple[TextSpan, int]]) -> int:
    return sum(size for _, size in group)


def _fit(text: str, sentence: TextSpan) -> list[TextSpan]:
    """The sentence, cut into pieces of at most ``MAX_WORDS`` words if it is longer."""
    words = list(_WORD.finditer(text, sentence.start, sentence.end))
    pieces: list[TextSpan] = []
    first = 0
    while len(words) - first > MAX_WORDS:
        remaining = len(words) - first
        even = math.ceil(remaining / math.ceil(remaining / MAX_WORDS))
        last = _cut_after(words, first, first + even - 1)
        pieces.append(TextSpan(words[first].start(), words[last].end()))
        first = last + 1
    pieces.append(TextSpan(words[first].start(), words[-1].end()))
    return pieces


def _cut_after(words: list[re.Match[str]], first: int, even: int) -> int:
    """Index of the word that ends a piece: the strongest clause mark just before ``even``.

    Among the words up to ``_CUT_WINDOW`` before ``even``, the one ending a clause most strongly
    wins, the latest on a tie; without any clause mark, the piece ends at ``even``.
    """
    window = range(max(first + 1, even - _CUT_WINDOW + 1), even + 1)
    best = max(window, key=lambda index: (_clause_strength(words, index), index), default=even)
    return best if _clause_strength(words, best) else even


def _clause_strength(words: list[re.Match[str]], index: int) -> int:
    """2 after ``;`` or ``:``, 1 after ``,`` or before an aside dash, else 0."""
    word = words[index].group()
    if word.endswith(_STRONG_MARKS):
        return 2
    following = words[index + 1].group() if index + 1 < len(words) else ""
    return 1 if word.endswith(_WEAK_MARKS) or following in _ASIDE_DASHES else 0
