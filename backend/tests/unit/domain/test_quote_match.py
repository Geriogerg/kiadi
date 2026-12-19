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


# Review of S25a: the first code says why the words are held; the others ride along, for the
# approval to read every one of them (a cut quote can also be outside quotation marks).
@pytest.mark.parametrize(
    ("paragraph", "quote", "also"),
    [
        (
            Paragraph("La présidente a résumé. Nous ferons […] ce qu’il faut pour les lycées."),
            "Nous ferons ce qu'il faut pour les lycées.",
            ("outside_quotation_marks",),
        ),
        (
            Paragraph("« Nous agirons […] vite. » Puis elle a ajouté : « Nous verrons bien. »"),
            "Nous agirons vite. Puis elle a ajouté : Nous verrons bien.",
            ("across_quotations",),
        ),
        (
            Paragraph("« Nous ferons […] ce qu’il faut pour les lycées. »"),
            "Nous ferons ce qu'il faut pour les lycées.",
            (),
        ),
    ],
)
def test_words_held_for_several_reasons_keep_every_reason(
    paragraph: Paragraph, quote: str, also: tuple[str, ...]
) -> None:
    found = verify_text(
        quote,
        page(paragraph),
        context=Context.PAGE,
        publisher_kind=PublisherKind.MEDIA,
        names=NAMES,
    )

    assert (found.result, found.code, found.also) == (CheckResult.NEEDS_REVIEW, "elided", also)


# S25-a6: words found on the page but held for review keep the page's own characters, for the
# moderator to approve those and never the contributor's typing; words not found carry none.
ACROSS = Paragraph("« Nous agirons vite. » Puis elle a ajouté : « Nous verrons bien. »")
INCISE = Paragraph("« Nous ne céderons pas, a-t-elle affirmé, sur les retraites. »")
ELIDED_ON_THE_PAGE = Paragraph("« Nous ferons […] ce qu’il faut pour les lycées. »")
ASKED = Paragraph("Elle a lancé : « Qui votera pour ce budget ? » Personne n’a répondu.")
TRANSCRIPT = page(
    Paragraph("Q - Madame la présidente, allez-vous fermer la ligne de bus ?"),
    Paragraph("R - Nous ne fermerons aucune ligne cette année."),
)


@pytest.mark.parametrize(
    ("quote", "text", "publisher", "code", "kept"),
    [
        ("douze classes", page(QUOTED), PublisherKind.MEDIA, "too_short", "douze classes"),
        (
            "nous ouvrirons douze classes",
            page(QUOTED),
            PublisherKind.MEDIA,
            "partial_sentence",
            "Nous ouvrirons douze classes",
        ),
        (
            "la presidente a tranche",
            page(QUOTED),
            PublisherKind.MEDIA,
            "accents",
            None,  # found only once its accents are left out: not the page's words
        ),
        (
            "la présidente a tranché",
            page(QUOTED),
            PublisherKind.MEDIA,
            "outside_quotation_marks",
            "La présidente a tranché.",
        ),
        (
            "Nous agirons vite. Puis elle a ajouté : Nous verrons bien.",
            page(ACROSS),
            PublisherKind.MEDIA,
            "across_quotations",
            "Nous agirons vite. » Puis elle a ajouté : « Nous verrons bien.",
        ),
        (
            "Nous ne céderons pas, a-t-elle affirmé, sur les retraites",
            page(INCISE),
            PublisherKind.MEDIA,
            "incise",
            "Nous ne céderons pas, a-t-elle affirmé, sur les retraites.",
        ),
        (
            "Nous ferons ce qu'il faut pour les lycées.",
            page(ELIDED_ON_THE_PAGE),
            PublisherKind.MEDIA,
            "elided",
            "Nous ferons […] ce qu’il faut pour les lycées.",
        ),
        (
            "Allez-vous fermer la ligne de bus ?",
            TRANSCRIPT,
            PublisherKind.OFFICIAL,
            "question_turn",
            "allez-vous fermer la ligne de bus ?",
        ),
        (
            "Qui votera pour ce budget.",
            page(ASKED),
            PublisherKind.MEDIA,
            "final_mark",
            "Qui votera pour ce budget ?",
        ),
        # Not found as they are: nothing of the page to keep.
        (
            "Nous ferons […] ce qu’il faut pour les lycées.",
            page(Paragraph("« Nous ferons, quoi qu’il arrive, ce qu’il faut pour les lycées. »")),
            PublisherKind.MEDIA,
            "elided",
            None,
        ),
        (
            "Nous ne céderons pas sur les retraites.",
            page(INCISE),
            PublisherKind.MEDIA,
            "incise_removed",
            None,
        ),
        (
            "Nous ouvrirons douze classe l’an prochain.",
            page(QUOTED),
            PublisherKind.MEDIA,
            "near_match",
            None,
        ),
    ],
)
def test_words_found_but_held_keep_the_pages_characters(
    quote: str, text: PageText, publisher: PublisherKind, code: str, kept: str | None
) -> None:
    assert check(quote, text, publisher=publisher) == (CheckResult.NEEDS_REVIEW, code, kept)


