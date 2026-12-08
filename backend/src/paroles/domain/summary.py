# SPDX-License-Identifier: AGPL-3.0-or-later
"""The summary of a search, and its check (roadmap S11, ADR-0010).

A model writes the summary from the passages of the search only. Nothing it writes is shown
unless the code checks it: every sentence cites passages of the search, and every quotation (any
text between quote marks) lies, word for word, in a passage the same sentence cites. A quotation
is then shown in the passage's own characters (apostrophes, quote marks, case): what stands
between quote marks is always the speaker's text.

Every kind of quote mark counts, single, full-width and CJK ones included; "'" and "’" between
a letter and a letter (or an opening mark) are the French apostrophe, and marks that only look
like quote marks are refused (ADR-0019).

What the check cannot see: a sentence without quote marks may still misread its passages. Its
references let the reader check it; ADR-0010 accepts that risk.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from paroles.domain.claims import LlmSystem
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConfigurationError, DomainError, InvariantViolationError
from paroles.domain.hypothesis import normalize_hypothesis
from paroles.domain.ids import PassageId
from paroles.domain.stance import LlmUsage, locate_evidence


@dataclass(frozen=True, slots=True)
class SummarySentence:
    """One sentence and the passages it rests on, in the order the writer cited them."""

    text: str
    passage_ids: tuple[PassageId, ...]


@dataclass(frozen=True, slots=True)
class Summary:
    """What the person said on the subject, sentence by sentence."""

    sentences: tuple[SummarySentence, ...]

    def cites_only(self, passage_ids: Collection[PassageId]) -> bool:
        """Whether every passage it cites is among ``passage_ids``: a summary is shown only
        with every passage it rests on (ADR-0010)."""
        return all(
            cited in passage_ids for sentence in self.sentences for cited in sentence.passage_ids
        )


@dataclass(frozen=True, slots=True)
class SummaryPassage:
    """A passage the summary may rest on: its text and the label shown for it."""

    passage_id: PassageId
    text: str
    label: StanceLabel


@dataclass(frozen=True, slots=True)
class SummaryOutcome:
    """A summary, or the reason code of a failure (never free text), and what it cost."""

    summary: Summary | None
    error: str | None
    usage: LlmUsage

    def __post_init__(self) -> None:
        if (self.summary is None) == (self.error is None):
            raise InvariantViolationError("an outcome is either a summary or an error")


@dataclass(frozen=True, slots=True)
class StoredSummary:
    """A summary as stored with its search: the passages given to the writer, in order, the
    system that wrote it, and the key an identical request finds it by."""

    summary: Summary
    passage_ids: tuple[PassageId, ...]
    system: LlmSystem
    key: str


def summary_key(hypothesis: str, passages: Sequence[SummaryPassage], system: LlmSystem) -> str:
    """SHA-256 of what shapes a summary: the normalized hypothesis, the passages given and their
    labels in order (a passage's text never changes: a new text is a new passage), the system."""
    canonical = json.dumps(
        {
            "hypothesis": normalize_hypothesis(hypothesis),
            "passages": [[str(item.passage_id), item.label.value] for item in passages],
            "system": [system.engine, system.engine_version, system.prompt_version],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class SummaryRefusal(StrEnum):
    """Why a summary was refused. A closed list: the model's own words are never repeated."""

    NOT_JSON = "not_json"
    MALFORMED = "malformed"
    EMPTY = "empty"
    NO_REFERENCE = "no_reference"
    UNKNOWN_REFERENCE = "unknown_reference"
    UNBALANCED_QUOTES = "unbalanced_quotes"
    QUOTE_NOT_IN_PASSAGE = "quote_not_in_passage"
    NUMBER_OUTSIDE_QUOTE = "number_outside_quote"
    QUOTE_AFTER_NEGATION = "quote_after_negation"


class InvalidSummaryError(DomainError):
    """A summary breaks the contract; the message is the reason code only."""

    def __init__(self, reason: SummaryRefusal) -> None:
        super().__init__(f"invalid summary: {reason}")
        self.reason = reason


class WriterRefusedError(ConfigurationError):
    """The provider refused a request (key, model, billing): every summary would fail the same
    way. ``usage`` is what the summary had already paid before the refusal."""

    def __init__(self, message: str, *, usage: LlmUsage) -> None:
        super().__init__(message)
        self.usage = usage


# Each opening mark and the marks that close it: French, English, German („…“) and Polish („…”),
# single guillemets, single curly and straight quotes, full-width and CJK marks. A symmetric mark
# (straight quotes, "’") closes the one before it. Every mark the model could quote with is here:
# anything between quote marks must be checked.
_OPENERS = {
    "«": "»",
    "“": "”",
    "„": "“”",
    "‟": "”",
    "\u2039": "\u203a",
    '"': '"',
    "‘": "’'",
    "\u201a": "‘’",
    "\u201b": "’",
    "'": "'’",
    "’": "’'",
    "「": "」",
    "『": "』",
    "〝": "〞〟",
    "\uff02": "\uff02",
    "\uff07": "\uff07",
    "｢": "｣",
    "《": "》",
    "〈": "〉",
    "❛": "❜",
    "❝": "❞",
}
_CLOSERS = frozenset("»”\u203a」』〞〟｣》〉❜❞")
# "'" and "’" are also the apostrophe: after a letter or a digit, and before a letter, a digit or
# an opening mark ("d’un", "aujourd'hui", "d’« engagement »", "1'500"). Anywhere else, a mark.
_APOSTROPHES = frozenset("'’")
# Marks that look like quote marks but open nothing here (primes, other initial and final
# punctuation): a quotation typed between them would escape the check, so they are refused.
_LOOKALIKES = frozenset("″‶˝ˮ״〃‴‷")


def _is_apostrophe(text: str, index: int) -> bool:
    before = text[index - 1] if index > 0 else ""
    after = text[index + 1] if index + 1 < len(text) else ""
    return before.isalnum() and (after.isalnum() or after in _OPENERS)


def _is_lookalike(char: str) -> bool:
    if char in _OPENERS or char in _CLOSERS:
        return False
    return char in _LOOKALIKES or unicodedata.category(char) in {"Pi", "Pf"}


@dataclass(frozen=True, slots=True)
class _Quotation:
    """An outer quotation: its text between ``start`` and ``end``, and its inner marks."""

    start: int
    end: int
    opening: tuple[int, ...]
    closing: tuple[int, ...]


def _quotations(text: str) -> list[_Quotation]:
    """The outer quotations of ``text``, in order.

    Raises:
        InvalidSummaryError: If a mark is never closed, or closes what it did not open.
    """
    found: list[_Quotation] = []
    expected: list[str] = []
    start, opening, closing = 0, list[int](), list[int]()
    for index, char in enumerate(text):
        if char in _APOSTROPHES and _is_apostrophe(text, index):
            continue
        if _is_lookalike(char):
            raise InvalidSummaryError(SummaryRefusal.UNBALANCED_QUOTES)
        if expected and char in expected[-1]:
            expected.pop()
            if expected:
                closing.append(index)
            else:
                found.append(_Quotation(start, index, tuple(opening), tuple(closing)))
        elif char in _OPENERS:
            if expected:
                opening.append(index)
            else:
                start, opening, closing = index + 1, [], []
            expected.append(_OPENERS[char])
        elif char in _CLOSERS:
            raise InvalidSummaryError(SummaryRefusal.UNBALANCED_QUOTES)
    if expected:
        raise InvalidSummaryError(SummaryRefusal.UNBALANCED_QUOTES)
    return found


_SPACES = re.compile(r"\s+")


def _variants(text: str, quotation: _Quotation) -> list[str]:
    """The quotation as written, then with its inner marks spaced on their inner side (French)
    and unspaced (English): a passage's « » may come back as “ ”, or the other way round."""
    written = text[quotation.start : quotation.end]
    if not quotation.opening:
        return [written]
    spaced: list[str] = []
    for index in range(quotation.start, quotation.end):
        if index in quotation.closing:
            spaced.append(" ")
        spaced.append(text[index])
        if index in quotation.opening:
            spaced.append(" ")
    squeezed = written
    for index in reversed(quotation.opening):
        offset = index - quotation.start + 1
        squeezed = squeezed[:offset] + squeezed[offset:].lstrip()
    for index in reversed(quotation.closing):
        offset = index - quotation.start
        squeezed = squeezed[:offset].rstrip() + squeezed[offset:]
    return [written, "".join(spaced), _SPACES.sub(" ", squeezed)]


def check_summary(summary: Summary, passages: Mapping[PassageId, str]) -> Summary:
    """The summary, its quotations in the passages' own characters.

    Args:
        passages: The text of each passage the summary may cite: those it was written from.

    Raises:
        InvalidSummaryError: With the reason, if a sentence is empty, cites no passage or an
            unknown one, or quotes what none of its passages says.
    """
    if not summary.sentences:
        raise InvalidSummaryError(SummaryRefusal.EMPTY)
    return Summary(tuple(_checked(sentence, passages) for sentence in summary.sentences))


def _checked(sentence: SummarySentence, passages: Mapping[PassageId, str]) -> SummarySentence:
    text = sentence.text
    if not text.strip():
        raise InvalidSummaryError(SummaryRefusal.EMPTY)
    if not sentence.passage_ids:
        raise InvalidSummaryError(SummaryRefusal.NO_REFERENCE)
    if any(passage_id not in passages for passage_id in sentence.passage_ids):
        raise InvalidSummaryError(SummaryRefusal.UNKNOWN_REFERENCE)
    cited = [passages[passage_id] for passage_id in sentence.passage_ids]
    quotations = _quotations(text)
    if _has_figure(_outside(text, quotations)):
        raise InvalidSummaryError(SummaryRefusal.NUMBER_OUTSIDE_QUOTE)
    for quotation in reversed(quotations):
        text = _quoted_from_passage(text, quotation, cited)
    return SummarySentence(text=text, passage_ids=sentence.passage_ids)


# Punctuation a writer may close a quotation with although the speaker went on ("ce texte." for
# "ce texte, qui…"). A "?" or a "!" changes what was said: it must be the speaker's.
_CLOSING_PUNCTUATION = frozenset(".,;:")
_PUNCTUATION = frozenset(".,;:!?…")


def _quoted_from_passage(text: str, quotation: _Quotation, cited: list[str]) -> str:
    """``text`` with ``quotation`` in the passage's own characters.

    A closing punctuation mark found in no passage moves after the closing quote mark, unless
    punctuation already follows it: what stands between the marks is the speaker's text only.
    """
    try:
        return _replaced(text, quotation, _original(_variants(text, quotation), cited))
    except InvalidSummaryError as refused:
        trimmed = _trimmed(text, quotation)
        if trimmed is None or refused.reason is not SummaryRefusal.QUOTE_NOT_IN_PASSAGE:
            raise
    original = _original(_variants(text, trimmed), cited)
    mark, rest = text[trimmed.end], text[quotation.end + 1 :]
    moved = "" if rest.lstrip()[:1] in _PUNCTUATION else mark
    inside = text[trimmed.end + 1 : quotation.end + 1]  # spaces and the closing mark
    return _replaced(text[: trimmed.end], trimmed, original) + inside + moved + rest


def _trimmed(text: str, quotation: _Quotation) -> _Quotation | None:
    """The quotation without the closing punctuation it ends with (``end`` is that mark)."""
    end = len(text[: quotation.end].rstrip()) - 1
    if end <= quotation.start or text[end] not in _CLOSING_PUNCTUATION:
        return None
    closing = tuple(index for index in quotation.closing if index < end)
    return _Quotation(quotation.start, end, quotation.opening, closing)


def _replaced(text: str, quotation: _Quotation, original: str) -> str:
    """``text`` with what stands between the marks of ``quotation``, spaces kept, replaced."""
    written = text[quotation.start : quotation.end]
    start = quotation.start + len(written) - len(written.lstrip())
    end = quotation.end - (len(written) - len(written.rstrip()))
    return text[:start] + original + text[end:]


# A figure is a verdict or a fact the model could get wrong: it is shown only in the speaker's
# own words, inside a verified quotation (ADR-0019).
_PERCENT = re.compile(r"[%\u2030\u2031\uff05\ufe6a]|\bpour\s*cents?\b", re.IGNORECASE)


def _outside(text: str, quotations: Sequence[_Quotation]) -> str:
    """``text`` without its quotations and their marks."""
    kept, at = [], 0
    for quotation in quotations:
        kept.append(text[at : quotation.start - 1])
        at = quotation.end + 1
    kept.append(text[at:])
    return " ".join(kept)


def _has_figure(text: str) -> bool:
    """Whether ``text`` holds a number (any script), a percent sign or "pour cent"."""
    numbers = any(unicodedata.category(char) in {"Nd", "Nl", "No"} for char in text)
    return numbers or _PERCENT.search(text) is not None


_MARKS = frozenset({*_OPENERS, *_CLOSERS})


# French words that turn what follows into its opposite: a quotation cut right after one of them
# ("favorable à la retraite" out of "je ne suis pas favorable à la retraite") says the reverse
# of what was said. "n" is the elided "n’".
_NEGATIONS = frozenset(
    {"ne", "n", "pas", "plus", "jamais", "aucun", "aucune", "non", "ni", "rien", "sans", "guère"}
    | {"nullement"}
)
# The last word before an occurrence, separated from it by spaces, an apostrophe or quote marks.
_WORD_BEFORE = re.compile(r"(\w+)['’\u02bc]?[\s«“„‘\u201a\u2039\"']*$")


def _after_negation(passage: str, start: int) -> bool:
    found = _WORD_BEFORE.search(passage[:start])
    return found is not None and found.group(1).casefold() in _NEGATIONS


def _original(variants: list[str], cited: list[str]) -> str:
    """The passage's own characters for the first variant found in a cited passage.

    The evidence locator leaves out the quote marks at the edges of a quote: when the quotation
    starts or ends with an inner mark, the passage's own mark is taken back with it. An occurrence
    right after a negation is passed over: it is refused if no other cited passage holds the
    quotation.
    """
    written = variants[0].strip()
    negated = False
    for passage in cited:
        for variant in variants:
            span = locate_evidence(passage, variant)
            if span is None:
                continue
            if _after_negation(passage, span.start):
                negated = True
                break
            start, end = span.start, span.end
            if written[-1] in _MARKS:
                after = len(passage) - len(passage[end:].lstrip())
                end = after + 1 if after < len(passage) and passage[after] in _MARKS else end
            if written[0] in _MARKS:
                before = len(passage[:start].rstrip())
                start = before - 1 if before > 0 and passage[before - 1] in _MARKS else start
            return passage[start:end]
    if negated:
        raise InvalidSummaryError(SummaryRefusal.QUOTE_AFTER_NEGATION)
    raise InvalidSummaryError(SummaryRefusal.QUOTE_NOT_IN_PASSAGE)


def parse_summary_output(
    raw: str, refs: Mapping[str, PassageId], passages: Mapping[PassageId, str]
) -> Summary:
    """The summary a model gave as JSON, checked against ``passages``.

    Expected: ``{"sentences": [{"text": str, "passages": [ref, ...]}, ...]}``, where each ref is a
    key of ``refs`` (the short names the model was given, "P1", "P2"...). A passage cited twice
    by a sentence counts once.

    Raises:
        InvalidSummaryError: With the reason, if the output breaks the contract.
    """
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):  # RecursionError: nested beyond the parser's depth
        raise InvalidSummaryError(SummaryRefusal.NOT_JSON) from None
    if not isinstance(payload, dict):
        raise InvalidSummaryError(SummaryRefusal.NOT_JSON)
    items = payload.get("sentences")
    if not isinstance(items, list):
        raise InvalidSummaryError(SummaryRefusal.MALFORMED)
    return check_summary(Summary(tuple(_sentence(item, refs) for item in items)), passages)


def _sentence(item: object, refs: Mapping[str, PassageId]) -> SummarySentence:
    if not isinstance(item, dict):
        raise InvalidSummaryError(SummaryRefusal.MALFORMED)
    text, cited = item.get("text"), item.get("passages")
    if not isinstance(text, str) or not isinstance(cited, list):
        raise InvalidSummaryError(SummaryRefusal.MALFORMED)
    if not all(isinstance(ref, str) for ref in cited):
        raise InvalidSummaryError(SummaryRefusal.MALFORMED)
    if any(ref not in refs for ref in cited):
        raise InvalidSummaryError(SummaryRefusal.UNKNOWN_REFERENCE)
    return SummarySentence(
        text=text.strip(), passage_ids=tuple(dict.fromkeys(refs[ref] for ref in cited))
    )
