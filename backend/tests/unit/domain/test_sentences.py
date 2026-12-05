# SPDX-License-Identifier: AGPL-3.0-or-later
"""French sentence splitter (roadmap S06, ADR-0012). Synthetic sentences, fictional persons."""

import time
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from paroles.domain.sentences import split_sentences

CASES_FILE = Path(__file__).resolve().parents[2] / "fixtures" / "sentences" / "sentences_fr.txt"


def _cases() -> list[tuple[str, list[str]]]:
    """The 50 cases of the fixture: (number and difficulty, expected sentences)."""
    cases: list[tuple[str, list[str]]] = []
    title, lines = "", []
    for raw in [*CASES_FILE.read_text(encoding="utf-8").splitlines(), ""]:
        if raw.startswith("#"):
            title = raw.lstrip("# ")
        elif raw.strip():
            lines.append(raw)
        elif lines:
            cases.append((title, lines))
            lines = []
    return cases


def sentences(text: str) -> list[str]:
    return [text[span.start : span.end] for span in split_sentences(text)]


def test_the_fixture_holds_50_cases() -> None:
    assert len(_cases()) == 50


# B1
@pytest.mark.parametrize(("title", "expected"), _cases(), ids=[case[0][:2] for case in _cases()])
def test_tricky_french_cases(title: str, expected: list[str]) -> None:
    assert sentences(" ".join(expected)) == expected, title


# B2
def test_a_line_break_always_ends_a_sentence() -> None:
    assert sentences("Je le dis sans détour\nmais je le dis.\n\nVoilà") == [
        "Je le dis sans détour",
        "mais je le dis.",
        "Voilà",
    ]


# B3. The typography of the Assemblée nationale records: no-break spaces before "?", "!" and
# "»", asides between dashes, civilities followed by a no-break space.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Pourquoi\xa0? Pour qui\xa0!", ["Pourquoi\xa0?", "Pour qui\xa0!"]),
        (
            "Il a dit\xa0: «\xa0Nous tiendrons.\xa0» Je le crois.",
            ["Il a dit\xa0: «\xa0Nous tiendrons.\xa0»", "Je le crois."],
        ),
        (
            "Notre pays –\xa0dois-je le rappeler\xa0?\xa0– reste une cible.",
            ["Notre pays –\xa0dois-je le rappeler\xa0?\xa0– reste une cible."],
        ),
        (
            "Le fonds –\xa0que nous avons créé\xa0!\xa0– est utile. Il faut le garder.",
            ["Le fonds –\xa0que nous avons créé\xa0!\xa0– est utile.", "Il faut le garder."],
        ),
        (
            "Contrairement à MM.\xa0Varenne et Lacombe, je voterai pour.",
            ["Contrairement à MM.\xa0Varenne et Lacombe, je voterai pour."],
        ),
        (
            "Je l’ai dit à Mme\xa0Valcourt. Elle a compris.",
            ["Je l’ai dit à Mme\xa0Valcourt.", "Elle a compris."],
        ),
        (
            "Nous attendions mieux… Mais c’est ainsi.",
            ["Nous attendions mieux…", "Mais c’est ainsi."],
        ),
    ],
)
def test_parliamentary_typography(text: str, expected: list[str]) -> None:
    assert sentences(text) == expected


# B5. Found in the real records: an initial is a capital letter ("il en a." ends a sentence), and
# an abbreviation written in capitals is an acronym ("le groupe DR."), except "MM.".
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Il en veut, il en a. Il le montre.", ["Il en veut, il en a.", "Il le montre."]),
        (
            "Le café s’appelle Chez Bob’s. Il ferme tôt.",
            ["Le café s’appelle Chez Bob’s.", "Il ferme tôt."],
        ),
        (
            "Le texte vient du groupe DR. Il sera lu demain.",
            ["Le texte vient du groupe DR.", "Il sera lu demain."],
        ),
    ],
)
def test_a_lowercase_letter_or_an_acronym_before_a_full_stop_ends_the_sentence(
    text: str, expected: list[str]
) -> None:
    assert sentences(text) == expected


# B6. "art." and "vol." hold the full stop only before a number, a code reference or a Roman
# numeral: they are also common words.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Il parle du vol. Ce n’est pas le sujet.", ["Il parle du vol.", "Ce n’est pas le sujet."]),
        ("C’est une œuvre d’art. Elle restera.", ["C’est une œuvre d’art.", "Elle restera."]),
        ("Il parle du vol. C’est grave.", ["Il parle du vol.", "C’est grave."]),
        ("Il parle du vol. Il a été jugé.", ["Il parle du vol.", "Il a été jugé."]),
        (
            "C’est une œuvre d’art. M. Exemple l’a dit.",
            ["C’est une œuvre d’art.", "M. Exemple l’a dit."],
        ),
        ("Voyez l’art. 40 et le vol. 2 du rapport.", ["Voyez l’art. 40 et le vol. 2 du rapport."]),
        ("Voyez l’art. L. 218-2 du code.", ["Voyez l’art. L. 218-2 du code."]),
        (
            "Voyez l’art. R. 123-4 et l’art. LO 135.",
            ["Voyez l’art. R. 123-4 et l’art. LO 135."],
        ),
        (
            "Voyez l’art. IV de la loi et le vol. II du rapport.",
            ["Voyez l’art. IV de la loi et le vol. II du rapport."],
        ),
        ("Lisez l’art. Ier de la Constitution.", ["Lisez l’art. Ier de la Constitution."]),
    ],
)
def test_art_and_vol_are_abbreviations_only_before_a_number(text: str, expected: list[str]) -> None:
    assert sentences(text) == expected


# B7. A long run of terminal punctuation with no space after it is read in linear time (each
# start inside the run used to be tried again: 100,000 characters took minutes).
def test_a_long_run_of_punctuation_is_read_in_linear_time() -> None:
    text = "!" * 30_000 + "x"
    began = time.perf_counter()

    assert sentences(text) == [text]
    assert time.perf_counter() - began < 1


_PIECES = st.sampled_from(
    [
        "mot",
        "Phrase",
        "M.",
        "art.",
        "etc.",
        "O.N.U.",
        "…",
        "...",
        "?",
        "!",
        ".",
        "«",
        "»",
        "(",
        ")",
        "–",
        "2,5",
        "49.3",
        "\xa0",
        " ",
        "  ",
        "\n",
        "\t",
        "É",
    ]
)


# B4
@given(st.lists(_PIECES, max_size=80).map("".join))
def test_sentences_are_ordered_spans_and_only_whitespace_is_left_out(text: str) -> None:
    spans = split_sentences(text)

    position = 0
    for span in spans:
        assert position <= span.start < span.end <= len(text)
        assert not text[position : span.start].strip()
        piece = text[span.start : span.end]
        assert piece == piece.strip()
        position = span.end
    assert not text[position:].strip()
