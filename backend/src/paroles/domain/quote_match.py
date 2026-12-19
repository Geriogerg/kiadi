# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding a quote, word for word, in the text of its source (roadmap S21, ADR-0034 point 2).

A quote passes only when its words are on the page, as they are, in one piece: one or more
whole sentences of a quotation, or a whole quotation, at least four words unless it is the whole
quotation; between quotation marks unless the text is an official or parliament record (where
every word is the speaker's), never in a question of an interview or a press conference, never
across two quotations, never with an incise of the journalist or an ellipsis inside. Words
found in any other form go to review, with a code that says which. A score is never enough:
« je ne soutiens pas ce projet » is one word away from « je soutiens ce projet ».

A number is one word with its sign and its digit groups, and a percent, currency or degree sign
is a word: « -5 % » is never « 5 % », nor « 1,5 » « 1 5 ». A quote ending on a statement's mark
where the page asks a question, or the reverse, goes to review; so do words that match only once
their accents are left out.

Words absent from the page are contradicted (``fail``) only when the page was read in full:
an article of at least 120 words, no paywall, no anti-robot page. Otherwise they go to review,
or give an error when the page could not be read (ADR-0009: unverifiable). A sentence that
differs from the page by a typo only (at most two words, each at most two letters away, never a
negation or a number) goes to review.

A tweet is its author's own text, read in full: no quotation marks needed, any whole sentence
or the whole tweet passes, whatever its length; but words the tweet itself puts between
quotation marks are another speaker's, or may be: a quote that holds any of them, or that a
quotation mark of any kind faces right before or right after it, goes to review.

The text stored for a quote that passes is the page's own: its characters from the first word to
the last, and the sentence's final mark if it follows, never a quotation mark. Words found as
they are but held for review carry the page's characters the same way (S25): a moderator who
approves them approves those, never the contributor's typing. Words not found carry none.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from paroles.domain.entry_format import remove_hidden
from paroles.domain.enums import CheckResult, PublisherKind
from paroles.domain.sentences import split_sentences

READ_IN_FULL_WORDS = 120  # fewer words: a brief, a wall, a teaser; absence proves nothing
MIN_WORDS = 4  # fewer words, and not a whole quotation: too short to stand alone
INCISE_MAX_WORDS = 8  # a journalist's incise: « …, a-t-elle affirmé, … »
TYPO_EDITS = 2  # letters changed in a word for it to be a typing mistake
TYPO_WORDS = 2  # words with a typing mistake in one quote

VERBATIM = "verbatim"
# The version of the checks: stored with every outcome, raised whenever an outcome can change.
METHOD_VERSION = "verbatim/4"


class Context(StrEnum):
    PAGE = "page"  # a web page: an article, a transcript, a record
    AUTHOR_TEXT = "author_text"  # a text written by the person: a tweet


@dataclass(frozen=True, slots=True)
class Paragraph:
    """A paragraph of the article; ``quote`` when the page sets it apart as a quotation (a pull
    quote, ``<blockquote>``)."""

    text: str
    quote: bool = False


@dataclass(frozen=True, slots=True)
class PageText:
    """What was read of a page: the article in paragraphs, everything a reader sees
    (``full_text``: comments, embedded posts…), and whether the page was cut by a paywall or
    could not be read at all (an anti-robot page, an application that needs JavaScript). Its
    ``title`` is the one the page gives itself, if any: a new source takes it."""

    paragraphs: tuple[Paragraph, ...]
    full_text: str = ""
    paywalled: bool = False
    unreadable: bool = False
    title: str | None = None


@dataclass(frozen=True, slots=True)
class TextMatch:
    """What the words' check found: its ``code`` (the first reason the words are held, in a
    fixed order) and the other reasons in ``also``; ``text``, the page's own characters."""

    result: CheckResult
    code: str
    text: str | None = None
    also: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Token:
    start: int
    end: int
    word: str
    hashtag: bool
    mention: bool
    symbol: bool = False


@dataclass(slots=True)
class _Prepared:
    text: str
    tokens: list[_Token]
    regions: list[tuple[int, int]]
    question: bool
    starts: set[int] = field(default_factory=set)
    ends: set[int] = field(default_factory=set)


# Soft hyphen, zero-width spaces and joiners: invisible inside a word.
_HIDDEN_IN_WORDS = "\u00ad\u200b\u200c\u200d\u2060\ufeff"
# A number is one word with its sign and its digit groups (« -5 », « 1 200 », « 1,5 »); a
# percent, currency or degree sign is a word of its own: changing or dropping one changes the
# quote, and the stored text keeps it.
_DIGIT_GROUP_SPACES = " \u00a0\u202f\u2009"
_SIGNS = "-+\u2212"
_SYMBOLS = "%\u2030\u20ac$\u00a3\u00a5\u00b0"
_TOKEN = re.compile(
    rf"(?P<number>(?:(?<![\w.,])[{_SIGNS}](?=\d))?"
    rf"(?:(?<!\d)\d{{1,3}}(?:[{_DIGIT_GROUP_SPACES}]\d{{3}})+(?!\d)|\d+)(?:[.,]\d+)*(?!\w))"
    rf"|(?P<symbol>[{_SYMBOLS}])"
    rf"|[\w{_HIDDEN_IN_WORDS}]+"
)
_NUMBER_SPELLING = str.maketrans({" ": None, "\u2212": "-"})
_INVISIBLE = dict.fromkeys(map(ord, _HIDDEN_IN_WORDS))
_LABEL = re.compile(
    r"^\s*(?:(?P<question>q|question)|r|réponse)\s*[-\u2013\u2014:.]\s+", re.IGNORECASE
)
_ELLIPSIS = re.compile(r"\u2026|\.\.\.")
_QUOTE_ELLIPSIS = re.compile(
    r"\s*(?:\[\s*(?:\u2026|\.\.\.)\s*\]|\(\s*(?:\u2026|\.\.\.)\s*\)|\u2026|\.\.\.)\s*"
)
_SEPARATOR = re.compile(r",|;|\s[\u2013\u2014-]\s|[()]")
_INVERSION = re.compile(r"\b\w+-t-(?:il|elle|on|ils|elles)\b|\b\w+-(?:il|elle|on|ils|elles)\b")
_FINAL_MARK = re.compile(r"\s?[.!?\u2026]+")
_QUOTE_END = re.compile(r"([.!?\u2026]+)[\s\u00bb\u201d\u203a\"]*$")
_SPACES = re.compile(r"\s+")
_KEPT_SPACES = frozenset({"\u00a0", "\u202f"})  # the no-break spaces of French typography
_QUOTATION_MARKS = '\u00ab\u00bb\u201c\u201d\u201e"\u2039\u203a'
# The marks a tweet may quote another speaker with (ADR-0034 point 14): wider than those an
# article's quote must stand within (point 2), since in a tweet a mark only sends to review.
# Each pair is an opening mark and a closing one; a symmetric mark opens and closes alike.
_TWEET_PAIRS = tuple(
    (chr(opening), chr(closing))
    for opening, closing in (
        (0xAB, 0xBB),  # guillemets
        (0x201C, 0x201D),  # double quotes, high
        (0x201E, 0x201C),  # double quotes, low then high
        (0x201E, 0x201D),
        (0x201F, 0x201D),
        (0x2018, 0x2019),  # single quotes, high
        (0x201A, 0x2018),  # single quotes, low then high
        (0x201A, 0x2019),
        (0x201B, 0x2019),
        (0x2039, 0x203A),  # single chevrons
        (0x300C, 0x300D),  # corner brackets
        (0x300E, 0x300F),
        (0x60, 0xB4),  # backtick, acute accent
    )
)
_SYMMETRIC_MARKS = frozenset(map(chr, (0x22, 0x27, 0xFF02, 0xFF07)))
_TWEET_MARKS = frozenset(mark for pair in _TWEET_PAIRS for mark in pair) | _SYMMETRIC_MARKS
_APOSTROPHES = frozenset(map(chr, (0x27, 0x2019)))
_AFTER_A_QUOTE = frozenset(".!?,;:" + chr(0x2026))


def _word_list(words: str) -> frozenset[str]:
    return frozenset(words.split())


_SPEECH_WORDS = _word_list(
    "dit dis déclare déclaré affirme affirmé assure assuré explique expliqué poursuit "
    "poursuivi insiste insisté ajoute ajouté estime estimé souligne souligné martèle martelé "
    "précise précisé lance lancé rappelle rappelé confie confié prévient prévenu tranche "
    "tranché résume résumé glisse glissé indique indiqué répond répondu réplique répliqué "
    "conclut conclu avance avancé juge jugé note noté observe observé regrette regretté "
    "reconnaît reconnu admet admis dénonce dénoncé déplore déploré promet promis ironise "
    "ironisé plaide plaidé tempête fustige fustigé avertit averti raconte raconté détaille "
    "détaillé nuance nuancé commente commenté écrit annonce annoncé défend défendu soutient "
    "soutenu renchérit enchaîne enchaîné lâche lâché souffle soufflé interroge interrogé "
    "demande demandé selon"
)
_NEGATION_WORDS = _word_list(
    "ne n pas jamais plus moins rien aucun aucune guère point personne nul nulle ni non sans"
)
_NUMBER_WORDS = _word_list(
    "zéro un une deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze "
    "quinze seize vingt vingts trente quarante cinquante soixante cent cents mille million "
    "millions milliard milliards premier première premiers premières second seconde demi "
    "moitié double triple tiers quart"
)
_CODES = (
    "question_turn",
    "incise",
    "elided",
    "across_quotations",
    "outside_quotation_marks",
    "quoted_in_tweet",
    "too_short",
    "partial_sentence",
    "final_mark",
)


def _fold(word: str) -> str:
    return unicodedata.normalize("NFKC", word.translate(_INVISIBLE)).casefold()


def _tokens(text: str, offset: int = 0) -> list[_Token]:
    found: list[_Token] = []
    for match in _TOKEN.finditer(text, offset):
        word = _fold(match.group())
        if match.group("number"):
            word = word.translate(_NUMBER_SPELLING)
        if not word:
            continue
        before = text[match.start() - 1] if match.start() > 0 else ""
        found.append(
            _Token(
                match.start(),
                match.end(),
                word,
                hashtag=before == "#",
                mention=before == "@",
                symbol=bool(match.group("symbol")),
            )
        )
    return found


def _asks(quote: str) -> bool | None:
    """Whether the quote ends on a question mark; None when it ends on no mark at all."""
    end = _QUOTE_END.search(quote.rstrip())
    return None if end is None else "?" in end.group(1)


def _bare(word: str) -> str:
    """The word without its accents."""
    split = unicodedata.normalize("NFD", word)
    return unicodedata.normalize("NFC", "".join(c for c in split if not unicodedata.combining(c)))


def _words(text: str) -> list[str]:
    return [token.word for token in _tokens(text)]


def bare_words(text: str) -> tuple[str, ...]:
    """The words of ``text`` as the checks compare them, without their accents: typography,
    case and accents left out, a number kept whole with its sign."""
    return tuple(_bare(word) for word in _words(text))


def _regions(text: str, *, whole: bool) -> list[tuple[int, int]]:
    """The spans between quotation marks; an opening mark left open runs to the end of the
    paragraph, a closing mark without an opening one closes a quotation begun before it."""
    if whole:
        return [(0, len(text))]
    regions: list[tuple[int, int]] = []
    for opening, closing in (("«", "»"), ("“", "”")):
        opened: list[int] = []
        for index, character in enumerate(text):
            if character == opening:
                opened.append(index)
            elif character == closing:
                regions.append((opened.pop() + 1 if opened else 0, index))
        regions += [(start + 1, len(text)) for start in opened]
    straight = [index for index, character in enumerate(text) if character == '"']
    regions += [(a + 1, b) for a, b in zip(straight[0::2], straight[1::2], strict=False)]
    return regions


def _with_doubled_marks(text: str) -> str:
    """``text`` with ``<<`` and ``>>`` written as guillemets, each position kept."""
    return text.replace("<<", chr(0xAB) + " ").replace(">>", " " + chr(0xBB))


def _is_tweet_mark(text: str, index: int) -> bool:
    """Whether the character at ``index`` of a tweet is a quotation mark; never an apostrophe
    between two letters (l'école, aujourd'hui)."""
    character = text[index]
    if character not in _TWEET_MARKS:
        return False
    if character in _APOSTROPHES:
        before = text[index - 1] if index > 0 else ""
        return not (before.isalpha() and text[index + 1 : index + 2].isalpha())
    return True


def _turned_away(text: str, index: int, *, before: bool) -> bool:
    """Whether the mark at ``index``, found right before a quote, closes a quotation begun
    earlier (or, found right after it, opens one ended later): it then marks other words."""
    character = text[index]
    if character in _SYMMETRIC_MARKS:
        return False
    if before:
        return any(c == character and o in text[:index] for o, c in _TWEET_PAIRS)
    return any(o == character and c in text[index + 1 :] for o, c in _TWEET_PAIRS)


def _quoted_in_tweet(para: _Prepared, span: tuple[int, int]) -> bool:
    """Whether a tweet quotes someone in or around ``span``: a quotation overlaps it, a mark
    stands inside it, or a mark faces it right before it or right after it (past its final
    mark). Marks need not pair: one left alone sends to review rather than pass."""
    if any(r[0] < span[1] and span[0] < r[1] for r in para.regions):
        return True
    text = _with_doubled_marks(para.text)
    if any(_is_tweet_mark(text, index) for index in range(*span)):
        return True
    before = span[0] - 1
    while before >= 0 and text[before].isspace():
        before -= 1
    after = span[1]
    while after < len(text) and (text[after].isspace() or text[after] in _AFTER_A_QUOTE):
        after += 1
    return (
        before >= 0 and _is_tweet_mark(text, before) and not _turned_away(text, before, before=True)
    ) or (
        after < len(text)
        and _is_tweet_mark(text, after)
        and not _turned_away(text, after, before=False)
    )


def _inside(tokens: Sequence[_Token], span: tuple[int, int]) -> list[int]:
    return [i for i, token in enumerate(tokens) if span[0] <= token.start and token.end <= span[1]]


def _prepare(paragraph: Paragraph) -> _Prepared:
    text = paragraph.text
    label = _LABEL.match(text)
    offset = label.end() if label else 0
    tokens = _tokens(text, offset)
    prepared = _Prepared(
        text=text,
        tokens=tokens,
        regions=_regions(text, whole=paragraph.quote),
        question=bool(label and label.group("question")),
    )
    spans = [(offset + s.start, offset + s.end) for s in split_sentences(text[offset:])]
    for span in [*spans, *prepared.regions, (offset, len(text))]:
        members = _inside(tokens, span)
        # Hashtags and mentions before a sentence, hashtags after it, belong to no sentence.
        while members and (tokens[members[0]].hashtag or tokens[members[0]].mention):
            members = members[1:]
        while members and tokens[members[-1]].hashtag:
            members = members[:-1]
        if members:
            prepared.starts.add(members[0])
            prepared.ends.add(members[-1])
    return prepared


def _runs(haystack: Sequence[str], needle: Sequence[str]) -> Iterable[int]:
    width = len(needle)
    for start in range(len(haystack) - width + 1):
        if haystack[start : start + width] == needle:
            yield start


def _incise_like(piece: str, names: Sequence[Sequence[str]]) -> bool:
    folded = _fold(piece).strip()
    words = _words(piece)
    if not words or len(words) > INCISE_MAX_WORDS:
        return False
    if _INVERSION.search(folded) or any(word in _SPEECH_WORDS for word in words):
        return True
    return any(name and any(True for _ in _runs(words, name)) for name in names)


def _has_incise(span: str, names: Sequence[Sequence[str]]) -> bool:
    pieces = _SEPARATOR.split(span)
    return any(_incise_like(piece, names) for piece in pieces[1:-1])


def _failures(
    para: _Prepared,
    start: int,
    end: int,
    *,
    context: Context,
    quotes_required: bool,
    names: Sequence[Sequence[str]],
    asks: bool | None,
) -> list[str]:
    tokens = para.tokens
    span = (tokens[start].start, tokens[end - 1].end)
    found: list[str] = []
    region = next((r for r in para.regions if r[0] <= span[0] and span[1] <= r[1]), None)
    whole = region is not None and _inside(tokens, region) == list(range(start, end))
    if context is Context.PAGE:
        text = para.text[span[0] : span[1]]
        if para.question:
            found.append("question_turn")
        if _has_incise(text, names):
            found.append("incise")
        if _ELLIPSIS.search(text):
            found.append("elided")
        if quotes_required and region is None:
            starts_in = any(r[0] <= span[0] < r[1] for r in para.regions)
            ends_in = any(r[0] < span[1] <= r[1] for r in para.regions)
            found.append(
                "across_quotations" if starts_in and ends_in else "outside_quotation_marks"
            )
        words = sum(not token.symbol for token in tokens[start:end])
        if words < MIN_WORDS and not whole:
            found.append("too_short")
    elif _quoted_in_tweet(para, span):
        # The author quotes someone: those words are not the author's own (principle 1).
        found.append("quoted_in_tweet")
    if start not in para.starts or end - 1 not in para.ends:
        found.append("partial_sentence")
    if asks is not None:
        mark = _FINAL_MARK.match(para.text, span[1])
        if asks != bool(mark and "?" in mark.group()):
            found.append("final_mark")
    return sorted(found, key=_CODES.index)


def _stored(para: _Prepared, start: int, end: int) -> str:
    """The page's own characters of the quote, its final mark included."""
    first, last = para.tokens[start].start, para.tokens[end - 1].end
    mark = _FINAL_MARK.match(para.text, last)
    text = para.text[first : mark.end() if mark else last]
    text = remove_hidden(text.translate(_INVISIBLE))
    text = _SPACES.sub(lambda m: m.group() if m.group() in _KEPT_SPACES else " ", text)
    return text.strip().strip(_QUOTATION_MARKS).strip()


def _typo_like(left: str, right: str) -> bool:
    if left == right:
        return True
    special = _NEGATION_WORDS | _NUMBER_WORDS
    if left in special or right in special or not (left + right).isalpha():
        return False
    return _edit_distance(left, right) <= TYPO_EDITS


def _edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, start=1):
        current = [i]
        for j, b in enumerate(right, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def _near(words: Sequence[str], paras: Sequence[_Prepared]) -> bool:
    width = len(words)
    for para in paras:
        page = [token.word for token in para.tokens]
        for start in range(len(page) - width + 1):
            pairs = [(q, p) for q, p in zip(words, page[start : start + width], strict=True)]
            differing = [(q, p) for q, p in pairs if q != p]
            if 0 < len(differing) <= TYPO_WORDS and all(_typo_like(q, p) for q, p in differing):
                return True
    return False


def _accents_only(words: Sequence[str], paras: Sequence[_Prepared]) -> bool:
    """The words are found once their accents are left out on both sides."""
    bare = [_bare(word) for word in words]
    return any(
        any(True for _ in _runs([_bare(token.word) for token in para.tokens], bare))
        for para in paras
    )


def _in_order(parts: Sequence[Sequence[str]], page: Sequence[str]) -> bool:
    position = 0
    for part in parts:
        found = next((s for s in _runs(page, part) if s >= position), None)
        if found is None:
            return False
        position = found + len(part) + 1  # something was left out between two parts
    return True


def _elided(quote: str, paras: Sequence[_Prepared]) -> bool:
    """The quote marks words left out (« … », « […] ») and its parts are found in order."""
    parts = [_words(part) for part in _QUOTE_ELLIPSIS.split(quote.strip())]
    parts = [part for part in parts if part]
    if len(parts) < 2:  # noqa: PLR2004 (two parts or more: something left out between them)
        return False
    return any(_in_order(parts, [token.word for token in para.tokens]) for para in paras)


def _incise_removed(
    words: Sequence[str], paras: Sequence[_Prepared], names: Sequence[Sequence[str]]
) -> bool:
    """The words are found in order, around a gap that reads like an incise."""
    for para in paras:
        page = [token.word for token in para.tokens]
        for cut in range(1, len(words)):
            for before in _runs(page, words[:cut]):
                gap_start = before + cut
                for gap in range(1, INCISE_MAX_WORDS + 1):
                    after = gap_start + gap
                    if page[after : after + len(words) - cut] != list(words[cut:]):
                        continue
                    left = para.tokens[gap_start - 1].end
                    right = para.tokens[after].start
                    if _incise_like(_SEPARATOR.sub(" ", para.text[left:right]), names):
                        return True
    return False


def verify_text(
    quote: str,
    page: PageText,
    *,
    context: Context,
    publisher_kind: PublisherKind | None,
    names: Sequence[str],
) -> TextMatch:
    """Whether ``quote`` is, word for word, the person's in ``page`` (see the module).

    ``publisher_kind`` is the kind of the page's publisher in the registry, None when unknown:
    only an official or parliament text needs no quotation marks. ``names`` are the person's
    attribution names: an incise naming the person is the journalist's.
    """
    words = _words(quote)
    asks = _asks(quote)
    paras = [_prepare(paragraph) for paragraph in page.paragraphs]
    name_words = [_words(name) for name in names]
    quotes_required = publisher_kind not in (PublisherKind.OFFICIAL, PublisherKind.PARLIAMENT)
    best: tuple[int, int, list[str], str] | None = None
    for para in paras if words else []:
        page_words = [token.word for token in para.tokens]
        for start in _runs(page_words, words):
            end = start + len(words)
            failures = _failures(
                para,
                start,
                end,
                context=context,
                quotes_required=quotes_required,
                names=name_words,
                asks=asks,
            )
            stored = _stored(para, start, end)
            if not failures:
                return TextMatch(CheckResult.PASS, VERBATIM, stored)
            rank = (len(failures), _CODES.index(failures[0]))
            if best is None or rank < best[:2]:
                best = (*rank, failures, stored)
    if best is not None:
        return TextMatch(CheckResult.NEEDS_REVIEW, best[2][0], best[3], tuple(best[2][1:]))
    return _not_found(quote, words, page, paras, context=context, names=name_words)


def _not_found(  # noqa: PLR0911 (one return per outcome, in the order they are decided)
    quote: str,
    words: Sequence[str],
    page: PageText,
    paras: Sequence[_Prepared],
    *,
    context: Context,
    names: Sequence[Sequence[str]],
) -> TextMatch:
    if _elided(quote, paras):
        return TextMatch(CheckResult.NEEDS_REVIEW, "elided")
    if context is Context.PAGE and words and _incise_removed(words, paras, names):
        return TextMatch(CheckResult.NEEDS_REVIEW, "incise_removed")
    if words and any(True for _ in _runs(_words(page.full_text), words)):
        return TextMatch(CheckResult.NEEDS_REVIEW, "outside_article")
    if words and _accents_only(words, paras):
        return TextMatch(CheckResult.NEEDS_REVIEW, "accents")
    if words and _near(words, paras):
        return TextMatch(CheckResult.NEEDS_REVIEW, "near_match")
    read = sum(len(para.tokens) for para in paras)
    if context is Context.AUTHOR_TEXT:
        if read == 0:
            return TextMatch(CheckResult.ERROR, "no_text")
        return TextMatch(CheckResult.FAIL, "not_found")
    if page.unreadable:
        return TextMatch(CheckResult.ERROR, "unreadable")
    if read == 0:
        return TextMatch(CheckResult.ERROR, "no_text")
    if page.paywalled:
        return TextMatch(CheckResult.ERROR, "paywalled")
    if read < READ_IN_FULL_WORDS:
        return TextMatch(CheckResult.NEEDS_REVIEW, "not_found_partial_page")
    return TextMatch(CheckResult.FAIL, "not_found")
