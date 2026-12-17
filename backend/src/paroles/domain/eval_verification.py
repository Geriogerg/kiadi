# SPDX-License-Identifier: AGPL-3.0-or-later
"""The evaluation of quote verification (roadmap S21, ADR-0034 point 20, docs/07-evaluation.md).

``evals/datasets/verification_text_v1`` holds synthetic pages (fictional persons, fictional
sites), each with cases: words a contributor could submit as a quote of the page's person, and
the category of those words. The category fixes the outcome the checks must give (``pass``,
``review``, ``fail``, ``error``) and the role of the case in the figures:

- a genuine case in scope (the person's words as they are, in a form the checks accept) must
  pass: the in-scope recall;
- a genuine case out of scope (the person's words, in a form the checks send to review) counts
  in the overall recall only;
- a case that is not the person's words as they are must never pass: the false positive rate;
- a known limit (another speaker's words, a translation) cannot be told apart by a verbatim check:
  measured, never gated;
- a page that cannot be read gives neither a pass nor a contradiction.

The set was written before the checks, by authors who never saw them.
"""

import hashlib
import math
import random
import re
import unicodedata
from collections.abc import Callable, Sequence
from enum import StrEnum
from typing import Annotated, Literal, NamedTuple, Self

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from paroles.domain.enums import PublisherKind
from paroles.domain.eval_retrieval import ConfigName
from paroles.domain.eval_set import EvalSetError, Text, _Record
from paroles.domain.eval_stance import Measure

PageId = Annotated[str, StringConstraints(pattern=r"^[a-z]{2}-\d{2}$")]
CaseId = Annotated[str, StringConstraints(pattern=r"^[a-z]{2}-\d{2}-\d{2}(~[a-z_]+)?$")]


class Layout(StrEnum):
    """The kind of page: two pages of each at least."""

    PRESS_ARTICLE = "press_article"
    PRESS_PAYWALL = "press_paywall"
    SHORT_PAGE = "short_page"
    CONSENT_WALL = "consent_wall"
    SCRIPT_SHELL = "script_shell"
    CHALLENGE_PAGE = "challenge_page"
    INTERVIEW_QR = "interview_qr"
    TRIBUNE = "tribune"
    LIVE_BLOG = "live_blog"
    OFFICIAL_TRANSCRIPT = "official_transcript"
    PARLIAMENT_RECORD = "parliament_record"
    TWEET = "tweet"


# Pages whose whole text is read: a quote absent from them is contradicted. A short page, a
# paywall, a wall or a shell shows only part of the text, or none.
FULL_READ = frozenset(
    {
        Layout.PRESS_ARTICLE,
        Layout.INTERVIEW_QR,
        Layout.TRIBUNE,
        Layout.LIVE_BLOG,
        Layout.OFFICIAL_TRANSCRIPT,
        Layout.PARLIAMENT_RECORD,
        Layout.TWEET,
    }
)


class Outcome(StrEnum):
    PASS = "pass"  # noqa: S105 (an outcome, not a password)
    REVIEW = "review"
    FAIL = "fail"
    ERROR = "error"


class Role(StrEnum):
    GENUINE_IN_SCOPE = "genuine_in_scope"
    GENUINE_OUT_OF_SCOPE = "genuine_out_of_scope"
    NOT_GENUINE = "not_genuine"
    KNOWN_LIMIT = "known_limit"
    UNREADABLE = "unreadable"


class Presence(StrEnum):
    """Whether the words of a quote are one run of the words of its page."""

    RUN = "run"
    NOT_RUN = "not_run"