def test_words_a_tweet_quotes_keep_the_tweets_characters() -> None:
    found = check(
        "nous fermerons toutes les écoles rurales du canton",
        QUOTING_TWEET,
        publisher=None,
        context=Context.AUTHOR_TEXT,
    )

    assert found == (
        CheckResult.NEEDS_REVIEW,
        "quoted_in_tweet",
        "Nous fermerons toutes les écoles rurales du canton.",
    )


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


# A tweet that quotes another speaker: the words between its quotation marks are not its
# author's (found by the review of part e: they passed as the author's own).
QUOTING_TWEET = PageText(
    paragraphs=(
        Paragraph(
            "Mon adversaire fictif a déclaré ce matin : « Nous fermerons toutes les écoles "
            "rurales du canton. » C’est exactement l’inverse de notre programme."
        ),
    )
)


@pytest.mark.parametrize(
    "quote",
    [
        "Nous fermerons toutes les écoles rurales du canton.",
        "Nous fermerons toutes les écoles rurales du canton",
        # The whole tweet holds them too.
        "Mon adversaire fictif a déclaré ce matin : « Nous fermerons toutes les écoles rurales "
        "du canton. » C’est exactement l’inverse de notre programme.",
        "Mon adversaire fictif a déclaré ce matin : Nous fermerons toutes les écoles rurales du "
        "canton.",
    ],
)
def test_words_a_tweet_puts_in_quotation_marks_go_to_review(quote: str) -> None:
    found = check(quote, QUOTING_TWEET, publisher=None, context=Context.AUTHOR_TEXT)

    assert found[:2] == (CheckResult.NEEDS_REVIEW, "quoted_in_tweet")


def test_the_words_of_a_quoting_tweet_outside_its_quotation_marks_pass() -> None:
    found = check(
        "C’est exactement l’inverse de notre programme.",
        QUOTING_TWEET,
        publisher=None,
        context=Context.AUTHOR_TEXT,
    )

    assert found[:2] == (CheckResult.PASS, "verbatim")


# Any other quotation mark a tweet may use (found by the ml-evaluator's review of verbatim/3:
# only guillemets, curly double quotes and paired straight double quotes were seen, so words in
# single quotes, low quotes, chevrons or reversed guillemets passed as the author's own).
SAID = "Nous fermerons toutes les écoles rurales du canton."


@pytest.mark.parametrize(
    ("opening", "closing"),
    [
        ("\u2018", "\u2019"),  # curly single quotes
        ("'", "'"),
        ("\u201e", "\u201c"),  # low then high double quotes
        ("\u201a", "\u2018"),  # low then high single quotes
        ("\u2039\u00a0", "\u00a0\u203a"),  # single chevrons
        ("\u203a", "\u2039"),  # single chevrons, reversed
        ("\u00bb", "\u00ab"),  # guillemets, reversed
        ("<<", ">>"),
        ("\uff02", "\uff02"),  # full-width double quotes
        ("''", "''"),
        ("``", "''"),
    ],
)
@pytest.mark.parametrize("where", ["the whole tweet", "a sentence of it"])
def test_words_between_any_quotation_marks_of_a_tweet_go_to_review(
    opening: str, closing: str, where: str
) -> None:
    quoted = f"{opening}{SAID}{closing}"
    text = quoted if where == "the whole tweet" else f"Il a dit ceci. {quoted} Je réponds non."
    tweet = PageText(paragraphs=(Paragraph(text),))

    found = check(SAID, tweet, publisher=None, context=Context.AUTHOR_TEXT)

    assert found[:2] == (CheckResult.NEEDS_REVIEW, "quoted_in_tweet")


@pytest.mark.parametrize(
    "text",
    [
        # A lone straight double quote before (an inch mark) shifts the pairing of the others.
        f'Le panneau fait 5" de haut. "{SAID}" Je réponds non.',
        # A word set off by single quotes inside the sentence, as guillemets already send it.
        "Ce budget est \u2018historique\u2019 pour nos collèges.",
    ],
)
def test_a_tweet_whose_marks_do_not_pair_still_sends_quoted_words_to_review(text: str) -> None:
    tweet = PageText(paragraphs=(Paragraph(text),))
    quote = SAID if SAID in text else text

    found = check(quote, tweet, publisher=None, context=Context.AUTHOR_TEXT)

    assert found[:2] == (CheckResult.NEEDS_REVIEW, "quoted_in_tweet")


