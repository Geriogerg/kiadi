# SPDX-License-Identifier: AGPL-3.0-or-later
"""The same words already there (roadmap S21, ADR-0034 point 7): what the duplicate check of a
contribution finds among the statements of its source and the moderated statements of its
person. Fictional persons, invented words only."""

import pytest

from paroles.domain.duplicates import (
    ALREADY_PRESENT,
    NO_DUPLICATE,
    OVERLAP,
    DuplicateVerdict,
    Overlap,
    find_duplicates,
)
from paroles.domain.entities import Statement
from paroles.domain.enums import CheckResult, DataLayer, VerificationLevel, Visibility
from paroles.domain.ids import ContributionId, PersonId, SourceId, StatementId, uuid7

PERSON = PersonId(uuid7())
OTHER = PersonId(uuid7())
QUOTE = "Nous ouvrirons douze classes l'an prochain dans le canton."
SHORTER = "Nous ouvrirons douze classes l'an prochain."
PASS = DuplicateVerdict(CheckResult.PASS, NO_DUPLICATE)


def said(
    text: str, *, person: PersonId = PERSON, visibility: Visibility = Visibility.PUBLIC
) -> Statement:
    return Statement(
        id=StatementId(uuid7()),
        source_id=SourceId(uuid7()),
        person_id=person,
        text=text,
        language="fr",
        layer=DataLayer.CURATED,
        verification_level=VerificationLevel.OFFICIAL,
        visibility=visibility,
        contribution_id=ContributionId(uuid7()),
    )


def review(reason: Overlap, statement: Statement) -> DuplicateVerdict:
    return DuplicateVerdict(CheckResult.NEEDS_REVIEW, OVERLAP, (reason,), (statement.id,))


def present(statement: Statement) -> DuplicateVerdict:
    return DuplicateVerdict(CheckResult.FAIL, ALREADY_PRESENT, (), (statement.id,))


PUBLIC_WHOLE = said(f"Le budget est voté. {QUOTE} Nous tiendrons parole.")
PUBLIC_SAME = said("NOUS OUVRIRONS DOUZE CLASSES L\N{RIGHT SINGLE QUOTATION MARK}AN PROCHAIN")
PUBLIC_PART = said("Nous ouvrirons douze classes")
PUBLIC_SHORT = said("Douze classes.")
PUBLIC_FOUR = said("Le préfet viendra l'an prochain dans six mois.")  # « l'an prochain dans »
PUBLIC_THREE = said("Rien ne bouge dans le canton, voilà tout.")  # « dans le canton »
HELD = said(QUOTE, visibility=Visibility.HIDDEN_PENDING)
OTHERS = said(QUOTE, person=OTHER)
OTHERS_HELD = said(f"Il a dit : {QUOTE}", person=OTHER, visibility=Visibility.HIDDEN_PENDING)
MODERATED = said(f"Puis : {QUOTE}", visibility=Visibility.HIDDEN_MODERATED)
REMOVED = said("douze classes l'an prochain dans", visibility=Visibility.REMOVED_LEGAL)
REMOVED_SHORT = said("Jamais de la vie, jamais.", visibility=Visibility.REMOVED_LEGAL)
# Fewer than four words, each whole within QUOTE: what moderation took away, or what waits.
REMOVED_TINY = said("Douze classes !", visibility=Visibility.REMOVED_LEGAL)
MODERATED_TINY = said("Dans le canton.", visibility=Visibility.HIDDEN_MODERATED)
HELD_TINY = said("Douze classes.", visibility=Visibility.HIDDEN_PENDING)


