# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance of one passage towards a user's hypothesis (roadmap S10, docs/02-tech-study.md §2.5).

A label is about the relation between THIS passage and the hypothesis, never about the person.
The evidence is a span of the passage itself: what is shown is always the speaker's own words.
"""

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum

from paroles.domain.enums import LlmOutcome, LlmPurpose, StanceFlag, StanceLabel
from paroles.domain.errors import ConfigurationError, DomainError, InvariantViolationError


@dataclass(frozen=True, slots=True)
class Span:
    """Character offsets ``[start, end)`` in the passage, never empty."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end:
            raise InvariantViolationError(f"a span runs forward from 0: {self.start}-{self.end}")


@dataclass(frozen=True, slots=True)
class StanceResult:
    """What a classifier says of one passage: a label, flags, a confidence and the evidence.

    A passage that bears on the hypothesis (``supports``, ``contradicts``, ``nuanced``) shows
    the words it rests on; an ``off_topic`` passage shows none. ``confidence`` is None when the
    classifier gives none (a baseline). Flags are kept sorted, each once.
    """

    label: StanceLabel
    flags: tuple[StanceFlag, ...]
    confidence: float | None
    evidence: Span | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "flags", tuple(sorted(set(self.flags))))
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise InvariantViolationError(f"a confidence lies in [0, 1], not {self.confidence}")
        if self.label is StanceLabel.OFF_TOPIC and self.evidence is not None:
            raise InvariantViolationError("an off-topic passage has no evidence")
        if self.label is not StanceLabel.OFF_TOPIC and self.evidence is None:
            raise InvariantViolationError(f"a {self.label} passage shows its evidence")


# Which passages are the context of a passage (application/passage_context.py, ADR-0021): its
# neighbours in its statement, and at an edge of the statement the passage of the statement
# that touches it in the source, nothing between them; else none. Raised when the rule changes:
# it is part of what a classifier is asked, so of its prompt version.
CONTEXT_RULE = "adjacent-in-source@1"


@dataclass(frozen=True, slots=True)
class StanceInput:
    """The passage to judge, and the passages around it (shown to read it, never judged).

    The context follows :data:`CONTEXT_RULE`. A context passage of another speaker starts with
    that speaker's name: those are not the words of the person, and never the evidence.
    """

    text: str
    context_before: tuple[str, ...] = ()
    context_after: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class LlmUsage:
    """What one classification cost: tokens, euros, attempts (all paid) and seconds."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_eur: float = 0.0
    attempts: int = 0
    latency_s: float = 0.0

    def __post_init__(self) -> None:
        # A NaN cost would make the month's spending NaN, and the budget would stop blocking.
        amounts = (self.input_tokens, self.output_tokens, self.attempts, self.cost_eur)
        if not all(math.isfinite(x) and x >= 0 for x in (*amounts, self.latency_s)):
            raise InvariantViolationError("a usage counts finite, non-negative amounts")


@dataclass(frozen=True, slots=True)
class StanceOutcome:
    """A result, or the reason code of a failure (never free text), and what it cost."""

    result: StanceResult | None
    error: str | None
    usage: LlmUsage

    def __post_init__(self) -> None:
        if (self.result is None) == (self.error is None):
            raise InvariantViolationError("an outcome is either a result or an error")


@dataclass(frozen=True, slots=True)
class JudgmentKey:
    """What a stored judgment is found by, besides its passage: the normalized hypothesis and
    the exact system that judged. Another model or prompt judges again."""

    hypothesis_hash: str
    engine: str
    engine_version: str
    prompt_version: str


def month_start(now: datetime) -> datetime:
    """The first instant of the UTC month of ``now``: the period of the monthly LLM budget.

    Raises:
        InvariantViolationError: If ``now`` has no time zone.
    """
    if now.tzinfo is None:
        raise InvariantViolationError("the budget month needs a time with a time zone")
    utc = now.astimezone(UTC)
    return datetime(utc.year, utc.month, 1, tzinfo=UTC)


# Spending is summed in floating point: a sum that lands a hair under the budget is the budget.
_BUDGET_TOLERANCE_EUR = 1e-8


def over_budget(spent_eur: float, budget_eur: float) -> bool:
    """Whether the month's spending has reached the budget: no further paid call is made."""
    return spent_eur >= budget_eur - _BUDGET_TOLERANCE_EUR


