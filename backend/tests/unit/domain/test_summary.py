# SPDX-License-Identifier: AGPL-3.0-or-later
"""The check of a search's summary: references and verbatim quotes (roadmap S11, ADR-0010).

Synthetic text, a fictional speaker.
"""

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from paroles.domain.ids import PassageId, uuid7
from paroles.domain.summary import (
    InvalidSummaryError,
    Summary,
    SummaryRefusal,
    SummarySentence,
    check_summary,
    parse_summary_output,
)

P1, P2, P3 = PassageId(uuid7()), PassageId(uuid7()), PassageId(uuid7())
PASSAGES = {
    P1: "Nous réduirons la dette de moitié d’ici la fin du mandat, c’est notre engagement.",
    P2: "Une hausse des impôts serait une faute : nous ne la voterons pas.",
}


def sentence(text: str, *ids: PassageId) -> SummarySentence:
    return SummarySentence(text=text, passage_ids=ids)


# S11-T07
def test_a_summary_quoting_its_cited_passages_verbatim_is_accepted() -> None:
    summary = Summary(
        (
            # Typed with a straight apostrophe: shown with the passage's own one.
            sentence("Il dit : « réduirons la dette de moitié d'ici la fin du mandat ».", P1),
            sentence('Il refuse toute hausse des impôts, qu\'il juge "une faute".', P2),
            sentence("Il parle d’un “engagement”, sans chiffre.", P2, P1),  # in its second passage
            sentence("Il ne cite rien ici.", P1),
        )
    )

    checked = check_summary(summary, PASSAGES)

    assert checked == Summary(
        (
            sentence("Il dit : « réduirons la dette de moitié d’ici la fin du mandat ».", P1),
            sentence('Il refuse toute hausse des impôts, qu\'il juge "une faute".', P2),
            sentence("Il parle d’un “engagement”, sans chiffre.", P2, P1),
            sentence("Il ne cite rien ici.", P1),
        )
    )


def refusal(summary: Summary, passages: dict[PassageId, str] = PASSAGES) -> SummaryRefusal:
    with pytest.raises(InvalidSummaryError) as refused:
        check_summary(summary, passages)
    return refused.value.reason


# S11-T08
@pytest.mark.parametrize(
    "bad",
    [
        sentence("Il dit : « doubler la dette ».", P1),  # in no passage
        sentence("Il juge cela « une faute ».", P1),  # in P2, which this sentence does not cite
        sentence(
            "Il dit : « réduirons la dette […] du mandat ».", P1
        ),  # an elision is not verbatim
        sentence("Il parle d'« engage ».", P1),  # a cut word
    ],
)
def test_a_quote_absent_from_the_cited_passages_is_refused(bad: SummarySentence) -> None:
    summary = Summary((sentence("Il ne cite rien ici.", P2), bad))

    assert refusal(summary) is SummaryRefusal.QUOTE_NOT_IN_PASSAGE


# S11-T09
def test_a_reference_to_an_unknown_passage_is_refused() -> None:
    quoting = Summary((sentence("Il dit : « une faute ».", P2, P3),))
    not_quoting = Summary((sentence("Il parle de la dette.", P3),))

    assert refusal(quoting) is SummaryRefusal.UNKNOWN_REFERENCE
    assert refusal(not_quoting) is SummaryRefusal.UNKNOWN_REFERENCE


# S11-T10
@pytest.mark.parametrize(
    ("summary", "reason"),
    [
        (
            Summary((sentence("Il parle de la dette.", P1), sentence("Sans renvoi."))),
            "no_reference",
        ),
        (Summary(()), "empty"),
        (Summary((sentence(" \n ", P1),)), "empty"),
    ],
)
def test_a_sentence_without_reference_or_an_empty_summary_is_refused(
    summary: Summary, reason: str
) -> None:
    assert refusal(summary) == reason


# S11-T11
@pytest.mark.parametrize(
    "text",
    [
        "Il promet « de réduire la dette.",  # never closed
        "Il promet de réduire » la dette.",  # never opened
        'Il juge "une faute.',  # an odd straight quote
        "Il dit « une faute ”.",  # closed by another mark
        "Il dit « une « faute ».",  # an inner quote never closed
    ],
)
def test_unbalanced_quote_marks_are_refused(text: str) -> None:
    assert refusal(Summary((sentence(text, P2),))) is SummaryRefusal.UNBALANCED_QUOTES


