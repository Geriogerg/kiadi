# SPDX-License-Identifier: AGPL-3.0-or-later
"""The user's hypothesis, normalized and hashed (roadmap S10): the key of the stance cache."""

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from paroles.domain.hypothesis import (
    has_hidden_characters,
    hypothesis_hash,
    normalize_hypothesis,
)


# S10-T1
@pytest.mark.parametrize(
    ("typed", "normalized"),
    [
        ("  L'orateur veut   réduire la dette \n", "L'orateur veut réduire la dette"),
        ("L’orateur veut « réduire » la dette", 'L\'orateur veut "réduire" la dette'),
        ("L‘orateur veut “réduire” la dette", 'L\'orateur veut "réduire" la dette'),
        ("L'orateur veut «\u202fréduire\u202f» la dette", 'L\'orateur veut "réduire" la dette'),
        (
            "Les Républicains et l'UE\u00a0: \ufb01n du traité",
            "Les Républicains et l'UE : fin du traité",
        ),
        ("La TVA à \uff15 %", "La TVA à 5 %"),
        # S10-T76 (final review): NFKC turns the acute accent into a space and a combining accent.
        ("L\u00b4orateur veut réduire la dette", "L'orateur veut réduire la dette"),
        ("L\u1feforateur veut réduire la dette", "L'orateur veut réduire la dette"),  # Greek varia
        # S10-T81: what NFKC turns into a spaced acute accent, as it does U+00B4: oxia, tonos.
        ("L\u1ffdorateur veut réduire la dette", "L'orateur veut réduire la dette"),
        ("L\u0384orateur veut réduire la dette", "L'orateur veut réduire la dette"),
        # S10-T87: the combining acute accent after a space of any kind.
        ("L\t\u0301orateur veut réduire la dette", "L'orateur veut réduire la dette"),
        # S10-T89 (fourth round): a spacing acute typed as a quote keeps the word space before it.
        ("L'orateur a dit \u00b4non\u00b4", "L'orateur a dit 'non'"),
        ("L'orateur a dit \u1ffdnon\u1ffd", "L'orateur a dit 'non'"),
        ("L'orateur a dit \u0384non\u0384", "L'orateur a dit 'non'"),
        # S10-T93 (fifth round): a curly quote used the other way round keeps the word space.
        ("a dit \u201cnon\u201c à la réforme", 'a dit "non" à la réforme'),
        ("a dit \u201dnon\u201d à la réforme", 'a dit "non" à la réforme'),
        ("a dit \u201enon\u201c à la réforme", 'a dit "non" à la réforme'),
        ("a dit \u00bbnon\u00ab à la réforme", 'a dit "non" à la réforme'),
        ("a dit \u00ab\u00a0non\u00a0\u00bb, à la réforme", 'a dit "non", à la réforme'),
        # S10-T95 (sixth round): a reversed mark after or before punctuation; elision; a period.
        ("a dit \u201cnon !\u201c à la réforme", 'a dit "non !" à la réforme'),
        ("a dit \u201enon !\u201c à la réforme", 'a dit "non !" à la réforme'),
        ("a dit \u201c3 %\u201c de hausse", 'a dit "3 %" de hausse'),
        ("a dit \u201d\u2026non\u201d à la réforme", 'a dit "...non" à la réforme'),
        ("a dit \u00bb...non\u00ab à la réforme", 'a dit "...non" à la réforme'),
        ("a dit \u201d(sic) non\u201d à", 'a dit "(sic) non" à'),
        ("l'\u00ab\u00a0État\u00a0\u00bb paiera", 'l\'"État" paiera'),
        ("a dit \u00ab\u00a0non\u00a0\u00bb. Puis", 'a dit "non". Puis'),
        ("(\u00ab\u00a0non\u00a0\u00bb)", '("non")'),
        # S10-T97 (seventh round): a closing mark before an ellipsis or another mark; an opening
        # mark after a colon or a dash.
        ("X a répondu \u00ab\u00a0non\u00a0\u00bb\u2026 à la loi", 'X a répondu "non"... à la loi'),
        ("X a répondu \u00ab\u00a0non\u00a0\u00bb...", 'X a répondu "non"...'),
        ("X dit \u00ab Il a dit \u00ab non \u00bb\u00bb ici", 'X dit "Il a dit "non"" ici'),
        ("X a voté \u00ab oui \u00bb/\u00ab non \u00bb ici", 'X a voté "oui"/"non" ici'),
        ("a dit \u00ab non \u00bb- à la réforme", 'a dit "non"- à la réforme'),
        ("X a dit\u00a0:\u00ab non \u00bb", 'X a dit :"non"'),
        ("X a dit \u2014\u00ab non \u00bb", 'X a dit \u2014"non"'),
        # S10-T99 (eighth round): nothing opens a quote right after a currency or a unit.
        ("X a dit \u201c3 \u20ac\u201c de hausse", 'X a dit "3 \u20ac" de hausse'),
        ("X a dit \u201c20 \u00b0\u201c de plus", 'X a dit "20 \u00b0" de plus'),
    ],
)
def test_normalize_folds_width_spaces_and_quotes_and_keeps_case(
    typed: str, normalized: str
) -> None:
    assert normalize_hypothesis(typed) == normalized


@given(st.text(max_size=200))
# S10-T87 (third round): a combining acute accent after a space that is not U+0020.
@example("L\t\u0301orateur veut réduire la dette")
@example("L \t\u0301orateur veut réduire la dette")
@example("L\u2028\u0301orateur veut réduire la dette")
def test_normalizing_twice_changes_nothing(text: str) -> None:
    once = normalize_hypothesis(text)

    assert normalize_hypothesis(once) == once


# S10-T2
def test_hash_is_equal_for_two_spellings_and_differs_for_another_text_or_case() -> None:
    typed = hypothesis_hash("L’orateur veut  « réduire » la dette")

    assert typed == hypothesis_hash(' L\'orateur veut "réduire" la dette')
    assert typed != hypothesis_hash("L'orateur veut réduire la dette publique")
    assert typed != hypothesis_hash('l\'orateur veut "réduire" la dette')
    assert len(typed) == 64
    assert int(typed, 16) >= 0


# R03: a hypothesis is shown to the classifier and echoed by the share link; nothing in it may
# be invisible.
@pytest.mark.parametrize(
    "char",
    [
        "\u200b",  # zero-width space (Cf)
        "\U000e0041",  # tag letter A (Cf)
        "\u202e",  # right-to-left override (Cf)
        "\ue000",  # private use (Co)
        "\u0378",  # unassigned (Cn)
        "\ud800",  # lone surrogate (Cs)
        "\u001b",  # escape (Cc)
    ],
)
def test_hidden_characters_are_found(char: str) -> None:
    assert has_hidden_characters(f"L'orateur veut{char} réduire la dette")


@pytest.mark.parametrize(
    "text",
    [
        "L’orateur veut « réduire » la dette\u00a0: c'est écrit à 5 %",
        "L'orateur veut\u0009réduire\u000ala dette",
    ],
)
def test_visible_text_has_no_hidden_characters(text: str) -> None:
    assert not has_hidden_characters(text)
