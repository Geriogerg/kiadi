# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding a quote, word for word, in the text of its source (roadmap S21, ADR-0034 point 2).

Synthetic sentences of fictional persons. A quote passes only when its words are, as they are,
one whole sentence or quotation of the person; words found in another form go to review; words
absent from a page read in full are contradicted; a page that cannot be read gives an error.
"""

import pytest

from paroles.domain.enums import CheckResult, PublisherKind
from paroles.domain.quote_match import Context, PageText, Paragraph, verify_text

NAMES = ("Maëlle Lescarbat", "Mme Lescarbat")
# Enough words around the quotes for the page to count as read in full.
FILLER = Paragraph(
    "La séance a duré trois heures dans la salle du conseil régional. "
    + "Les élus ont examiné le budget ligne par ligne, chapitre après chapitre. " * 10
)
QUOTED = Paragraph(
    "La présidente a tranché. « Nous ouvrirons douze classes l’an prochain. Les familles "
    "attendent ce geste depuis longtemps. » Elle a ensuite quitté la salle."
)


def page(*paragraphs: Paragraph, full_text: str = "", **flags: bool) -> PageText:
    return PageText(paragraphs=(*paragraphs, FILLER), full_text=full_text, **flags)


def check(
    quote: str,
    text: PageText,
    *,
    publisher: PublisherKind | None = PublisherKind.MEDIA,
    context: Context = Context.PAGE,
) -> tuple[CheckResult, str, str | None]:
    found = verify_text(quote, text, context=context, publisher_kind=publisher, names=NAMES)
    return found.result, found.code, found.text


def test_quoted_words_pass_and_the_stored_text_is_the_page_own() -> None:
    result, code, text = check("nous ouvrirons douze classes l'an prochain", page(QUOTED))

    assert (result, code) == (CheckResult.PASS, "verbatim")
    assert text == "Nous ouvrirons douze classes l’an prochain."


@pytest.mark.parametrize(
    "quote",
    [
        "« Nous ouvrirons douze classes l’an prochain. »",
        '"Nous ouvrirons  douze classes l\'an prochain"',
        "NOUS OUVRIRONS DOUZE CLASSES L’AN PROCHAIN…",
        "Nous ouvrirons douze classes l’an prochain. Les familles attendent ce geste depuis "
        "longtemps.",
    ],
)
def test_typography_and_case_do_not_matter(quote: str) -> None:
    assert check(quote, page(QUOTED))[0] is CheckResult.PASS


@pytest.mark.parametrize(
    "quote",
    [
        "Nous fermerons douze classes l’an prochain.",  # a word altered
        "Nous n’ouvrirons pas douze classes l’an prochain.",  # a negation
        "Nous ouvrirons treize classes l’an prochain.",  # a number
        "Nous ouvrirons classes l’an prochain.",  # a word dropped
    ],
)
def test_a_changed_word_never_passes_and_is_contradicted_on_a_page_read_in_full(
    quote: str,
) -> None:
    assert check(quote, page(QUOTED))[:2] == (CheckResult.FAIL, "not_found")


@pytest.mark.parametrize(
    ("paragraph", "quote", "code"),
    [
        (QUOTED, "douze classes", "too_short"),
        (QUOTED, "Nous ouvrirons douze classes", "partial_sentence"),
        (QUOTED, "les familles attendent ce geste", "partial_sentence"),
        (QUOTED, "La présidente a tranché.", "outside_quotation_marks"),
        (
            Paragraph("« Nous agirons vite. » Puis elle a ajouté : « Nous verrons bien. »"),
            "Nous agirons vite. Puis elle a ajouté : Nous verrons bien.",
            "across_quotations",
        ),
        (
            Paragraph("« Nous ne céderons pas, a-t-elle affirmé, sur les retraites. »"),
            "Nous ne céderons pas, a-t-elle affirmé, sur les retraites.",
            "incise",
        ),
        (
            Paragraph("« Nous ne céderons pas, insiste Maëlle Lescarbat, sur les retraites. »"),
            "Nous ne céderons pas, insiste Maëlle Lescarbat, sur les retraites.",
            "incise",
        ),
        (
            Paragraph("« Nous ne céderons pas, a-t-elle affirmé, sur les retraites. »"),
            "Nous ne céderons pas sur les retraites.",
            "incise_removed",
        ),
        (
            Paragraph("« Nous ferons […] ce qu’il faut pour les lycées. »"),
            "Nous ferons ce qu’il faut pour les lycées.",
            "elided",
        ),
        (
            Paragraph("« Nous ferons, quoi qu’il arrive, ce qu’il faut pour les lycées. »"),
            "Nous ferons […] ce qu’il faut pour les lycées.",
            "elided",
        ),
    ],
)
def test_words_found_in_another_form_than_a_whole_quotation_go_to_review(
    paragraph: Paragraph, quote: str, code: str
) -> None:
    assert check(quote, page(paragraph))[:2] == (CheckResult.NEEDS_REVIEW, code)


def test_a_whole_quotation_passes_whatever_its_length() -> None:
    text = page(Paragraph("Elle a dénoncé une décision « inacceptable » et quitté la salle."))

    assert check("inacceptable", text) == (CheckResult.PASS, "verbatim", "inacceptable")


def test_a_pull_quote_is_a_quotation() -> None:
    text = page(Paragraph("Nous ouvrirons douze classes l’an prochain.", quote=True))

    assert check("Nous ouvrirons douze classes l’an prochain", text)[0] is CheckResult.PASS


def test_every_occurrence_is_tried() -> None:
    text = page(
        Paragraph("Le mot d’ordre est connu : nous tiendrons bon jusqu’au bout."),
        Paragraph("Elle a conclu : « Nous tiendrons bon jusqu’au bout. »"),
    )

    assert check("Nous tiendrons bon jusqu’au bout.", text)[0] is CheckResult.PASS


@pytest.mark.parametrize(
    ("publisher", "result", "code"),
    [
        (PublisherKind.OFFICIAL, CheckResult.PASS, "verbatim"),
        (PublisherKind.PARLIAMENT, CheckResult.PASS, "verbatim"),
        (PublisherKind.MEDIA, CheckResult.NEEDS_REVIEW, "outside_quotation_marks"),
        (None, CheckResult.NEEDS_REVIEW, "outside_quotation_marks"),
    ],
)
def test_only_an_official_or_parliament_text_needs_no_quotation_marks(
    publisher: PublisherKind | None, result: CheckResult, code: str
) -> None:
    text = page(
        Paragraph("Mme Maëlle Lescarbat. Je vous remercie. Nous financerons la ligne de bus.")
    )

    assert check("Nous financerons la ligne de bus.", text, publisher=publisher)[:2] == (
        result,
        code,
    )


@pytest.mark.parametrize("label", ["Q - ", "Question : ", "Q. "])
def test_a_question_of_an_official_transcript_goes_to_review(label: str) -> None:
    text = page(
        Paragraph(f"{label}Madame la présidente, allez-vous fermer la ligne de bus ?"),
        Paragraph("R - Nous ne fermerons aucune ligne cette année."),
    )
    official = PublisherKind.OFFICIAL

    assert check("Allez-vous fermer la ligne de bus ?", text, publisher=official)[:2] == (
        CheckResult.NEEDS_REVIEW,
        "question_turn",
    )
    assert check("Nous ne fermerons aucune ligne cette année.", text, publisher=official)[0] is (
        CheckResult.PASS
    )


def test_words_only_outside_the_article_go_to_review() -> None:
    comment = "Bravo madame la présidente, enfin des classes pour nos enfants."
    text = page(QUOTED, full_text=f"{QUOTED.text}\n{comment}")

    assert check(comment, text)[:2] == (CheckResult.NEEDS_REVIEW, "outside_article")


@pytest.mark.parametrize(
    "quote",
    [
        "Nous ouvirons douze classes l’an prochain.",  # a letter missing
        "Nous ouvrirons douze calsses l’an prochain.",  # two letters swapped
        "Nous ouvrirons douze classes l’an prochian, les familles attendent ce geste.",
    ],
)
def test_a_typo_goes_to_review(quote: str) -> None:
    assert check(quote, page(QUOTED))[:2] == (CheckResult.NEEDS_REVIEW, "near_match")


@pytest.mark.parametrize(
    "quote",
    [
        "Nous ouvrirons deux classes l’an prochain.",  # a number, even one letter away
        "Nous ouvrirons douze classes l’an prochain pas.",  # a negation word added
        "Nous ouvrirons douze classes cette année.",  # two words replaced
    ],
)
def test_a_near_match_that_changes_the_meaning_is_contradicted(quote: str) -> None:
    assert check(quote, page(QUOTED))[:2] == (CheckResult.FAIL, "not_found")


@pytest.mark.parametrize(
    ("flags", "result", "code"),
    [
        ({"paywalled": True}, CheckResult.ERROR, "paywalled"),
        ({"unreadable": True}, CheckResult.ERROR, "unreadable"),
    ],
)
def test_a_page_that_cannot_be_read_gives_an_error(
    flags: dict[str, bool], result: CheckResult, code: str
) -> None:
    assert check("Nous construirons un lycée neuf.", page(QUOTED, **flags))[:2] == (result, code)


def test_a_contradiction_needs_a_page_read_in_full() -> None:
    short = PageText(paragraphs=(QUOTED,))

    assert check("Nous construirons un lycée neuf.", short)[:2] == (
        CheckResult.NEEDS_REVIEW,
        "not_found_partial_page",
    )
    assert check("Nous construirons un lycée neuf.", PageText(paragraphs=()))[:2] == (
        CheckResult.ERROR,
        "no_text",
    )
    # A teaser behind a paywall is still read: its quotes pass.
    assert check("Nous ouvrirons douze classes l’an prochain.", page(QUOTED, paywalled=True))[
        0
    ] is (CheckResult.PASS)


def test_the_stored_text_keeps_the_final_mark_and_drops_hidden_characters() -> None:
    text = page(Paragraph("Elle a demandé : « Qui paiera\u00a0? » Personne n’a répondu."))
    hidden = page(Paragraph("« Nous agirons\u200b vite,   très   vite. »"))

    assert check("Qui paiera", text)[2] == "Qui paiera\u00a0?"
    assert check("Nous agirons vite, très vite", hidden)[2] == "Nous agirons vite, très vite."


TWEET = PageText(
    paragraphs=(
        Paragraph(
            "Le budget des collèges est voté. Soutien total aux #enseignants de la région !"
            "\n\n#Budget2027 #Collèges"
        ),
    )
)


@pytest.mark.parametrize(
    ("quote", "result", "code"),
    [
        (
            "Le budget des collèges est voté. Soutien total aux enseignants de la région !",
            CheckResult.PASS,
            "verbatim",
        ),
        ("Soutien total aux #enseignants de la région", CheckResult.PASS, "verbatim"),
        ("Le budget des collèges est voté", CheckResult.PASS, "verbatim"),
        ("Le budget des collèges", CheckResult.NEEDS_REVIEW, "partial_sentence"),
        ("Le budget des lycées est voté.", CheckResult.FAIL, "not_found"),
        ("Le budget des collèges est rejeté.", CheckResult.FAIL, "not_found"),
    ],
)
def test_a_tweet_is_its_author_own_text_read_in_full(
    quote: str, result: CheckResult, code: str
) -> None:
    found = check(quote, TWEET, publisher=None, context=Context.AUTHOR_TEXT)

    assert found[:2] == (result, code)


def test_a_short_tweet_passes_whole() -> None:
    tweet = PageText(paragraphs=(Paragraph("Bravo à nos agents ! 👏"),))

    assert check("Bravo à nos agents !", tweet, publisher=None, context=Context.AUTHOR_TEXT)[
        :2
    ] == (CheckResult.PASS, "verbatim")