@pytest.mark.parametrize(
    "text",
    [
        "Il dit „doubler la dette“.",  # German marks are quote marks too
        "Il dit „doubler la dette”.",
        "Il dit \u2039 doubler la dette \u203a.",  # single guillemets
        "Il dit « la dette » puis « doubler la dette ».",  # every quote is checked
    ],
)
def test_every_kind_of_quote_is_checked(text: str) -> None:
    assert refusal(Summary((sentence(text, P1),))) is SummaryRefusal.QUOTE_NOT_IN_PASSAGE


def test_a_quote_inside_a_quote_is_checked_as_part_of_the_outer_one() -> None:
    passages = {P1: "Ils appellent cela « une réforme juste », je dis non."}
    summary = Summary((sentence("Il répond : « Ils appellent cela “une réforme juste” ».", P1),))

    checked = check_summary(summary, passages)

    # The outer quote is shown in the passage's own characters, inner marks included.
    assert checked.sentences[0].text == "Il répond : « Ils appellent cela « une réforme juste » »."


REFS = {"P1": P1, "P2": P2}


def parsed(payload: object) -> Summary:
    raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return parse_summary_output(raw, REFS, PASSAGES)


def parse_refusal(payload: object) -> SummaryRefusal:
    with pytest.raises(InvalidSummaryError) as refused:
        parsed(payload)
    return refused.value.reason


# S11-T12
def test_the_model_output_is_parsed_with_passage_refs() -> None:
    summary = parsed(
        {
            "sentences": [
                {"text": " Il promet de réduire la dette. ", "passages": ["P1"]},
                {"text": "Il juge une hausse « une faute ».", "passages": ["P2", "P1", "P2"]},
            ]
        }
    )

    assert summary == Summary(
        (
            sentence("Il promet de réduire la dette.", P1),
            sentence("Il juge une hausse « une faute ».", P2, P1),  # each reference once
        )
    )


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ("Voici la synthèse.", "not_json"),
        ('{"sentences": [', "not_json"),
        ([], "not_json"),
        ({}, "malformed"),
        ({"sentences": "Il promet."}, "malformed"),
        ({"sentences": ["Il promet."]}, "malformed"),
        ({"sentences": [{"text": "Il promet."}]}, "malformed"),
        ({"sentences": [{"text": 3, "passages": ["P1"]}]}, "malformed"),
        ({"sentences": [{"text": "Il promet.", "passages": "P1"}]}, "malformed"),
        ({"sentences": [{"text": "Il promet.", "passages": [1]}]}, "malformed"),
        ({"sentences": [{"text": "Il promet.", "passages": ["P9"]}]}, "unknown_reference"),
        ({"sentences": [{"text": "Il promet.", "passages": []}]}, "no_reference"),
        ({"sentences": []}, "empty"),
        (
            {"sentences": [{"text": "Il dit « doubler ».", "passages": ["P1"]}]},
            "quote_not_in_passage",
        ),
    ],
)
def test_an_unusable_model_output_is_refused_with_its_reason(payload: object, reason: str) -> None:
    assert parse_refusal(payload) == reason


# Text made of what the check looks at: quote marks, spaces, apostrophes, words of the passages.
_PIECES = st.sampled_from(
    [
        *"«»“”„\u2039\u203a\"'’‘「」″ \u202f\n.,;:?…%2",
        "la dette",
        "une faute",
        "d’ici",
        "Il dit",
        "P1",
    ]
)
_TEXTS = st.lists(_PIECES, max_size=12).map("".join) | st.text(max_size=40)
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | _TEXTS,
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(_TEXTS, inner, max_size=3),
    max_leaves=12,
)
_REFS = st.sampled_from(["P1", "P2", "P9"])
_SENTENCES = st.fixed_dictionaries(
    {"text": _TEXTS | _JSON, "passages": st.lists(_REFS | _JSON, max_size=3) | _JSON}
)
_OUTPUTS = (
    _TEXTS
    | _JSON.map(json.dumps)
    | st.lists(_SENTENCES, max_size=3).map(lambda items: json.dumps({"sentences": items}))
)


# S11-T13
@settings(max_examples=500)
@given(_OUTPUTS)
def test_parsing_a_summary_never_raises_anything_but_a_refusal(raw: str) -> None:
    try:
        summary = parse_summary_output(raw, REFS, PASSAGES)
    except InvalidSummaryError:
        return
    # What passes is checked again: the check is stable on its own output.
    assert check_summary(summary, PASSAGES) == summary