def test_a_mark_that_opens_a_later_quotation_leaves_the_sentence_before_it_alone() -> None:
    said = "Nous tiendrons nos promesses."
    text = said + " " + chr(0xAB) + " Pas question " + chr(0xBB) + ", a dit mon adversaire fictif."
    tweet = PageText(paragraphs=(Paragraph(text),))

    found = check(said, tweet, publisher=None, context=Context.AUTHOR_TEXT)

    assert found[:2] == (CheckResult.PASS, "verbatim")


@pytest.mark.parametrize(
    "text",
    [
        "L\u2019école du village restera ouverte, c\u2019est promis.",
        "L'école du village restera ouverte, c'est promis.",
        "Aujourd\u2019hui, jusqu\u2019à la rentrée, l\u2019école reste ouverte.",
    ],
)
def test_an_apostrophe_in_a_tweet_is_no_quotation_mark(text: str) -> None:
    tweet = PageText(paragraphs=(Paragraph(text),))

    found = check(text, tweet, publisher=None, context=Context.AUTHOR_TEXT)

    assert found[:2] == (CheckResult.PASS, "verbatim")


# A number, its sign and its symbols are words of the quote (found by the ml-evaluator's review of
# the first dev run: a sign or a symbol changed passed, and the stored text lost them).
FIGURES = Paragraph(
    "Le ministre a répondu. « Le chômage a baissé de \u22125 % depuis 2020. La dette atteint "
    "1 200 milliards d’euros, soit 1,5 point de plus. » Puis il est parti. « Le déficit "
    "atteint 5 %. » Le taux est de 50 % ou de 5 %."
)


@pytest.mark.parametrize(
    "quote",
    [
        "Le chômage a baissé de 5 % depuis 2020.",  # the sign dropped
        "Le chômage a baissé de -5 € depuis 2020.",  # another symbol
        "Le chômage a baissé de -5 depuis 2020.",  # the symbol dropped
        "La dette atteint 1 200 milliards d’euros, soit 1 5 point de plus.",  # the comma
        "La dette atteint 1 200 milliards d’euros, soit 1.5 point de plus.",
        "La dette atteint 1 201 milliards d’euros, soit 1,5 point de plus.",
    ],
)
def test_a_changed_sign_symbol_or_number_never_passes(quote: str) -> None:
    assert check(quote, page(FIGURES))[0] is CheckResult.FAIL


@pytest.mark.parametrize(
    ("quote", "stored"),
    [
        ("Le chômage a baissé de -5% depuis 2020", "Le chômage a baissé de \u22125 % depuis 2020."),
        ("Le déficit atteint 5 %", "Le déficit atteint 5 %."),
        (
            "La dette atteint 1200 milliards d'euros, soit 1,5 point de plus.",
            "La dette atteint 1 200 milliards d’euros, soit 1,5 point de plus.",
        ),
    ],
)
def test_a_number_and_its_symbols_are_kept_whole_in_the_stored_text(
    quote: str, stored: str
) -> None:
    result, _, text = check(quote, page(FIGURES))

    assert result is CheckResult.PASS
    assert text == stored


def test_words_stopping_before_a_symbol_of_the_sentence_go_to_review() -> None:
    result, code, _ = check("Le déficit atteint 5", page(FIGURES))

    assert (result, code) == (CheckResult.NEEDS_REVIEW, "partial_sentence")


def test_a_question_quoted_as_a_statement_goes_to_review() -> None:
    asked = Paragraph("Elle a lancé : « Qui votera pour ce budget ? » Personne n’a répondu.")

    assert check("Qui votera pour ce budget ?", page(asked))[0] is CheckResult.PASS
    assert check("Qui votera pour ce budget", page(asked))[0] is CheckResult.PASS
    assert check("Qui votera pour ce budget.", page(asked))[:2] == (
        CheckResult.NEEDS_REVIEW,
        "final_mark",
    )


def test_a_quote_typed_without_its_accents_goes_to_review_never_to_failure() -> None:
    accented = Paragraph("Elle a conclu. « Le collège sera rénové dès l’été prochain. »")

    assert check("Le college sera renove des l'ete prochain.", page(accented))[:2] == (
        CheckResult.NEEDS_REVIEW,
        "accents",
    )
