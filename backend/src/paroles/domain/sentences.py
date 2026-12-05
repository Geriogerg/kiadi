# SPDX-License-Identifier: AGPL-3.0-or-later
"""French sentence splitter (roadmap S06, ADR-0012).

Rules only, no model: a line break always ends a sentence; otherwise a sentence ends after
terminal punctuation (``.``, ``!``, ``?``, ``…``, ``...``, ``?!``) and the closing quotes or
parentheses that follow it, when the next word starts like a sentence: a capital letter or a
digit, possibly after opening quotes. A sentence in parentheses stays with the one before it
("Le texte est adopté. (La gauche a voté contre.)"). A single full stop does not end a
sentence after a known abbreviation (``M.``, ``p.``, ``janv.``…; ``art.`` and ``vol.`` only
before a number: ``art. 40``, ``art. L. 218-2``, ``vol. II``) or a single capital letter (an
initial: ``J. Martinel``, ``L. 218-2``). An
abbreviation written in capitals is an acronym (``le groupe DR.``), except ``MM.``. Whitespace
includes the no-break spaces of French typography. The result is a list of character spans:
nothing of the text is rewritten.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TextSpan:
    """Characters ``start`` (included) to ``end`` (excluded) of a text."""

    start: int
    end: int


# Terminal punctuation, then the closing marks that belong to the sentence (possibly after a
# no-break space: "nécessaire.\xa0»"), then the whitespace before the next sentence. A match
# never starts inside a run of punctuation: that would try each start again (quadratic time).
_END = re.compile(r"(?<![.!?…])[.!?…]+(?:\s*[»”\"’)\]])*(?=\s)")
_SPACES = " \t\xa0\u202f"
# Opening quotes may start a sentence; an opening parenthesis does not.
_OPENING_QUOTES = '«“"‘'
_OPENING = _OPENING_QUOTES + "(["
_ELISION = re.compile(r"^.*[’']")
# Abbreviations followed by a full stop that does not end the sentence (lowercase, without the
# dot). "etc." is left out: it ends a sentence when a capital follows. Words that are also common
# French words ("sept", "me") are left out too.
_ABBREVIATIONS = frozenset(
    {
        "m",
        "mm",
        "p",
        "mme",
        "mmes",
        "mlle",
        "mlles",
        "dr",
        "pr",
        "mgr",
        "st",
        "ste",
        "al",
        "cf",
        "chap",
        "pp",
        "éd",
        "fig",
        "env",
        "ex",
        "ibid",
        "op",
        "cit",
        "coll",
        "trad",
        "janv",
        "févr",
        "fév",
        "avr",
        "juil",
        "oct",
        "nov",
        "déc",
    }
)


def split_sentences(text: str) -> list[TextSpan]:
    """The sentences of ``text``, in order, without their surrounding whitespace."""
    spans: list[TextSpan] = []
    offset = 0
    for line in text.split("\n"):
        spans.extend(TextSpan(offset + span.start, offset + span.end) for span in _split_line(line))
        offset += len(line) + 1
    return spans


def _split_line(line: str) -> list[TextSpan]:
    spans: list[TextSpan] = []
    start = _skip_whitespace(line, 0)
    for match in _END.finditer(line):
        if match.start() < start or not _ends_sentence(line, match):
            continue
        spans.append(TextSpan(start, match.end()))
        start = _skip_whitespace(line, match.end())
    end = len(line.rstrip())
    if start < end:
        spans.append(TextSpan(start, end))
    return spans


def _skip_whitespace(text: str, index: int) -> int:
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _ends_sentence(line: str, match: re.Match[str]) -> bool:
    following = _skip_whitespace(line, match.end())
    while following < len(line) and (
        line[following] in _OPENING_QUOTES or line[following].isspace()
    ):
        following += 1
    if following == len(line):
        return False  # the end of the line ends the sentence anyway
    first = line[following]
    if not (first.isupper() or first.isdigit()):
        return False
    punctuation = match.group().rstrip('»”"’)]' + _SPACES)
    word = _word_before(line, match.start())
    before_a_number = _NUMBERED.match(line, following) is not None
    return punctuation != "." or not _is_abbreviation(word, before_a_number=before_a_number)


def _word_before(line: str, index: int) -> str:
    start = index
    while start > 0 and not line[start - 1].isspace():
        start -= 1
    return _ELISION.sub("", line[start:index].lstrip(_OPENING))


# Abbreviations that are also common French words ("le vol", "l’art"): they hold the full stop
# only before a number ("art. 40", "vol. 2").
_BEFORE_A_NUMBER = frozenset({"art", "arts", "vol"})
# A number: digits, a code reference ("L. 218-2", "R.123-4", "LO 135", "D*1") or a Roman numeral
# standing alone ("IV", "Ier"). "M" and "D" are left out of the numerals ("M. Exemple",
# "D’abord"), and so is a numeral before a full stop.
_NUMBERED = re.compile(r"\d|(?:LO|[LRDA])\.?\*?\s?\d|[IVXLC]+(?:er)?(?=[\s,;:)]|$)")


def _is_abbreviation(word: str, *, before_a_number: bool) -> bool:
    if len(word) == 1 and word.isupper():
        return True  # an initial
    if len(word) > 1 and word.isupper() and word != "MM":
        return False  # an acronym: "le groupe DR."
    return word.lower() in _ABBREVIATIONS or (before_a_number and word.lower() in _BEFORE_A_NUMBER)