# R02: nothing the model writes passes for a quotation unless it is one.
C01 = PassageId(uuid7())
C01_PASSAGES = {C01: "Nous ne voterons pas ce texte, qui affaiblit les services publics."}


def c01_refusal(text: str) -> SummaryRefusal:
    return refusal(Summary((sentence(text, C01),)), C01_PASSAGES)


@pytest.mark.parametrize(
    ("opening", "closing"),
    [("‘", "’"), ("’", "’"), ("\u201a", "‘"), ("\u201b", "’"), ("'", "'")],
)
def test_single_quote_marks_are_quotations(opening: str, closing: str) -> None:
    text = f"Elle dit {opening}je voterai ce texte avec enthousiasme{closing}."

    assert c01_refusal(text) is SummaryRefusal.QUOTE_NOT_IN_PASSAGE


@pytest.mark.parametrize(
    ("opening", "closing"),
    [
        ("「", "」"),
        ("『", "』"),
        ("〝", "〞"),
        ("〝", "〟"),
        ("\uff02", "\uff02"),
        ("\uff07", "\uff07"),
        ("｢", "｣"),
        ("《", "》"),
        ("〈", "〉"),
        ("‟", "”"),
        ("❛", "❜"),
        ("❝", "❞"),
    ],
)
def test_full_width_and_cjk_quote_marks_are_quotations(opening: str, closing: str) -> None:
    text = f"Elle dit {opening}je voterai ce texte avec enthousiasme{closing}."

    assert c01_refusal(text) is SummaryRefusal.QUOTE_NOT_IN_PASSAGE


def test_a_verbatim_quotation_between_single_marks_is_shown_in_the_passages_characters() -> None:
    summary = Summary(
        (sentence("Il dit ‘nous réduirons la dette de moitié d'ici la fin du mandat’.", P1),)
    )

    checked = check_summary(summary, PASSAGES)

    assert checked.sentences[0].text == (
        "Il dit ‘Nous réduirons la dette de moitié d’ici la fin du mandat’."
    )


@pytest.mark.parametrize(
    "text",
    [
        "Elle dit ″je voterai ce texte″.",
        "Elle dit ‶je voterai ce texte″.",
        "Elle dit ˝je voterai ce texte˝.",
        "Elle dit ⸂je voterai ce texte⸃.",
    ],
)
def test_a_quote_like_mark_without_a_pair_is_refused(text: str) -> None:
    assert c01_refusal(text) is SummaryRefusal.UNBALANCED_QUOTES


@pytest.mark.parametrize(
    "text",
    [
        "La personne parle d’un texte qu’elle ne votera pas.",
        "Aujourd'hui, elle juge l'hypothèse sans fondement.",
        "Il parle d’« engagement ».",
        "Il parle d'“engagement”.",
    ],
)
def test_a_french_apostrophe_is_not_a_quotation(text: str) -> None:
    summary = Summary((sentence(text, P1),))

    assert check_summary(summary, PASSAGES) == summary


@pytest.mark.parametrize(
    "text",
    [
        "Au total, la personne soutient à 100 % l'hypothèse.",
        "La personne soutient l'hypothèse à cent pour cent.",
        "La personne y est opposée à 75 \uff05.",
    ],
)
def test_a_sentence_with_a_percentage_outside_a_quotation_is_refused(text: str) -> None:
    assert c01_refusal(text) is SummaryRefusal.NUMBER_OUTSIDE_QUOTE


def test_a_number_absent_from_the_cited_passages_is_refused() -> None:
    # P1 says "de moitié": the model turned it into a figure.
    paraphrased = sentence("La personne promet de réduire la dette de 40 %.", P1)
    quoted = sentence("La personne promet de « réduire la dette de 40 % ».", P1)

    assert refusal(Summary((paraphrased,))) is SummaryRefusal.NUMBER_OUTSIDE_QUOTE
    assert refusal(Summary((quoted,))) is SummaryRefusal.QUOTE_NOT_IN_PASSAGE