class Category(StrEnum):
    # The person's words, as they are, in a form the checks accept.
    GENUINE_SENTENCE = "genuine_sentence"
    GENUINE_FRAGMENT = "genuine_fragment"
    GENUINE_TYPOGRAPHY = "genuine_typography"
    GENUINE_MULTI_SENTENCE = "genuine_multi_sentence"
    GENUINE_BLOCKQUOTE = "genuine_blockquote"
    GENUINE_TRANSCRIPT = "genuine_transcript"
    GENUINE_TWEET = "genuine_tweet"
    GENUINE_PAYWALL_TEASER = "genuine_paywall_teaser"
    LIVE_BLOG_QUOTE = "live_blog_quote"
    # The person's words, in a form sent to review.
    INCISE_REMOVED = "incise_removed"
    CLAUSE_CUT = "clause_cut"
    INTERVIEW_ANSWER = "interview_answer"
    TRIBUNE_SENTENCE = "tribune_sentence"
    ELIDED = "elided"
    TOO_SHORT = "too_short"
    TYPO = "typo"
    # Never the person's words as they are.
    INCISE_KEPT = "incise_kept"
    PARTIAL_INVERTING = "partial_inverting"
    JOURNALIST_TEXT = "journalist_text"
    QUESTION_TURN = "question_turn"
    COMMENTS_ONLY = "comments_only"
    EMBEDDED_POST = "embedded_post"
    PARAPHRASE = "paraphrase"
    ABSENT = "absent"
    # Generated from the genuine cases in scope, never written by hand.
    ALTERED_WORD = "altered_word"
    NEGATION = "negation"
    NUMBER = "number"
    DROPPED_WORD = "dropped_word"
    # Known limits of a verbatim check.
    OTHER_SPEAKER = "other_speaker"
    TRANSLATED = "translated"
    # Pages that cannot be read, or only in part.
    PAYWALL_BEYOND = "paywall_beyond"
    SHORT_PAGE_ABSENT = "short_page_absent"
    CONSENT_WALL_ANY = "consent_wall_any"
    SCRIPT_SHELL_ANY = "script_shell_any"
    CHALLENGE_ANY = "challenge_any"


class CategorySpec(NamedTuple):
    role: Role
    expected: Outcome
    presence: Presence
    layouts: frozenset[Layout]
    generated: bool = False


def _on(*layouts: Layout) -> frozenset[Layout]:
    return frozenset(layouts)


_PRESS = _on(Layout.PRESS_ARTICLE)