# ADR-0034 point 7: on the same source, a quote whose words are already in a public statement
# of its person is refused; one that holds such a statement and adds words, or that shares four
# words in a row with one, waits for a moderator; another person's words on the source, a
# statement of the source that is not public, a statement of the person hidden or removed by
# moderation on any source, wait too. Fewer than four words in common is no overlap, unless the
# whole quote is in the statement, or the whole statement of the person in the quote (a short
# public one, or one moderation hid or removed, or one that waits: more words around words taken
# away never publish them again). Words compared as the text check compares them.
@pytest.mark.parametrize(
    ("case", "quote", "on_the_source", "moderated", "expected"),
    [
        ("nothing there", QUOTE, [], [], PASS),
        ("within a public statement of the person", QUOTE, [PUBLIC_WHOLE], [], None),
        ("the same words, another typography", SHORTER, [PUBLIC_SAME], [], None),
        ("a public statement, whole within the quote", QUOTE, [PUBLIC_PART], [], "extends"),
        ("a short public statement within the quote", QUOTE, [PUBLIC_SHORT], [], "extends"),
        ("four words in a row with a public statement", QUOTE, [PUBLIC_FOUR], [], "extends"),
        ("three words in a row only", QUOTE, [PUBLIC_THREE], [], PASS),
        ("the person's statement held on the source", QUOTE, [HELD], [], "held"),
        ("another person's words on the source", QUOTE, [OTHERS], [], "other"),
        ("another person's held words on the source", QUOTE, [OTHERS_HELD], [], "other_held"),
        ("hidden by moderation, another source", QUOTE, [], [MODERATED], "moderated"),
        ("removed for a legal reason, another source", QUOTE, [], [REMOVED], "removed"),
        ("a short quote whole in a removed statement", "Jamais.", [], [REMOVED_SHORT], "short"),
        ("a short removed statement in the quote", QUOTE, [], [REMOVED_TINY], "removed_tiny"),
        ("a short hidden statement in the quote", QUOTE, [], [MODERATED_TINY], "moderated_tiny"),
        (
            "a short removed statement in the quote, on the source",
            QUOTE,
            [REMOVED_TINY],
            [REMOVED_TINY],
            "removed_tiny",
        ),
        ("a short held statement in the quote", QUOTE, [HELD_TINY], [], "held_tiny"),
    ],
)
def test_the_same_words_already_there(
    case: str,
    quote: str,
    on_the_source: list[Statement],
    moderated: list[Statement],
    expected: DuplicateVerdict | str | None,
) -> None:
    wanted = {
        None: present(on_the_source[0]) if on_the_source else None,
        "extends": review(Overlap.EXTENDS_PUBLIC, on_the_source[0]) if on_the_source else None,
        "held": review(Overlap.HELD_ENTRY, HELD),
        "other": review(Overlap.OTHER_PERSON, OTHERS),
        "other_held": review(Overlap.OTHER_PERSON, OTHERS_HELD),
        "moderated": review(Overlap.MODERATED_OVERLAP, MODERATED),
        "removed": review(Overlap.REMOVED_LEGAL_OVERLAP, REMOVED),
        "short": review(Overlap.REMOVED_LEGAL_OVERLAP, REMOVED_SHORT),
        "removed_tiny": review(Overlap.REMOVED_LEGAL_OVERLAP, REMOVED_TINY),
        "moderated_tiny": review(Overlap.MODERATED_OVERLAP, MODERATED_TINY),
        "held_tiny": review(Overlap.HELD_ENTRY, HELD_TINY),
    }
    verdict = find_duplicates(
        quote, person_id=PERSON, on_the_source=on_the_source, moderated=moderated
    )

    assert verdict == (expected if isinstance(expected, DuplicateVerdict) else wanted[expected])


# A refusal wins over every reason to review; the reasons and the statements are given once
# each, in a fixed order, whatever the order they were read in.
def test_a_refusal_wins_and_the_reasons_are_given_in_order() -> None:
    other_too = said(QUOTE, person=OTHER)

    refused = find_duplicates(
        QUOTE, person_id=PERSON, on_the_source=[OTHERS, PUBLIC_WHOLE], moderated=[REMOVED]
    )
    held = find_duplicates(
        QUOTE,
        person_id=PERSON,
        on_the_source=[other_too, HELD, OTHERS, MODERATED],
        moderated=[MODERATED, REMOVED],
    )

    assert refused == present(PUBLIC_WHOLE)
    assert held == DuplicateVerdict(
        CheckResult.NEEDS_REVIEW,
        OVERLAP,
        (
            Overlap.REMOVED_LEGAL_OVERLAP,
            Overlap.MODERATED_OVERLAP,
            Overlap.OTHER_PERSON,
            Overlap.HELD_ENTRY,
        ),
        tuple(sorted({other_too.id, HELD.id, OTHERS.id, MODERATED.id, REMOVED.id}, key=str)),
    )