# The operator is warned when the month's spending reaches this share of the budget.
BUDGET_ALERT_SHARE = 0.8


def budget_alert_due(spent_eur: float, budget_eur: float) -> bool:
    """Whether the month's spending has reached the share of the budget that warns the operator.
    Never without a budget: nothing is classified then, and nothing is spent."""
    if budget_eur <= 0:
        return False
    return spent_eur >= BUDGET_ALERT_SHARE * budget_eur - _BUDGET_TOLERANCE_EUR


_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_DECEMBER = 12


def month_span(month: str) -> tuple[datetime, datetime]:
    """The first instant of the UTC month ``YYYY-MM`` and the first instant of the next.

    Raises:
        InvariantViolationError: If ``month`` is not a month written ``YYYY-MM``.
    """
    written = _MONTH.fullmatch(month)
    if written is None:
        raise InvariantViolationError(f"a month is written YYYY-MM, not {month!r}")
    year, number = int(written[1]), int(written[2])
    following = (year + 1, 1) if number == _DECEMBER else (year, number + 1)
    return datetime(year, number, 1, tzinfo=UTC), datetime(*following, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class LlmDayCost:
    """What the calls of one UTC day cost, for one purpose and one model (``llm_usage``)."""

    day: date
    purpose: LlmPurpose
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_eur: float


@dataclass(frozen=True, slots=True)
class LlmSpending:
    """One classification paid to a provider, as the ledger records it: no text of any kind."""

    purpose: LlmPurpose
    engine: str
    engine_version: str
    prompt_version: str
    usage: LlmUsage
    outcome: LlmOutcome


class InvalidOutputReason(StrEnum):
    """Why an output was refused. A closed list: the model's own words are never repeated."""

    NOT_JSON = "not_json"
    MALFORMED = "malformed"
    UNKNOWN_LABEL = "unknown_label"
    UNKNOWN_FLAG = "unknown_flag"
    CONFIDENCE_OUT_OF_RANGE = "confidence_out_of_range"
    EVIDENCE_MISSING = "evidence_missing"
    EVIDENCE_NOT_IN_PASSAGE = "evidence_not_in_passage"


class InvalidStanceOutputError(DomainError):
    """A classifier's output breaks the contract; the message is the reason code only."""

    def __init__(self, reason: InvalidOutputReason) -> None:
        super().__init__(f"invalid stance output: {reason}")
        self.reason = reason


class ClassifierRefusedError(ConfigurationError):
    """The provider refused a request (key, model, billing): every passage would fail the same
    way. ``usage`` is what the classification had already paid before the refusal."""

    def __init__(self, message: str, *, usage: LlmUsage) -> None:
        super().__init__(message)
        self.usage = usage


# Typographic variants an LLM may not copy as they are: apostrophes, quotes, the ellipsis, the
# hyphens, minus signs and the en dash (not the em dash), the plus signs, and the invisible soft
# hyphen and joiners. The word boundaries are still checked on the en dash itself
# (:func:`_boundary_view`).
_FOLDS = {
    **dict.fromkeys("\u2019\u2018\u201b\u02bc`", "'"),
    **dict.fromkeys("\u00ab\u00bb\u201c\u201d\u201e\u201f", '"'),
    **dict.fromkeys("\u2010\u2011\u2012\u2013", "-"),  # hyphens, figure dash, en dash
    **dict.fromkeys("\u2212\ufe63\uff0d\u2796\u207b\u208b\u02d7\u2052", "-"),  # minus signs
    **dict.fromkeys("\uff0b\ufe62\u2795\u207a", "+"),
    **dict.fromkeys("\u00ad\u200b\u2060\ufeff\u180e", ""),
    "\u2026": "...",
}


# Marks that French spaces before, and that close a clause: a quote may end with one that the
# passage does not have there ("nous ne le ferons pas." in "nous ne le ferons pas, et…").
_HIGH_PUNCTUATION = frozenset(";:!?")
_CLOSING_MARKS = ".,;:!?"


def _fold(text: str) -> tuple[str, list[int]]:
    """``text`` folded for matching, and the index in ``text`` of each folded character.

    Case is ignored, a run of spaces of any kind (no-break and narrow no-break spaces, line
    breaks) counts as one space, the space before ``; : ! ?`` counts as none (French puts one
    there, a model often does not: review M-18), and the variants of :data:`_FOLDS` count as
    their plain form.
    """
    folded: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        if char.isspace():
            if folded and folded[-1] == " ":
                continue
            replacement = " "
        elif char in _HIGH_PUNCTUATION and folded and folded[-1] == " ":
            folded.pop()
            origin.pop()
            replacement = char
        else:
            lower = char.lower()
            replacement = _FOLDS.get(char, lower if len(lower) == 1 else char)
        folded.extend(replacement)
        origin.extend([index] * len(replacement))
    return "".join(folded), origin


def _clean_quote(quote: str) -> str:
    """The folded quote without what an LLM adds around an excerpt: quotes and ellipses."""
    cleaned = _fold(quote)[0].strip(' "')
    while cleaned.startswith("..."):
        cleaned = cleaned[3:].strip(' "')
    while cleaned.endswith("..."):
        cleaned = cleaned[:-3].strip(' "')
    return cleaned


# Inside a token: a hyphen between two letters or digits ("non-cumul", "soixante-quatre"), the
# sign of a number, glued to it or not ("-2 %", "- 0,8 %", "\u00b1 2 %", "+/- 2 %", "+-2 %",
# spaces folded to one), its decimal separator ("3,5", ".5"), its thousands separators ("1 500",
# "1'500"; not the space of "2017 600 000" or "2023 3 millions") and an en dash between two
# numbers ("2017\u20132022"). An en dash between two words is punctuation, as the em dash. The
# Assemblée writes a minus "\u2013\u00a00,1\u00a0%" and opens an incise "dette
# \u2013\u00a051\u00a0milliards": both read as a sign, so a quote starting right after such an
# incise is refused (41 of 81,733 clauses of the 17th legislature seed, 2 of them true minus
# signs) rather than a minus ever being dropped.
_HYPHEN, _EN_DASH, _SIGN_PAIR = "-", "\u2013", "/"
_SIGNS = frozenset("+-\u2013\u00b1\u2213")  # a set: the empty string is not a sign
_DECIMAL_SEPARATORS, _THOUSANDS_SEPARATORS = frozenset(",."), frozenset(" '")
_NUMBERS = frozenset({"Nd", "No"})  # digits and numeric symbols ("½", "⑩"), not letters ("Ⅳ")
_THOUSANDS_GROUP = 3


def _boundary_view(passage: str, folded: str, origin: list[int]) -> str:
    """``folded`` with the passage's en dashes back: the fold makes them hyphens."""
    return "".join(
        _EN_DASH if char == _HYPHEN and passage[index] == _EN_DASH else char
        for char, index in zip(folded, origin, strict=True)
    )


def _after_a_word(text: str, index: int) -> bool:
    return index > 0 and text[index - 1].isalnum()


def _starts_a_number(char: str) -> bool:
    return len(char) == 1 and unicodedata.category(char) in _NUMBERS


def _signs_a_number(text: str, index: int) -> bool:
    """Whether ``text[index]`` is the sign of the number after it, glued to it or one space away;
    the number may start with its decimal separator (",5") or be a numeric symbol ("\u00bd")."""
    if text[index] not in _SIGNS or _after_a_word(text, index):
        return False
    after = text[index + 1 : index + 4]
    if after[:1] == " ":
        after = after[1:]
    first, second = after[:1], after[1:2]
    return _starts_a_number(first) or (first in _DECIMAL_SEPARATORS and second.isdigit())


def _digits_around(text: str, index: int) -> tuple[int, int]:
    """How many digits run right before and right after ``text[index]``."""
    left = index
    while left > 0 and text[left - 1].isdigit():
        left -= 1
    right = index + 1
    while right < len(text) and text[right].isdigit():
        right += 1
    return index - left, right - index - 1


def _separates_thousands(text: str, index: int) -> bool:
    left, right = _digits_around(text, index)
    return 0 < left <= _THOUSANDS_GROUP == right


def _in_token(text: str, index: int) -> bool:
    char = text[index]
    if (
        char.isalnum()
        or _signs_a_number(text, index)
        or (char == " " and index > 0 and _signs_a_number(text, index - 1))
        or (  # "+-2 %", "2+-0,5"; not the doubled dash of "budget--2"
            char in _SIGNS
            and index + 1 < len(text)
            and not (_after_a_word(text, index) and text[index + 1] == char)
            and _signs_a_number(text, index + 1)
        )
    ):
        return True
    before = text[index - 1] if index > 0 else ""
    after = text[index + 1] if index + 1 < len(text) else ""
    if char == _SIGN_PAIR:  # "+/-"
        return before in _SIGNS and after in _SIGNS
    if char == _HYPHEN:
        return before.isalnum() and after.isalnum()
    if char in _DECIMAL_SEPARATORS:  # "3,5", and a leading one (".5", "-,5"), not an ellipsis
        return after.isdigit() and (before.isdigit() or not (before.isalnum() or before == "."))
    if char == _EN_DASH:
        return before.isdigit() and after.isdigit()
    return char in _THOUSANDS_SEPARATORS and _separates_thousands(text, index)


# Scripts written without spaces between words: no boundary can be checked between their letters.
_SPACELESS_SCRIPTS = (
    "CJK",
    "HIRAGANA",
    "KATAKANA",
    "HALFWIDTH KATAKANA",
    "THAI",
    "LAO",
    "KHMER",
    "MYANMAR",
    "TIBETAN",
    "YI",
)


def _spaceless(char: str) -> bool:
    return unicodedata.name(char, "").startswith(_SPACELESS_SCRIPTS)


def _cuts_a_word(text: str, at: int) -> bool:
    """Whether a cut of ``text`` before index ``at`` falls inside a word or a number (never
    between two letters of a script written without spaces)."""
    if not 0 < at < len(text) or _spaceless(text[at - 1]) or _spaceless(text[at]):
        return False
    return _in_token(text, at - 1) and _in_token(text, at)


def locate_quote(passage: str, quote: str) -> Span | None:
    """Where ``quote`` lies verbatim in ``passage`` (its first occurrence), or None if it does not.

    The match tolerates the typographic variants of :func:`_fold`, but the span is given in the
    passage's own characters: what is shown is always the original text, never the quote. It
    holds whole words only: a quote cut out of a longer word ("acceptable" in "inacceptable",
    "cumul" in "non-cumul") or a number ("500" in "1 500", "2 %" in "- 2 %") is not the speaker's
    words, and a quote without a letter or a digit quotes nothing. Every mark of the quote must
    be in the passage: the summary check relies on it (ADR-0019).
    """
    return _located(passage, _clean_quote(quote))


def locate_evidence(passage: str, quote: str) -> Span | None:
    """Where the evidence a classifier gave lies in ``passage``, as :func:`locate_quote`, except
    that final marks (``. , ; : ! ?``) that the passage does not have there are left out: the
    span marks the passage's own words, and a model often ends an excerpt with a period of its
    own (review M-18)."""
    wanted = _clean_quote(quote)
    return _located(passage, wanted) or _located(passage, wanted.rstrip(_CLOSING_MARKS + " "))


def _located(passage: str, wanted: str) -> Span | None:
    if not any(char.isalnum() for char in wanted):
        return None
    folded, origin = _fold(passage)
    view = _boundary_view(passage, folded, origin)
    at = folded.find(wanted)
    while at >= 0 and (_cuts_a_word(view, at) or _cuts_a_word(view, at + len(wanted))):
        at = folded.find(wanted, at + 1)
    if at < 0:
        return None
    return Span(start=origin[at], end=origin[at + len(wanted) - 1] + 1)


def _field(payload: dict[str, object], name: str) -> object:
    if name not in payload:
        raise InvalidStanceOutputError(InvalidOutputReason.MALFORMED)
    return payload[name]


def parse_stance_output(raw: str, passage: str) -> StanceResult:
    """The result an LLM gave as JSON, its evidence located in ``passage``.

    Expected: ``{"evidence": str | null, "label": str, "flags": [str], "confidence": number}``.
    The evidence of an off-topic passage is ignored.

    Raises:
        InvalidStanceOutputError: With the reason, if the output breaks the contract.
    """
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):  # RecursionError: nested beyond the parser's depth
        raise InvalidStanceOutputError(InvalidOutputReason.NOT_JSON) from None
    if not isinstance(payload, dict):
        raise InvalidStanceOutputError(InvalidOutputReason.NOT_JSON)
    label_value, flags_value = _field(payload, "label"), _field(payload, "flags")
    confidence, quote = _field(payload, "confidence"), _field(payload, "evidence")
    if not isinstance(label_value, str) or label_value not in StanceLabel:
        raise InvalidStanceOutputError(InvalidOutputReason.UNKNOWN_LABEL)
    if not isinstance(flags_value, list):
        raise InvalidStanceOutputError(InvalidOutputReason.MALFORMED)
    if any(not isinstance(flag, str) or flag not in StanceFlag for flag in flags_value):
        raise InvalidStanceOutputError(InvalidOutputReason.UNKNOWN_FLAG)
    if isinstance(confidence, bool) or not isinstance(confidence, int | float):
        raise InvalidStanceOutputError(InvalidOutputReason.MALFORMED)
    if not 0 <= confidence <= 1:
        raise InvalidStanceOutputError(InvalidOutputReason.CONFIDENCE_OUT_OF_RANGE)
    label = StanceLabel(label_value)
    evidence = None
    if label is not StanceLabel.OFF_TOPIC:
        if quote is not None and not isinstance(quote, str):
            raise InvalidStanceOutputError(InvalidOutputReason.MALFORMED)
        if quote is None or not quote.strip():
            raise InvalidStanceOutputError(InvalidOutputReason.EVIDENCE_MISSING)
        evidence = locate_evidence(passage, quote)
        if evidence is None:
            raise InvalidStanceOutputError(InvalidOutputReason.EVIDENCE_NOT_IN_PASSAGE)
    return StanceResult(
        label=label,
        flags=tuple(StanceFlag(flag) for flag in flags_value),
        confidence=float(confidence),
        evidence=evidence,
    )