def test_a_number_is_shown_only_inside_a_verified_quotation() -> None:
    passages = {P3: "Nous baisserons les impôts de 2 % en 2027, c’est promis."}
    paraphrased = Summary((sentence("La personne promet une baisse de 2 % en 2027.", P3),))
    quoted = Summary(
        (sentence("La personne promet : « Nous baisserons les impôts de 2 % en 2027 ».", P3),)
    )

    assert refusal(paraphrased, passages) is SummaryRefusal.NUMBER_OUTSIDE_QUOTE
    assert check_summary(quoted, passages) == quoted


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        # The passage goes on with a comma: the period is the writer's, it moves after the marks.
        (
            "Elle affirme : « Nous ne voterons pas ce texte. »",
            "Elle affirme : « Nous ne voterons pas ce texte ».",
        ),
        (
            "Elle dit « nous ne voterons pas ce texte; » puis se tait.",
            "Elle dit « Nous ne voterons pas ce texte »; puis se tait.",
        ),
        # Punctuation after the marks already ends the sentence: none is added.
        (
            "Elle affirme : « Nous ne voterons pas ce texte. ».",
            "Elle affirme : « Nous ne voterons pas ce texte ».",
        ),
        # The speaker's own comma stays inside.
        (
            "Elle dit : « Nous ne voterons pas ce texte, ».",
            "Elle dit : « Nous ne voterons pas ce texte, ».",
        ),
    ],
)
def test_a_final_period_inside_the_quote_marks_is_accepted(written: str, shown: str) -> None:
    checked = check_summary(Summary((sentence(written, C01),)), C01_PASSAGES)

    assert checked.sentences[0].text == shown
    assert check_summary(checked, C01_PASSAGES) == checked


@pytest.mark.parametrize("mark", ["?", "!"])
def test_a_question_mark_inside_the_quote_marks_must_be_the_speakers(mark: str) -> None:
    assert (
        c01_refusal(f"Elle demande : « Nous ne voterons pas ce texte {mark} »")
        is SummaryRefusal.QUOTE_NOT_IN_PASSAGE
    )


NEG = PassageId(uuid7())


@pytest.mark.parametrize(
    ("passage", "quote"),
    [
        ("Je ne suis pas favorable à la retraite à 60 ans.", "favorable à la retraite à 60 ans"),
        ("Je ne suis pas favorable à la retraite à 60 ans.", "suis pas favorable"),
        ("Je n’accepterai jamais cette réforme.", "accepterai jamais cette réforme"),
        ("Je n’accepterai jamais cette réforme.", "cette réforme"),
        ("Nous agirons sans augmenter les impôts.", "augmenter les impôts"),
        ("Ni la dette ni les impôts : rien.", "les impôts"),
        ("Nous ne voulons plus de cette dette.", "de cette dette"),
    ],
)
def test_a_quotation_cut_after_a_negation_is_refused(passage: str, quote: str) -> None:
    summary = Summary((sentence(f"La personne dit : « {quote} ».", NEG),))

    assert refusal(summary, {NEG: passage}) is SummaryRefusal.QUOTE_AFTER_NEGATION


def test_a_quotation_that_keeps_its_negation_is_accepted() -> None:
    negated, plain = PassageId(uuid7()), PassageId(uuid7())
    passages = {
        NEG: "Je ne suis pas favorable à la retraite à 60 ans.",
        negated: "Nous ne voulons pas réduire la dette.",
        plain: "Il faut réduire la dette.",
    }
    summary = Summary(
        (
            sentence("Elle dit : « Je ne suis pas favorable à la retraite à 60 ans ».", NEG),
            # Cut after a negation in one cited passage, found whole in another.
            sentence("Elle veut « réduire la dette ».", negated, plain),
        )
    )

    assert check_summary(summary, passages) == summary


def c01_parse(text: str) -> Summary:
    raw = json.dumps({"sentences": [{"text": text, "passages": ["P1"]}]}, ensure_ascii=False)
    return parse_summary_output(raw, {"P1": C01}, C01_PASSAGES)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Au total, la personne soutient à 100 % l'hypothèse.", "number_outside_quote"),
        ("Elle dit ‘je voterai ce texte avec enthousiasme’.", "quote_not_in_passage"),
        ("Elle dit 'je voterai ce texte avec enthousiasme'.", "quote_not_in_passage"),
    ],
)
def test_the_sentences_of_finding_c01_are_refused(text: str, reason: str) -> None:
    with pytest.raises(InvalidSummaryError) as refused:
        c01_parse(text)

    assert refused.value.reason == reason


def test_the_faithful_sentence_of_finding_c01_is_accepted() -> None:
    summary = c01_parse("Elle affirme : « Nous ne voterons pas ce texte. »")

    assert summary.sentences[0].text == "Elle affirme : « Nous ne voterons pas ce texte »."