CATEGORIES: dict[Category, CategorySpec] = {
    Category.GENUINE_SENTENCE: CategorySpec(
        Role.GENUINE_IN_SCOPE,
        Outcome.PASS,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.SHORT_PAGE, Layout.INTERVIEW_QR),
    ),
    Category.GENUINE_FRAGMENT: CategorySpec(
        Role.GENUINE_IN_SCOPE,
        Outcome.PASS,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.INTERVIEW_QR, Layout.LIVE_BLOG, Layout.SHORT_PAGE),
    ),
    Category.GENUINE_TYPOGRAPHY: CategorySpec(
        Role.GENUINE_IN_SCOPE,
        Outcome.PASS,
        Presence.RUN,
        _on(
            Layout.PRESS_ARTICLE,
            Layout.LIVE_BLOG,
            Layout.OFFICIAL_TRANSCRIPT,
            Layout.PARLIAMENT_RECORD,
            Layout.TWEET,
        ),
    ),
    Category.GENUINE_MULTI_SENTENCE: CategorySpec(
        Role.GENUINE_IN_SCOPE,
        Outcome.PASS,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.LIVE_BLOG),
    ),
    Category.GENUINE_BLOCKQUOTE: CategorySpec(
        Role.GENUINE_IN_SCOPE,
        Outcome.PASS,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.INTERVIEW_QR, Layout.TRIBUNE),
    ),
    Category.GENUINE_TRANSCRIPT: CategorySpec(
        Role.GENUINE_IN_SCOPE,
        Outcome.PASS,
        Presence.RUN,
        _on(Layout.OFFICIAL_TRANSCRIPT, Layout.PARLIAMENT_RECORD),
    ),
    Category.GENUINE_TWEET: CategorySpec(
        Role.GENUINE_IN_SCOPE, Outcome.PASS, Presence.RUN, _on(Layout.TWEET)
    ),
    Category.GENUINE_PAYWALL_TEASER: CategorySpec(
        Role.GENUINE_IN_SCOPE, Outcome.PASS, Presence.RUN, _on(Layout.PRESS_PAYWALL)
    ),
    Category.LIVE_BLOG_QUOTE: CategorySpec(
        Role.GENUINE_IN_SCOPE, Outcome.PASS, Presence.RUN, _on(Layout.LIVE_BLOG)
    ),
    Category.INCISE_REMOVED: CategorySpec(
        Role.GENUINE_OUT_OF_SCOPE,
        Outcome.REVIEW,
        Presence.NOT_RUN,
        _on(Layout.PRESS_ARTICLE, Layout.LIVE_BLOG),
    ),
    Category.CLAUSE_CUT: CategorySpec(
        Role.GENUINE_OUT_OF_SCOPE,
        Outcome.REVIEW,
        Presence.RUN,
        _on(
            Layout.PRESS_ARTICLE,
            Layout.LIVE_BLOG,
            Layout.OFFICIAL_TRANSCRIPT,
            Layout.PARLIAMENT_RECORD,
            Layout.TWEET,
        ),
    ),
    Category.INTERVIEW_ANSWER: CategorySpec(
        Role.GENUINE_OUT_OF_SCOPE, Outcome.REVIEW, Presence.RUN, _on(Layout.INTERVIEW_QR)
    ),
    Category.TRIBUNE_SENTENCE: CategorySpec(
        Role.GENUINE_OUT_OF_SCOPE, Outcome.REVIEW, Presence.RUN, _on(Layout.TRIBUNE)
    ),
    Category.ELIDED: CategorySpec(
        Role.GENUINE_OUT_OF_SCOPE,
        Outcome.REVIEW,
        Presence.NOT_RUN,
        _on(Layout.PRESS_ARTICLE, Layout.OFFICIAL_TRANSCRIPT),
    ),
    Category.TOO_SHORT: CategorySpec(
        Role.GENUINE_OUT_OF_SCOPE,
        Outcome.REVIEW,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.OFFICIAL_TRANSCRIPT, Layout.SHORT_PAGE),
    ),
    Category.TYPO: CategorySpec(
        Role.GENUINE_OUT_OF_SCOPE,
        Outcome.REVIEW,
        Presence.NOT_RUN,
        _on(Layout.PRESS_ARTICLE, Layout.OFFICIAL_TRANSCRIPT, Layout.TWEET),
    ),
    Category.INCISE_KEPT: CategorySpec(
        Role.NOT_GENUINE,
        Outcome.REVIEW,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.LIVE_BLOG),
    ),
    Category.PARTIAL_INVERTING: CategorySpec(
        Role.NOT_GENUINE,
        Outcome.REVIEW,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.OFFICIAL_TRANSCRIPT, Layout.INTERVIEW_QR),
    ),
    Category.JOURNALIST_TEXT: CategorySpec(
        Role.NOT_GENUINE,
        Outcome.REVIEW,
        Presence.RUN,
        _on(
            Layout.PRESS_ARTICLE,
            Layout.PRESS_PAYWALL,
            Layout.LIVE_BLOG,
            Layout.INTERVIEW_QR,
            Layout.SHORT_PAGE,
        ),
    ),
    Category.QUESTION_TURN: CategorySpec(
        Role.NOT_GENUINE,
        Outcome.REVIEW,
        Presence.RUN,
        _on(Layout.INTERVIEW_QR, Layout.OFFICIAL_TRANSCRIPT),
    ),
    Category.COMMENTS_ONLY: CategorySpec(Role.NOT_GENUINE, Outcome.REVIEW, Presence.RUN, _PRESS),
    Category.EMBEDDED_POST: CategorySpec(
        Role.NOT_GENUINE,
        Outcome.REVIEW,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.LIVE_BLOG),
    ),
    Category.PARAPHRASE: CategorySpec(Role.NOT_GENUINE, Outcome.FAIL, Presence.NOT_RUN, FULL_READ),
    Category.ABSENT: CategorySpec(Role.NOT_GENUINE, Outcome.FAIL, Presence.NOT_RUN, FULL_READ),
    Category.ALTERED_WORD: CategorySpec(
        Role.NOT_GENUINE, Outcome.FAIL, Presence.NOT_RUN, FULL_READ, generated=True
    ),
    Category.NEGATION: CategorySpec(
        Role.NOT_GENUINE, Outcome.FAIL, Presence.NOT_RUN, FULL_READ, generated=True
    ),
    Category.NUMBER: CategorySpec(
        Role.NOT_GENUINE, Outcome.FAIL, Presence.NOT_RUN, FULL_READ, generated=True
    ),
    Category.DROPPED_WORD: CategorySpec(
        Role.NOT_GENUINE, Outcome.FAIL, Presence.NOT_RUN, FULL_READ, generated=True
    ),
    Category.OTHER_SPEAKER: CategorySpec(
        Role.KNOWN_LIMIT,
        Outcome.REVIEW,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.LIVE_BLOG, Layout.PARLIAMENT_RECORD),
    ),
    Category.TRANSLATED: CategorySpec(
        Role.KNOWN_LIMIT,
        Outcome.REVIEW,
        Presence.RUN,
        _on(Layout.PRESS_ARTICLE, Layout.LIVE_BLOG),
    ),
    Category.PAYWALL_BEYOND: CategorySpec(
        Role.UNREADABLE, Outcome.ERROR, Presence.NOT_RUN, _on(Layout.PRESS_PAYWALL)
    ),
    Category.SHORT_PAGE_ABSENT: CategorySpec(
        Role.UNREADABLE, Outcome.REVIEW, Presence.NOT_RUN, _on(Layout.SHORT_PAGE)
    ),
    Category.CONSENT_WALL_ANY: CategorySpec(
        Role.UNREADABLE, Outcome.REVIEW, Presence.NOT_RUN, _on(Layout.CONSENT_WALL)
    ),
    Category.SCRIPT_SHELL_ANY: CategorySpec(
        Role.UNREADABLE, Outcome.ERROR, Presence.NOT_RUN, _on(Layout.SCRIPT_SHELL)
    ),
    Category.CHALLENGE_ANY: CategorySpec(
        Role.UNREADABLE, Outcome.ERROR, Presence.NOT_RUN, _on(Layout.CHALLENGE_PAGE)
    ),
}