_STRONG = (StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS)
_VERSIONED = re.compile(r"^[a-z0-9][a-z0-9.-]*\d[a-z0-9.-]*$")


def check_pinned_model(name: str) -> str:
    """``name`` if it names one version of an API model (``mistral-small-2603``).

    An alias (``mistral-small-latest``, ``mistral-large``) may change model without notice: a
    stored judgment would then name a model that did not make it (docs/05-roadmap.md S10).

    Raises:
        ValueError: If ``name`` is an alias.
    """
    if name.endswith("-latest") or not _VERSIONED.match(name):
        raise ValueError(f"{name!r} is an alias: pin a versioned model, e.g. mistral-small-2603")
    return name


def shown_label(result: StanceResult, min_confidence: float | None) -> StanceLabel:
    """The label to show: a strong label below ``min_confidence`` is shown as ``nuanced``.

    A wrong strong label is the worst error (docs/07-evaluation.md §7.2): under the floor, the
    passage is shown as nuanced rather than for or against. Applied when reading, so tuning the
    floor never rewrites a stored judgment; no floor, or no confidence, changes nothing.
    """
    if (
        min_confidence is not None
        and result.label in _STRONG
        and result.confidence is not None
        and result.confidence < min_confidence
    ):
        return StanceLabel.NUANCED
    return result.label


# Provisional thresholds of the NLI baseline; tuned on the dev split once it is annotated (S08b).
NLI_OFF_TOPIC_AT = 0.5
NLI_MARGIN = 0.2


def nli_label(
    entailment: float, neutral: float, contradiction: float, *, off_topic_at: float, margin: float
) -> StanceLabel:
    """The label of a natural language inference model's probabilities (baseline, S10).

    Mostly neutral (at least ``off_topic_at``): off topic. Otherwise the stronger of entailment
    and contradiction, unless they are closer than ``margin``: nuanced.
    """
    if neutral >= off_topic_at:
        return StanceLabel.OFF_TOPIC
    if abs(entailment - contradiction) < margin:
        return StanceLabel.NUANCED
    return StanceLabel.SUPPORTS if entailment > contradiction else StanceLabel.CONTRADICTS
