# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance contract (roadmap S10, docs/02-tech-study.md §2.5): label, flags, confidence and
an evidence span that lies inside the passage. Synthetic text, fictional speakers only.
"""

import json
import re
from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from paroles.domain.enums import StanceFlag, StanceLabel
from paroles.domain.errors import InvariantViolationError
from paroles.domain.stance import (
    InvalidOutputReason,
    InvalidStanceOutputError,
    LlmUsage,
    Span,
    StanceOutcome,
    StanceResult,
    budget_alert_due,
    locate_evidence,
    month_span,
    month_start,
    nli_label,
    parse_stance_output,
    shown_label,
)

PASSAGE = (
    "Je propose de repousser l'âge de départ à soixante-quatre ans. "
    "Je ne dis pas que ce sera facile, mais je propose de le faire."
)


# S10-T3
def test_evidence_is_located_with_its_offsets_in_the_passage() -> None:
    quote = "repousser l'âge de départ à soixante-quatre ans"

    span = locate_evidence(PASSAGE, quote)

    assert span == Span(start=PASSAGE.index(quote), end=PASSAGE.index(quote) + len(quote))
    assert PASSAGE[span.start : span.end] == quote


def test_a_quote_found_twice_gives_its_first_occurrence() -> None:
    span = locate_evidence(PASSAGE, "propose de")

    assert span == Span(start=3, end=13)


# S10-T4
VARIANTS = (
    "Attendez\u2026 Je le dis\u202f: l\u2019âge  de départ restera  à soixante-deux ans. Voilà."
)


@pytest.mark.parametrize(
    ("quote", "original"),
    [
        (
            "l'âge de départ restera à soixante-deux ans",
            "l\u2019âge  de départ restera  à soixante-deux ans",
        ),
        ("Je le dis : l'âge", "Je le dis\u202f: l\u2019âge"),
        ("je le dis", "Je le dis"),
        ("\u00ab l'âge de départ restera... \u00bb", "l\u2019âge  de départ restera"),
        ("Attendez... Je le dis", "Attendez\u2026 Je le dis"),
    ],
)
def test_evidence_is_located_across_spacing_apostrophe_and_ellipsis_variants(
    quote: str, original: str
) -> None:
    span = locate_evidence(VARIANTS, quote)

    assert span is not None
    assert VARIANTS[span.start : span.end] == original


_SPACE = re.compile(r"\s+")


def _fold(text: str) -> str:
    """An independent, simpler fold than the one under test: case, apostrophes, spaces."""
    return _SPACE.sub(" ", text.lower().replace("\u2019", "'")).strip()


_PIECES = st.sampled_from(
    ["l'", "l\u2019", "âge", "Départ", "ans", " ", "  ", "\u00a0", "\u202f", "\n"]
)


def _on_word_boundaries(passage: str, start: int, end: int) -> bool:
    """Neither end of ``passage[start:end]`` cuts a word in two."""
    cuts_start = (
        0 < start < len(passage) and passage[start - 1].isalnum() and passage[start].isalnum()
    )
    cuts_end = 0 < end < len(passage) and passage[end - 1].isalnum() and passage[end].isalnum()
    return not cuts_start and not cuts_end


@given(
    st.lists(_PIECES, min_size=1, max_size=40).map("".join),
    st.integers(min_value=0),
    st.integers(min_value=0),
)
def test_a_located_span_reads_as_the_quote_in_the_original_text(
    passage: str, first: int, second: int
) -> None:
    start, end = sorted((first % (len(passage) + 1), second % (len(passage) + 1)))
    quote = passage[start:end].replace("\u2019", "'").replace("\u00a0", " ").upper()

    span = locate_evidence(passage, quote)

    if span is not None:  # whatever is located reads as the quote, on whole words
        assert 0 <= span.start < span.end <= len(passage)
        assert _fold(passage[span.start : span.end]) == _fold(quote)
        assert _on_word_boundaries(passage, span.start, span.end)
    if not any(char.isalnum() for char in quote):
        assert span is None
    elif _on_word_boundaries(passage, start, end):
        assert span is not None


# S10-T5
@pytest.mark.parametrize(
    "quote",
    [
        "je propose de reculer l'âge de la retraite",  # a paraphrase, not the speaker's words
        "",
        "   ",
        "le gouvernement refuse tout recul",  # words of the context, not of the passage
        "ropose de repousser",  # cut out of a word
        ". ",  # no word at all
        "\u00ab ... \u00bb",
    ],
)
def test_evidence_absent_empty_or_only_in_the_context_is_not_located(quote: str) -> None:
    assert locate_evidence(PASSAGE, quote) is None


# S10-T72 (final review): a quote is found on whole words, never inside a longer word. A negative
# prefix dropped from a quote ("acceptable" for "inacceptable") would reverse what it says.
@pytest.mark.parametrize(
    ("passage", "quote"),
    [
        ("Ce projet est inacceptable.", "acceptable"),
        ("Je suis défavorable à cette hausse.", "favorable à cette hausse"),
        ("Nous refusons cette réforme.", "efusons"),
        # S10-T79 (verification of the fixes): a number and a hyphenated word are one token.
        ("Une hausse de 3,5 % du point d'indice.", "5 % du point d'indice"),
        ("Une prime de 1\u00a0500 euros par soignant.", "500 euros par soignant"),
        ("Un budget de 1 000 000 euros.", "1 000"),
        ("Je suis pour le non-cumul des mandats.", "cumul des mandats"),
        ("Le départ à soixante-quatre ans.", "quatre ans"),
        ("Le départ à soixante-quatre ans.", "-quatre ans"),
        ("Le départ à soixante-quatre ans.", "à soixante-"),
        # S10-T85 (third round): other hyphens, an apostrophe between thousands, a dropped sign.
        ("Je suis pour le non\u2011cumul des mandats.", "cumul des mandats"),
        ("Je suis pour le non\u2010cumul des mandats.", "cumul des mandats"),
        ("Je suis pour le non\u00adcumul des mandats.", "cumul des mandats"),
        ("Une prime de 1'500 francs.", "500 francs"),
        ("Une prime de 1\u2019500 francs.", "500 francs"),
        ("Une baisse de -2 % du pouvoir d'achat.", "2 % du pouvoir d'achat"),
        ("Une baisse de \u22122 % du PIB.", "2 % du PIB"),
        ("Une baisse de \u20132 % du PIB.", "2 % du PIB"),
        ("De 2017\u20132022, le chômage a baissé.", "2022, le chômage a baissé"),
        # S10-T88 (fourth round): the Assemblée puts a no-break space between a sign and its number.
        ("Le solde est porté à -\u00a00,8\u00a0% cette année.", "0,8 % cette année"),
        ("La hausse s\u2019établira à +\u00a017\u00a0% en moyenne.", "17 % en moyenne"),
        ("La dette sera de \u2212\u00a02\u00a0% du PIB.", "2 % du PIB"),
        ("Le solde est porté à \u2013\u00a085,1\u00a0milliards d\u2019euros.", "85,1 milliards"),
        ("Le solde est porté à -\u00a00,8\u00a0% cette année.", "porté à -"),
        # S10-T92 (fifth round): rarer signs, a word joiner, a fraction, a leading separator.
        ("La marge d'erreur est de \u00b1 2 % selon les cas.", "2 % selon les cas"),
        ("La marge d'erreur est de \u00b12 % selon les cas.", "2 % selon les cas"),
        ("La marge d'erreur est de +/- 2 % selon les cas.", "- 2 % selon les cas"),
        ("Le solde sera de \uff0d2 % cette année.", "2 % cette année"),
        ("Le solde sera de \ufe632 % cette année.", "2 % cette année"),
        ("Le solde sera de \uff0b2 % cette année.", "2 % cette année"),
        ("Le solde sera de \u2212\u20602 % cette année.", "2 % cette année"),
        ("Le solde sera de -\u2060 2 % cette année.", "2 % cette année"),
        ("Le solde sera de \u2212\u00bd point.", "\u00bd point"),
        ("Le solde sera de -,5 % cette année.", "5 % cette année"),
        ("Le taux passe à .5 % cette année.", "5 % cette année"),
        # S10-T94 (sixth round): plus-minus as "+-" or "\u2213"; commercial and subscript minus.
        ("La marge d'erreur est de +-2 % selon les cas.", "-2 % selon les cas"),
        ("La marge d'erreur est de \u2213 2 % selon les cas.", "2 % selon les cas"),
        ("Le solde sera de \u20522 % cette année.", "2 % cette année"),
        ("Le solde sera de \u208b2 % cette année.", "2 % cette année"),
        # S10-T96 (seventh round): a minus before a circled number or another numeric symbol.
        ("Le solde sera de -\u2469 points.", "\u2469 points"),
        ("Le solde sera de -\u215f3 de point.", "\u215f3 de point"),
        ("Le solde sera de -\u2cfd point.", "\u2cfd point"),
        # S10-T98 (eighth round): a plus-minus glued to the number before it.
        ("La marge d'erreur est de 2+-0,5 point.", "-0,5 point"),
        ("La marge d'erreur est de 2+-0,5 point.", "+-0,5 point"),
    ],
)
def test_a_quote_cut_out_of_a_longer_word_is_not_located(passage: str, quote: str) -> None:
    assert locate_evidence(passage, quote) is None


def test_a_quote_found_first_inside_a_longer_word_is_located_on_its_own_words() -> None:
    passage = "Je suis pourtant contre cette taxe. Sur les retraites, je suis pour."

    span = locate_evidence(passage, "je suis pour")

    assert span is not None
    assert passage[span.start : span.end] == "je suis pour"
    assert span.start == passage.rindex("je suis pour")


@pytest.mark.parametrize(
    ("passage", "quote"),
    [
        ("Une hausse de 3,5 % du point d'indice.", "3,5 % du point"),
        ("Une prime de 1\u00a0500 euros, soit 3, 4 ou 5 fois plus.", "1 500 euros"),
        ("Nous voulons 3, 4 ou 5 mesures.", "voulons 3"),
        ("Le départ à soixante-quatre ans.", "soixante-quatre ans"),
        ("Est-ce le moment ? Nous le pensons.", "Nous le pensons"),
        ("Aujourd'hui, l'âge de départ est fixé.", "l'âge de départ"),
        # S10-T86 (third round): a space joins digits only between groups of thousands.
        ("Depuis 2017 600 000 emplois ont été créés.", "600 000 emplois ont été créés"),
        ("En 2023 3 millions de Français étaient au chômage.", "3 millions de Français"),
        ("En 2024 1 500 personnes sont parties.", "1 500 personnes"),
        ("Un budget de 1 000 000 euros.", "1 000 000 euros"),
        ("Une baisse de -2 % du PIB.", "-2 % du PIB"),
        ("Le virus COVID-19 a tout changé.", "COVID-19 a tout changé"),
        ("Le plan\u2014s'il passe\u2014changera tout.", "Le plan"),  # the em dash parts words
        # S10-T88 (fourth round): a sign spaced from its number; an en dash parts words, not digits.
        ("Le solde est porté à -\u00a00,8\u00a0% cette année.", "- 0,8 % cette année"),
        ("Le solde est porté à -\u00a00,8\u00a0% cette année.", "Le solde est porté à"),
        ("La dette \u2013\u00a051\u00a0milliards\u00a0\u2013 pèse.", "La dette"),
        ("Le plan\u2013s'il passe\u2013changera tout.", "Le plan"),
        ("Le plan\u2013s'il passe\u2013changera tout.", "s'il passe"),
        ("De 2017\u20132022, le chômage a baissé.", "De 2017\u20132022"),
        # S10-T92 (fifth round): the whole of a rarer sign is located.
        ("La marge d'erreur est de \u00b1 2 % selon les cas.", "\u00b1 2 % selon les cas"),
        ("La marge d'erreur est de +/- 2 % selon les cas.", "+/- 2 % selon les cas"),
        ("Le taux passe à .5 % cette année.", ".5 % cette année"),
        ("Nous ouvrirons\u2026\n\u202610\u00a0000 places en BTS.", "10 000 places en BTS"),
        ("Nous ouvrirons...10 000 places en BTS.", "10 000 places en BTS"),
        # S10-T94 (sixth round): a slash with no sign before it; a dash before a Roman numeral.
        ("/-2 % ce mois-ci", "-2 % ce mois-ci"),
        ("Le chapitre \u2013 \u2163 traite des retraites.", "\u2163 traite des retraites"),
        ("Le chapitre - \u2163 traite des retraites.", "\u2163 traite des retraites"),
        # S10-T96 (seventh round): signs that end the passage; a double sign glued to a word.
        ("Nous refusons cette hausse--", "Nous refusons cette hausse"),
        ("Nous refusons cette hausse\u2013\u2013", "Nous refusons cette hausse"),
        ("La marge est de 2+-", "La marge est de 2"),
        ("Le budget--2 milliards--sera voté.", "Le budget"),
    ],
)
def test_whole_numbers_and_whole_hyphenated_words_are_located(passage: str, quote: str) -> None:
    span = locate_evidence(passage, quote)

    assert span is not None
    assert _fold(passage[span.start : span.end]) == _fold(quote)


# S10-T96 (seventh round): a passage ending in two signs raised a TypeError, which a paid answer
# would have carried out of the classifier. No passage and no quote may make the locator raise.
_TRICKY = "a2 -+\u2013\u00b1\u2213/,.\u00bd\u2163\u2469\u00a0'\u2026"  # signs, numbers, spaces


@given(
    st.text(st.sampled_from(_TRICKY), max_size=12),
    st.integers(min_value=0),
    st.integers(min_value=0),
)
@example("a--", 0, 1)
@example("2+-", 0, 1)
@example("a \u2013\u2013", 0, 1)
@settings(max_examples=500)
def test_the_locator_never_raises(passage: str, first: int, second: int) -> None:
    start, end = sorted((first % (len(passage) + 1), second % (len(passage) + 1)))

    span = locate_evidence(passage, passage[start:end])

    assert span is None or 0 <= span.start < span.end <= len(passage)


# S10-T85: a hyphen variant matches the plain hyphen, and the span keeps the passage's own one.
def test_a_hyphen_variant_is_located_in_the_passage_s_own_characters() -> None:
    passage = "Je suis pour le non\u2011cumul des mandats."

    span = locate_evidence(passage, "le non-cumul des mandats")

    assert span is not None
    assert passage[span.start : span.end] == "le non\u2011cumul des mandats"


# S10-T80 (verification of the fixes): scripts written without spaces have no word boundary to
# check; a quote taken from inside their sentence is located (multilingual by design).
@pytest.mark.parametrize(
    ("passage", "quote"),
    [
        ("我们支持这项改革。", "支持这项改革"),
        ("私たちはこの改革を支持します。", "この改革を支持します"),
        ("ผมสนับสนุนการปฏิรูปนี้", "สนับสนุนการปฏิรูปนี้"),
    ],
)
def test_a_quote_inside_a_sentence_without_spaces_is_located(passage: str, quote: str) -> None:
    span = locate_evidence(passage, quote)

    assert span is not None
    assert passage[span.start : span.end] == quote


def test_evidence_cut_out_of_a_word_is_rejected_as_not_in_the_passage() -> None:
    raw = json.dumps(
        {"evidence": "acceptable", "label": "supports", "flags": [], "confidence": 0.9}
    )

    with pytest.raises(InvalidStanceOutputError) as raised:
        parse_stance_output(raw, "Ce projet est inacceptable.")

    assert raised.value.reason is InvalidOutputReason.EVIDENCE_NOT_IN_PASSAGE


def _output(**fields: object) -> str:
    payload = {
        "evidence": "repousser l'âge de départ à soixante-quatre ans",
        "label": "supports",
        "flags": [],
        "confidence": 0.8,
    }
    return json.dumps(payload | fields, ensure_ascii=False)


# S10-T6
def test_a_valid_output_gives_a_result_with_its_span_sorted_flags_and_confidence() -> None:
    result = parse_stance_output(_output(flags=["question", "conditional"]), PASSAGE)

    quote = "repousser l'âge de départ à soixante-quatre ans"
    assert result == StanceResult(
        label=StanceLabel.SUPPORTS,
        flags=(StanceFlag.CONDITIONAL, StanceFlag.QUESTION),
        confidence=0.8,
        evidence=Span(start=PASSAGE.index(quote), end=PASSAGE.index(quote) + len(quote)),
    )


# S10-T7
@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("Je pense que le passage va dans le sens de l'hypothèse.", InvalidOutputReason.NOT_JSON),
        ("[1, 2]", InvalidOutputReason.NOT_JSON),
        ("[" * 100_000, InvalidOutputReason.NOT_JSON),  # S10-T98: RecursionError, eighth round
        (_output(label="agrees"), InvalidOutputReason.UNKNOWN_LABEL),
        (_output(flags=["sarcasm"]), InvalidOutputReason.UNKNOWN_FLAG),
        (_output(flags="question"), InvalidOutputReason.MALFORMED),
        (_output(confidence=1.5), InvalidOutputReason.CONFIDENCE_OUT_OF_RANGE),
        (_output(confidence="haute"), InvalidOutputReason.MALFORMED),
        (json.dumps({"label": "supports"}), InvalidOutputReason.MALFORMED),
        (_output(evidence=None), InvalidOutputReason.EVIDENCE_MISSING),
        (_output(evidence="  "), InvalidOutputReason.EVIDENCE_MISSING),
        (
            _output(evidence="l'orateur veut reculer l'âge de la retraite"),
            InvalidOutputReason.EVIDENCE_NOT_IN_PASSAGE,
        ),
    ],
)
def test_invalid_outputs_are_rejected_with_a_reason_code(
    raw: str, reason: InvalidOutputReason
) -> None:
    with pytest.raises(InvalidStanceOutputError) as raised:
        parse_stance_output(raw, PASSAGE)

    assert raised.value.reason is reason
    # Only the code: the model's words never reach a log, a result or an error message.
    assert str(raised.value) == f"invalid stance output: {reason}"


# S10-T8
def test_an_off_topic_result_has_no_span() -> None:
    result = parse_stance_output(_output(label="off_topic", evidence="je propose"), PASSAGE)

    assert result.label is StanceLabel.OFF_TOPIC
    assert result.evidence is None
    assert parse_stance_output(_output(label="off_topic", evidence=None), PASSAGE) == result


@pytest.mark.parametrize(
    ("label", "evidence", "confidence"),
    [
        (StanceLabel.OFF_TOPIC, (0, 2), 0.5),
        (StanceLabel.SUPPORTS, None, 0.5),
        (StanceLabel.NUANCED, (3, 3), 0.5),
        (StanceLabel.CONTRADICTS, (-1, 3), 0.5),
        (StanceLabel.SUPPORTS, (0, 2), 1.01),
    ],
)
def test_a_result_refuses_a_span_that_breaks_its_label_or_a_confidence_out_of_range(
    label: StanceLabel, evidence: tuple[int, int] | None, confidence: float
) -> None:
    with pytest.raises(InvariantViolationError):
        StanceResult(
            label=label,
            flags=(),
            confidence=confidence,
            evidence=None if evidence is None else Span(*evidence),
        )


def _result(label: StanceLabel, confidence: float | None) -> StanceResult:
    evidence = None if label is StanceLabel.OFF_TOPIC else Span(0, 5)
    return StanceResult(label=label, flags=(), confidence=confidence, evidence=evidence)


# S10-T9
@pytest.mark.parametrize(
    ("label", "confidence", "floor", "shown"),
    [
        (StanceLabel.SUPPORTS, 0.55, 0.6, StanceLabel.NUANCED),
        (StanceLabel.CONTRADICTS, 0.55, 0.6, StanceLabel.NUANCED),
        (StanceLabel.SUPPORTS, 0.6, 0.6, StanceLabel.SUPPORTS),
        (StanceLabel.CONTRADICTS, 0.55, None, StanceLabel.CONTRADICTS),
        (StanceLabel.SUPPORTS, None, 0.6, StanceLabel.SUPPORTS),
        (StanceLabel.OFF_TOPIC, 0.1, 0.6, StanceLabel.OFF_TOPIC),
        (StanceLabel.NUANCED, 0.1, 0.6, StanceLabel.NUANCED),
    ],
)
def test_below_the_confidence_floor_a_strong_label_is_shown_as_nuanced(
    label: StanceLabel, confidence: float | None, floor: float | None, shown: StanceLabel
) -> None:
    result = _result(label, confidence)

    assert shown_label(result, floor) is shown
    assert result.label is label  # read time only: a stored judgment never changes


# S10-T10
@pytest.mark.parametrize(
    ("entailment", "neutral", "contradiction", "label"),
    [
        (0.10, 0.80, 0.10, StanceLabel.OFF_TOPIC),
        (0.25, 0.50, 0.25, StanceLabel.OFF_TOPIC),
        (0.80, 0.15, 0.05, StanceLabel.SUPPORTS),
        (0.05, 0.15, 0.80, StanceLabel.CONTRADICTS),
        (0.40, 0.20, 0.40, StanceLabel.NUANCED),
        (0.50, 0.15, 0.35, StanceLabel.NUANCED),
        (0.55, 0.10, 0.35, StanceLabel.SUPPORTS),
    ],
)
def test_nli_probabilities_map_to_a_label_with_the_off_topic_threshold_and_the_margin(
    entailment: float, neutral: float, contradiction: float, label: StanceLabel
) -> None:
    assert nli_label(entailment, neutral, contradiction, off_topic_at=0.5, margin=0.2) is label


def test_an_outcome_is_either_a_result_or_an_error() -> None:
    result = _result(StanceLabel.SUPPORTS, 0.9)

    with pytest.raises(InvariantViolationError):
        StanceOutcome(result=result, error="not_json", usage=LlmUsage())
    with pytest.raises(InvariantViolationError):
        StanceOutcome(result=None, error=None, usage=LlmUsage())


# S10-T53
@pytest.mark.parametrize(
    ("now", "start"),
    [
        (datetime(2026, 12, 7, 15, 30, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)),
        # 23:30 on 31 December at UTC-2 is already January in UTC.
        (
            datetime(2026, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-2))),
            datetime(2027, 1, 1, tzinfo=UTC),
        ),
        (
            datetime(2027, 3, 1, 0, 30, tzinfo=timezone(timedelta(hours=1))),
            datetime(2027, 2, 1, tzinfo=UTC),
        ),
    ],
)
def test_the_budget_month_starts_on_the_first_of_the_utc_month(
    now: datetime, start: datetime
) -> None:
    assert month_start(now) == start


def test_the_budget_month_refuses_a_time_without_zone() -> None:
    with pytest.raises(InvariantViolationError, match="time zone"):
        month_start(datetime(2026, 12, 7, 15, 30))  # noqa: DTZ001 (the case under test)


# S10-T67 (database review): a NaN cost passes `cost_eur >= 0` in Postgres and makes the month's
# sum NaN, after which no budget comparison is ever true: the budget would stop blocking.
@pytest.mark.parametrize(
    "usage",
    [
        {"cost_eur": float("nan")},
        {"cost_eur": float("inf")},
        {"cost_eur": -0.001},
        {"latency_s": float("nan")},
        {"input_tokens": -1},
        {"output_tokens": -1},
        {"attempts": -1},
    ],
)
def test_a_usage_refuses_a_negative_or_non_finite_amount(usage: dict[str, float]) -> None:
    with pytest.raises(InvariantViolationError):
        LlmUsage(**usage)  # type: ignore[arg-type]  # ints and floats mixed in one table


# R06 (review M-18): a model ends its excerpt with a period, a comma or a mark that the passage
# does not have there. The span holds the passage's own words, without the mark.
@pytest.mark.parametrize(
    "quote", ["nous ne le ferons pas.", "nous ne le ferons pas !", "« nous ne le ferons pas. »"]
)
def test_a_final_period_does_not_hide_the_evidence(quote: str) -> None:
    passage = "Sur ce point, nous ne le ferons pas, et nous l'avons toujours dit."
    start = passage.index("nous ne le ferons pas")

    assert locate_evidence(passage, quote) == Span(start, start + len("nous ne le ferons pas"))


# R06 (review M-18): French puts a space before ; : ! ?, a model often does not, and the other
# way round. The span runs to the passage's own mark.
@pytest.mark.parametrize(
    ("passage", "quote"),
    [
        ("Je vous le dis : jamais ! Pas ainsi.", "je vous le dis: jamais!"),
        ("Je vous le dis\u00a0: jamais\u202f! Pas ainsi.", "Je vous le dis: jamais!"),
        ("Je vous le dis: jamais! Pas ainsi.", "je vous le dis : jamais !"),
        ("Pourquoi pas ? Et ensuite ; rien.", "pourquoi pas? et ensuite; rien"),
    ],
)
def test_a_missing_space_before_high_punctuation_is_tolerated(passage: str, quote: str) -> None:
    span = locate_evidence(passage, quote)

    assert span is not None
    assert span.start == 0
    assert passage[span.end - 1] in "!n"  # the passage's own last character of the quote


# S16-D3: the operator is warned before the budget stops the classification, not after.
@pytest.mark.parametrize(
    ("spent", "budget", "due"),
    [
        (7.99, 10.0, False),
        (8.0, 10.0, True),
        (7.999999999, 10.0, True),  # a sum a hair under the threshold is the threshold
        (12.0, 10.0, True),
        (0.0, 0.0, False),  # no budget: nothing is ever classified, nothing to warn about
        (0.0, 10.0, False),
    ],
)
def test_the_alert_is_due_from_80_percent_of_the_budget(
    spent: float, budget: float, *, due: bool
) -> None:
    assert budget_alert_due(spent, budget) is due


# S16-D1: the costs of a month are those of its UTC days, up to the first instant of the next.
@pytest.mark.parametrize(
    ("month", "start", "end"),
    [
        ("2026-12", datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
        ("2027-02", datetime(2027, 2, 1, tzinfo=UTC), datetime(2027, 3, 1, tzinfo=UTC)),
    ],
)
def test_a_budget_month_runs_to_the_first_instant_of_the_next(
    month: str, start: datetime, end: datetime
) -> None:
    assert month_span(month) == (start, end)


@pytest.mark.parametrize("month", ["2026-13", "2026-00", "décembre", "2026-1", "26-12", ""])
def test_a_month_that_is_not_one_is_refused(month: str) -> None:
    with pytest.raises(InvariantViolationError, match="YYYY-MM"):
        month_span(month)