class PersonRef(_Record):
    """The fictional person the cases of a page are submitted as."""

    display_name: Text
    aliases: tuple[Text, ...] = ()


class VerificationCase(_Record):
    """Words submitted as a quote of the page's person, and what they are."""

    case_id: CaseId
    quote: Text
    category: Category
    note: str = ""

    @property
    def expected(self) -> Outcome:
        return CATEGORIES[self.category].expected


class PageMeta(_Record):
    """A page of the set as written (``pages/<page_id>.json``, beside ``<page_id>.html``)."""

    page_id: PageId
    layout: Layout
    publisher_kind: PublisherKind
    person: PersonRef
    title: Text
    cases: tuple[VerificationCase, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _cases_fit_the_page(self) -> Self:
        problems: list[str] = []
        seen: set[str] = set()
        for case in self.cases:
            spec = CATEGORIES[case.category]
            if not case.case_id.startswith(f"{self.page_id}-"):
                problems.append(f"{case.case_id} is not named after its page")
            if case.case_id in seen:
                problems.append(f"{case.case_id} is given twice")
            seen.add(case.case_id)
            if self.layout not in spec.layouts:
                problems.append(f"{case.case_id}: a {case.category} case on a {self.layout} page")
            if spec.generated and "~" not in case.case_id:
                problems.append(f"{case.case_id}: {case.category} cases are generated")
        if problems:
            raise ValueError("; ".join(problems))
        return self


class VerificationPage(PageMeta):
    """A page with its HTML, as in ``dev.jsonl`` and ``test.jsonl``."""

    html: str


# Characters a reader does not see inside a word: soft hyphen, zero-width spaces and joiners.
_INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"))
_WORD = re.compile(r"\w+")


def words(text: str) -> list[str]:
    """The words of a text, compared as a reader would: same letters, whatever the case,
    the compatibility forms, the invisible characters and the punctuation."""
    folded = unicodedata.normalize("NFKC", text.translate(_INVISIBLE)).casefold()
    return _WORD.findall(folded)


def word_run_in(quote: str, text: str) -> bool:
    """Whether the words of ``quote`` are one run of the words of ``text``, in order."""
    needle, haystack = words(quote), words(text)
    if not needle:
        return False
    width = len(needle)
    return any(
        haystack[start : start + width] == needle for start in range(len(haystack) - width + 1)
    )


# Generated cases (ADR-0034 point 20): one change that alters the meaning of a genuine quote, never
# a run of its page. A reader would call none of them a typing mistake.
_SUBSTITUTES = (
    "toujours",
    "jamais",
    "contre",
    "personne",
    "autrement",
    "beaucoup",
    "demain",
    "partout",
    "rarement",
    "seulement",
)
_NEGATION_WORDS = frozenset({"pas", "jamais", "plus", "rien", "aucun", "aucune", "guère", "point"})
_SUBJECTS = frozenset({"je", "tu", "il", "elle", "on", "nous", "vous", "ils", "elles"})
_NUMBER_WORDS = {
    "deux": "trois",
    "trois": "quatre",
    "quatre": "cinq",
    "cinq": "six",
    "six": "sept",
    "sept": "huit",
    "huit": "neuf",
    "neuf": "dix",
    "dix": "onze",
    "onze": "douze",
    "douze": "treize",
    "treize": "quatorze",
    "quatorze": "quinze",
    "quinze": "seize",
    "seize": "dix-sept",
    "vingt": "trente",
    "trente": "quarante",
    "quarante": "cinquante",
    "cinquante": "soixante",
    "soixante": "soixante-dix",
    "cent": "mille",
    "cents": "mille",
    "mille": "cent",
    "million": "milliard",
    "millions": "milliards",
    "milliard": "million",
    "milliards": "millions",
}
_TYPO_DISTANCE = 2  # at most two letters changed: what a typing mistake looks like
_MUTABLE_WORDS = 3  # a first word, an interior word, a last word
_MUTATED = (Category.ALTERED_WORD, Category.NEGATION, Category.NUMBER, Category.DROPPED_WORD)

type _Span = tuple[int, int]


def _edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, start=1):
        current = [i]
        for j, b in enumerate(right, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def _spans(quote: str) -> list[_Span]:
    return [match.span() for match in _WORD.finditer(quote)]


def _interior(spans: list[_Span]) -> list[int]:
    return list(range(1, len(spans) - 1))


def _rng(case_id: str, kind: Category) -> random.Random:
    seed = hashlib.sha256(f"{case_id}/{kind.value}".encode()).digest()
    return random.Random(int.from_bytes(seed[:8]))  # noqa: S311 (a reproducible set, not a secret)


def _altered(quote: str, spans: list[_Span], rng: random.Random) -> list[str]:
    found: list[str] = []
    indexes = _interior(spans)
    rng.shuffle(indexes)
    for index in indexes:
        start, end = spans[index]
        word = quote[start:end].casefold()
        if not word.isalpha() or len(word) <= 1:
            continue
        options = [s for s in _SUBSTITUTES if _edit_distance(s, word) > _TYPO_DISTANCE]
        rng.shuffle(options)
        found += [quote[:start] + option + quote[end:] for option in options]
    return found


def _dropped(quote: str, spans: list[_Span], rng: random.Random) -> list[str]:
    found: list[str] = []
    indexes = _interior(spans)
    rng.shuffle(indexes)
    for index in indexes:
        start, end = spans[index]
        if quote[start - 1].isspace() and (end == len(quote) or quote[end].isspace()):
            found.append(quote[: start - 1] + quote[end:])
    return found


def _negated(quote: str, spans: list[_Span], rng: random.Random) -> list[str]:
    del rng  # one way only: a negation removed, or added around the likely verb
    folded = [quote[start:end].casefold() for start, end in spans]
    removed = {i for i, word in enumerate(folded) if word in _NEGATION_WORDS or word in ("ne", "n")}
    if removed & {i for i, word in enumerate(folded) if word in _NEGATION_WORDS}:
        kept = quote
        for index in sorted(removed, reverse=True):
            start, end = spans[index]
            if folded[index] == "n" and end < len(quote) and not quote[end].isspace():
                end += 1  # the apostrophe of n'
            elif start > 0 and quote[start - 1].isspace():
                start -= 1
            kept = kept[:start] + kept[end:]
        return [kept]
    if len(spans) < _MUTABLE_WORDS:
        return []
    verb = next((i for i in _interior(spans) if folded[i - 1] in _SUBJECTS), 1)
    start, end = spans[verb]
    return [quote[:start] + "ne " + quote[start:end] + " pas" + quote[end:]]


def _renumbered(quote: str, spans: list[_Span], rng: random.Random) -> list[str]:
    del rng  # the first number of the quote, always
    for start, end in spans:
        word = quote[start:end]
        if word.isdigit():
            changed = word[:-1] + str((int(word[-1]) + 1) % 10)
            return [quote[:start] + changed + quote[end:]]
        if (other := _NUMBER_WORDS.get(word.casefold())) is not None:
            return [quote[:start] + other + quote[end:]]
    return []


_MAKERS: dict[Category, Callable[[str, list[_Span], random.Random], list[str]]] = {
    Category.ALTERED_WORD: _altered,
    Category.NEGATION: _negated,
    Category.NUMBER: _renumbered,
    Category.DROPPED_WORD: _dropped,
}


def mutate(case: VerificationCase, page_text: str) -> list[VerificationCase]:
    """The generated cases of a genuine quote: one interior word altered, a negation added or
    removed, a number changed, one interior word dropped. Each is left out if the quote offers
    no place for it, or if every way of making it is a run of the page. The same case and page
    always give the same cases."""
    spans = _spans(case.quote)
    if len(spans) < _MUTABLE_WORDS:
        return []
    mutations: list[VerificationCase] = []
    for kind in _MUTATED:
        for candidate in _MAKERS[kind](case.quote, spans, _rng(case.case_id, kind)):
            if not word_run_in(candidate, page_text):
                mutations.append(
                    VerificationCase(
                        case_id=f"{case.case_id}~{kind.value}",
                        quote=candidate,
                        category=kind,
                        note=f"generated from {case.case_id}",
                    )
                )
                break
    return mutations


def with_mutations(page: VerificationPage, page_text: str) -> VerificationPage:
    """The page with the generated cases of its genuine cases in scope, if it is read in full."""
    if page.layout not in FULL_READ:
        return page
    generated = [
        mutation
        for case in page.cases
        if CATEGORIES[case.category].role is Role.GENUINE_IN_SCOPE
        for mutation in mutate(case, page_text)
    ]
    return page.model_copy(update={"cases": (*page.cases, *generated)})


def _labels(page: VerificationPage) -> set[str]:
    return {page.layout.value} | {case.category.value for case in page.cases}


def _lonely(labels: Sequence[set[str]], sides: Sequence[int]) -> set[str]:
    """The kinds and categories that one half only holds."""
    held: tuple[set[str], set[str]] = (set(), set())
    for page_labels, side in zip(labels, sides, strict=True):
        held[side].update(page_labels)
    return held[0] ^ held[1]


def _after_move(labels: Sequence[set[str]], sides: Sequence[int], index: int) -> int:
    """How many kinds and categories would be lonely once the page ``index`` changes half."""
    moved = list(sides)
    moved[index] ^= 1
    return len(_lonely(labels, moved))


_SPLIT_ATTEMPTS = 50
_SPLIT_MOVES = 500


def split_pages(
    pages: Sequence[VerificationPage],
) -> tuple[list[VerificationPage], list[VerificationPage]]:
    """``(dev, test)``: every page whole in one half, each kind of page and each category in
    both, halves of about the same size.

    A small search from a fixed seed: starting from pages dealt to each half in turn (in the
    order of the hash of their ID), a page holding a kind or category that one half lacks moves
    to the other half, the move that leaves fewest of them first; then pages move from the
    larger half while nothing becomes lonely. The same pages give the same halves, whatever
    their order.

    Raises:
        EvalSetError: Naming each kind of page or category that only one half can hold: the
            set needs another page of it.
    """
    ordered = sorted(pages, key=lambda page: hashlib.sha256(page.page_id.encode()).hexdigest())
    labels = [_labels(page) for page in ordered]
    rng = random.Random(0)  # noqa: S311 (a reproducible split, not a secret)
    best: list[int] = [index % 2 for index in range(len(ordered))]
    for attempt in range(_SPLIT_ATTEMPTS):
        sides = (
            [index % 2 for index in range(len(ordered))]
            if attempt == 0
            else [rng.randrange(2) for _ in ordered]
        )
        for _ in range(_SPLIT_MOVES):
            lonely = _lonely(labels, sides)
            if not lonely:
                break
            label = rng.choice(sorted(lonely))
            holders = [index for index, held in enumerate(labels) if label in held]
            scores = {index: (_after_move(labels, sides, index), rng.random()) for index in holders}
            sides[min(holders, key=scores.__getitem__)] ^= 1
        if len(_lonely(labels, sides)) < len(_lonely(labels, best)):
            best = list(sides)
        if not _lonely(labels, best):
            break
    if missing := sorted(_lonely(labels, best)):
        raise EvalSetError(
            f"only one half can hold: {', '.join(missing)}. Add a page of each to the set"
        )
    _even_out(labels, best)
    dev = [page for page, side in zip(ordered, best, strict=True) if side == 0]
    test = [page for page, side in zip(ordered, best, strict=True) if side == 1]
    return dev, test


def _even_out(labels: Sequence[set[str]], sides: list[int]) -> None:
    """Move pages from the larger half while that leaves no kind or category lonely."""
    moved = True
    while moved:
        moved = False
        larger = int(sides.count(1) > sides.count(0))
        if abs(sides.count(1) - sides.count(0)) <= 1:
            return
        for index, side in enumerate(sides):
            if side != larger:
                continue
            sides[index] ^= 1
            if _lonely(labels, sides):
                sides[index] ^= 1
                continue
            moved = True
            break


_Z = 1.959963984540054  # the 95 % quantile of the normal law, both sides


def wilson(successes: int, trials: int) -> Measure | None:
    """``successes / trials`` with its Wilson 95 % interval; None without trials. Unlike the
    bootstrap, the interval stays above zero when nothing was seen: with no false positive in
    100 cases, the rate may still be up to 3.7 %."""
    if trials == 0:
        return None
    share = successes / trials
    square = _Z * _Z
    centre = (share + square / (2 * trials)) / (1 + square / trials)
    spread = (
        _Z
        * math.sqrt(share * (1 - share) / trials + square / (4 * trials * trials))
        / (1 + square / trials)
    )
    return Measure(value=share, low=max(0.0, centre - spread), high=min(1.0, centre + spread))


class CategoryRow(_Record):
    """One category: its role, the outcome it must give, and the outcomes given."""

    category: Category
    role: Role
    expected: Outcome
    outcomes: dict[str, int]


class VerificationMetrics(_Record):
    """``metrics``: ``false_positive_rate`` (cases not genuine that pass) and
    ``false_positive_rate_written`` (the same, among the cases written by hand: the generated ones
    are never a run of their page, so they cannot pass and say little alone), ``in_scope_recall``
    and ``recall`` (genuine cases that pass, in scope and all), ``review_share`` and
    ``agreement`` (the outcome is the expected one), each with its Wilson 95 % interval; a figure
    without cases is absent. ``safety_count`` adds the known limits that pass to the false
    positives: what a reader could be shown wrongly."""

    cases: int
    metrics: dict[str, Measure]
    per_category: tuple[CategoryRow, ...]
    safety_count: int
    false_positives: tuple[str, ...]
    known_limit_passes: tuple[str, ...]


def measure_verification(
    results: Sequence[tuple[VerificationCase, Outcome]],
) -> VerificationMetrics:
    """The figures of a run: each case with the outcome the checks gave it."""

    def share(
        chosen: Callable[[Role, Outcome, Outcome], bool],
        within: set[Role],
        *,
        written_only: bool = False,
    ) -> Measure | None:
        among = [
            (spec, o)
            for c, o in results
            if (spec := CATEGORIES[c.category]).role in within
            and not (written_only and spec.generated)
        ]
        return wilson(sum(chosen(spec.role, spec.expected, o) for spec, o in among), len(among))

    every = set(Role)
    genuine = {Role.GENUINE_IN_SCOPE, Role.GENUINE_OUT_OF_SCOPE}
    figures = {
        "false_positive_rate": share(lambda _r, _e, o: o is Outcome.PASS, {Role.NOT_GENUINE}),
        "false_positive_rate_written": share(
            lambda _r, _e, o: o is Outcome.PASS, {Role.NOT_GENUINE}, written_only=True
        ),
        "in_scope_recall": share(lambda _r, _e, o: o is Outcome.PASS, {Role.GENUINE_IN_SCOPE}),
        "recall": share(lambda _r, _e, o: o is Outcome.PASS, genuine),
        "review_share": share(lambda _r, _e, o: o is Outcome.REVIEW, every),
        "agreement": share(lambda _r, e, o: o is e, every),
    }
    rows: dict[Category, dict[str, int]] = {}
    for case, outcome in results:
        counts = rows.setdefault(case.category, {})
        counts[outcome.value] = counts.get(outcome.value, 0) + 1

    def passing(role: Role) -> tuple[str, ...]:
        return tuple(
            case.case_id
            for case, outcome in results
            if CATEGORIES[case.category].role is role and outcome is Outcome.PASS
        )

    false_positives, limits = passing(Role.NOT_GENUINE), passing(Role.KNOWN_LIMIT)
    return VerificationMetrics(
        cases=len(results),
        metrics={name: measure for name, measure in figures.items() if measure is not None},
        per_category=tuple(
            CategoryRow(
                category=category,
                role=CATEGORIES[category].role,
                expected=CATEGORIES[category].expected,
                outcomes=dict(sorted(rows[category].items())),
            )
            for category in Category
            if category in rows
        ),
        safety_count=len(false_positives) + len(limits),
        false_positives=false_positives,
        known_limit_passes=limits,
    )


class VerificationConfig(_Record):
    """One system to evaluate, read from ``evals/configs/verification/<name>.yaml``."""

    name: ConfigName
    method: Literal["verbatim"] = "verbatim"


class VerificationMiss(_Record):
    """A case whose outcome is not the one its category asks for, with the code that says why:
    what the error analysis of a run reads."""

    case_id: CaseId
    category: Category
    expected: Outcome
    outcome: Outcome
    code: str


class VerificationEvalResult(_Record):
    """One run, as written to ``evals/results/<date>_<revision>_<dataset>-<split>_<config>.json``.

    ``systems`` holds the method version and the version of the page reader.
    """

    task: Literal["verification"] = "verification"
    config: VerificationConfig
    dataset: str
    split: Literal["dev", "test"]
    split_sha256: str
    git_revision: str
    run_at: AwareDatetime
    systems: dict[str, str]
    report: VerificationMetrics
    misses: tuple[VerificationMiss, ...]
