# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assemblée nationale Syceron adapter (roadmap S04). Fictional speakers and invented text only."""

import re
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from _pytest.mark import ParameterSet

from paroles.adapters.sources.an_syceron import Speaker, SyceronAdapter
from paroles.domain.entities import Person
from paroles.domain.entry_format import EntryV1, Licence, PartialDate
from paroles.domain.enums import (
    AttributionMethod,
    DataLayer,
    DatePrecision,
    PersonKind,
    SourceKind,
)
from paroles.domain.errors import SourceReadError
from paroles.domain.ids import PersonId, uuid7

NS = "http://schemas.assemblee-nationale.fr/referentiel"
UID = "CRSANR5L17S9999O1N001"


def registered(actor: str, qid: str, name: str) -> Person:
    return Person(
        id=PersonId(uuid7()),
        display_name=name,
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=qid,
        an_actor_ref=actor,
    )


SPEAKERS = {
    "PA000001": registered("PA000001", "Q100000001", "Alice Exemple"),
    "PA000002": registered("PA000002", "Q100000002", "Bruno Exemple"),
}
# How the record names each speaker; a paragraph names its actor unless a test says otherwise.
NAMES = {"PA000001": "Mme Alice Exemple (EX)", "PA000002": "M. Bruno Exemple (EX)"}
NAMED = "<the actor's name>"
RETRIEVED = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)


def para(
    syceron: int,
    text: str,
    *,
    actor: str | None = "PA000001",
    code: str = "PAROLE_GENERIQUE",
    role: str = "",
    point: int = 1,
    stime: float | None = None,
    speaker: str | None = NAMED,
) -> str:
    attrs = (
        f'valeur_ptsodj="{point}" ordinal_prise="1" id_syceron="{syceron}" code_grammaire="{code}"'
    )
    if actor:
        attrs += f' id_acteur="{actor}"'
    if role:
        attrs += f' roledebat="{role}"'
    timed = "" if stime is None else f' stime="{stime}"'
    if speaker == NAMED:
        speaker = None if actor is None else NAMES.get(actor, f"M. Orateur {actor}")
    speakers = (
        "<orateurs/>"
        if speaker is None
        else f"<orateurs><orateur><nom>{speaker}</nom><qualite/></orateur></orateurs>"
    )
    return f"<paragraphe {attrs}>{speakers}<texte{timed}>{text}</texte></paragraphe>"


def sitting(
    *paragraphs: str, number: str = "1", legislature: str = "17", day: str = "20261126"
) -> bytes:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><compteRendu xmlns="{NS}"><uid>{UID}</uid>'
        f"<metadonnees><dateSeance>{day}090000000</dateSeance>"
        "<dateSeanceJour>jeudi 26 novembre 2026</dateSeanceJour>"
        f"<numSeanceJour>{number}</numSeanceJour><legislature>{legislature}</legislature>"
        "</metadonnees>"
        f'<contenu><point valeur_ptsodj="1">{"".join(paragraphs)}</point></contenu></compteRendu>'
    ).encode()


def adapter() -> SyceronAdapter:
    return SyceronAdapter(SPEAKERS, retrieved_at=RETRIEVED)


def texts(xml: bytes) -> list[tuple[str, str]]:
    return [(entry.person.wikidata_qid, entry.text) for entry in adapter().sitting(xml)]


# 1
def test_a_speech_cut_by_interruptions_is_one_statement() -> None:
    xml = sitting(
        para(1, "Début du discours.", stime=100.5),
        para(2, "Très bien !", actor="PA000002", code="INTERRUPTION_1_10", stime=110),
        para(3, "Suite du discours.", stime=115),
        para(4, "La parole est à M. Bruno Exemple.", actor="PA000009", role="president"),
    )

    assert texts(xml) == [("Q100000001", "Début du discours.\nSuite du discours.")]


# 2
def test_interruptions_are_never_statements() -> None:
    xml = sitting(
        para(1, "Très bien !", actor="PA000002", code="INTERRUPTION_1_10"),
        para(2, "C'est faux !", code="INTERRUPTION_1_10"),
    )

    assert texts(xml) == []


# 3
def test_the_chair_and_procedure_are_never_statements() -> None:
    xml = sitting(
        para(1, "La séance est ouverte.", role="president", code="OUV_SEAN_2_1"),
        para(2, "La parole est à Mme Alice Exemple.", role="president"),
        # The record's own note: an actor's ID, but no speaker named.
        para(3, "Je mets aux voix l'amendement no 1.", code="SCRUT_PUB_ADT_1_1", speaker=None),
    )

    assert texts(xml) == []


# 3b: found on the real archive (about 55 000 chair paragraphs carry no roledebat attribute)
@pytest.mark.parametrize("chair", ["Mme la présidente", "M. le président"])
def test_the_chair_is_known_by_its_title_even_without_roledebat(chair: str) -> None:
    xml = sitting(
        para(1, "La parole est à M. Bruno Exemple.", speaker=chair),
        para(2, "Quel est l'avis du gouvernement ?", speaker=chair),
        para(3, "Alice parle, depuis son banc.", speaker="Mme Alice Exemple"),
    )

    assert texts(xml) == [("Q100000001", "Alice parle, depuis son banc.")]


# 4
def test_stage_directions_are_removed_other_italics_kept() -> None:
    xml = sitting(
        para(
            1,
            "Bravo.<italique>(Applaudissements sur les bancs du groupe EX.)</italique>"
            " Je cite <italique>Ma Chanson</italique>.",
        ),
        para(2, "<italique>(Mêmes mouvements.)</italique>", actor=None, code="VOTE_ENS_PPR_S_2_50"),
        para(3, "Et je conclus."),
    )

    # The stage direction alone in its paragraph does not cut the speech either.
    assert texts(xml) == [("Q100000001", "Bravo. Je cite Ma Chanson.\nEt je conclus.")]


# 4b. The record often splits one stage direction over several italics (17th legislature).
def test_a_stage_direction_split_over_several_italics_is_left_out() -> None:
    xml = sitting(
        para(
            1,
            "Nous tiendrons. <italique>(Applaudissements</italique> <italique>sur les bancs"
            " du groupe EX.)</italique> Vous pouvez compter sur nous.<italique> (Exclamations sur"
            " les bancs du groupe EY. – M. Bruno Exemple</italique><italique> s’exclame.)"
            "</italique><br/>Je poursuis.",
        ),
        para(
            2,
            "<italique>(Mêmes</italique> <italique>mouvements.)</italique>",
            actor=None,
            code="VOTE_ENS_PPR_S_2_50",
        ),
        para(3, "Et je conclus."),
    )

    assert texts(xml) == [
        (
            "Q100000001",
            "Nous tiendrons. Vous pouvez compter sur nous.\nJe poursuis.\nEt je conclus.",
        )
    ]


# 4c. Other shapes met in the 17th legislature: italics joined by a dash or a full stop,
# parentheses outside the italics, the italics running into the next word.
@pytest.mark.parametrize(
    "direction",
    [
        "<italique>(Applaudissements sur les bancs du groupe EX. </italique>– <italique> Mme Alice"
        " Exemple applaudit également.)</italique>",
        "<italique>(Applaudissements sur les bancs du groupe EX. – M. Bruno Exemple applaudit"
        "</italique>.<italique>)</italique>",
        "<italique>(Sourires</italique>.)",
        "(<italique>Applaudissements sur les bancs du groupe EX.)</italique>",
        "(<italique>Exclamations sur les bancs du groupe EX.</italique>)",
        "(<italique>Mêmes mouvements</italique>)",
        "(<italique>Le temps de parole étant écoulé, Mme la présidente coupe le micro de"
        " l’orateur.</italique>)",
        # A reaction of the chamber is never the speaker's words, wherever the italics are.
        "(Applaudissements sur les bancs du groupe EX. – M<italique>. Bruno Exemple applaudit"
        " également.</italique>)",
        "(Rires sur les bancs du groupe EX.)",
    ],
)
def test_a_stage_direction_spread_around_the_italics_is_left_out(direction: str) -> None:
    xml = sitting(para(1, f"Nous tiendrons. {direction} Je poursuis."))

    assert texts(xml) == [("Q100000001", "Nous tiendrons. Je poursuis.")]


# 4d
def test_italics_running_into_the_next_word_keep_the_word() -> None:
    xml = sitting(para(1, "Nous tiendrons. <italique>(Applaudissements.) J</italique>e poursuis."))

    assert texts(xml) == [("Q100000001", "Nous tiendrons. Je poursuis.")]


# 4d bis
def test_a_reaction_inside_the_italics_of_a_quotation_is_left_out() -> None:
    xml = sitting(
        para(1, "Je conclus : <italique>alea jacta est\xa0! (Mêmes mouvements.)</italique> Merci.")
    )

    assert texts(xml) == [("Q100000001", "Je conclus : alea jacta est\xa0! Merci.")]


# 4e. Words of the speaker in italics stay, even in parentheses.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "La monnaie commune (<italique>European Currency Unit</italique>) a disparu.",
            "La monnaie commune (European Currency Unit) a disparu.",
        ),
        (
            "Lisez <italique>Le Journal (édition du soir)</italique> demain.",
            "Lisez Le Journal (édition du soir) demain.",
        ),
    ],
)
def test_italic_words_of_the_speaker_in_parentheses_are_kept(text: str, expected: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# 4f
@pytest.mark.parametrize(
    "text",
    [
        "le nucléaire <italique>(Applaudissements sur les bancs du groupe EX), </italique>notamment"
        " les réacteurs.",
        "le nucléaire <italique>(Applaudissements sur les bancs du groupe EX)</italique>, notamment"
        " les réacteurs.",
    ],
)
def test_punctuation_after_a_stage_direction_stays_with_the_words(text: str) -> None:
    assert texts(sitting(para(1, text))) == [
        ("Q100000001", "le nucléaire, notamment les réacteurs.")
    ]


# 4g. The spaces on both sides of a removed stage direction become one: the last of them, which is
# the record's own spacing before the next word (shapes of the 17th legislature).
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "la sécurité<italique> (Exclamations sur les bancs du groupe EX)\xa0</italique> : face"
            " aux casseurs.",
            "la sécurité : face aux casseurs.",
        ),
        (
            "toute la gauche<italique> (Exclamations sur les bancs du groupe EX)\xa0</italique>–"
            " demandée.",
            "toute la gauche\xa0– demandée.",
        ),
        (
            "les plus riches<italique> (Applaudissements sur les bancs du groupe EX)\xa0</italique>"
            " ; ni les autres.",
            "les plus riches ; ni les autres.",
        ),
        (
            "la fin<italique> (Applaudissements sur les bancs du groupe EX)\xa0</italique><br/>"
            "Ensuite.",
            "la fin\nEnsuite.",
        ),
    ],
)
def test_the_spaces_around_a_stage_direction_become_one(text: str, expected: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# 4h (review). The record sometimes leaves out the ")" of a reaction: it ends with its italics,
# and a parenthesis never closes on another line (a speaker's "a)" further on stays).
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Nous voterons contre. <italique>(Applaudissements sur les bancs du groupe EX."
            "</italique>",
            "Nous voterons contre.",
        ),
        (
            "Nous voterons contre. <italique>(Applaudissements</italique><italique> sur les bancs"
            "</italique> <italique>– M. Bruno Exemple applaudit</italique>"
            " <italique>aussi.</italique>",
            "Nous voterons contre.",
        ),
        (
            "Nous voterons contre. <italique>(Applaudissements sur les bancs du groupe EX."
            "</italique> Je poursuis.",
            "Nous voterons contre. Je poursuis.",
        ),
        (
            "Nous voterons contre. <italique>(Applaudissements sur les bancs du groupe EX."
            "</italique><br/>Premièrement, a) les retraites ; b) les salaires.",
            "Nous voterons contre.\nPremièrement, a) les retraites ; b) les salaires.",
        ),
    ],
)
def test_an_unclosed_reaction_ends_with_its_italics(text: str, expected: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# 4i (review). Two formulas of the record are stage directions wherever the italics fall in the
# parenthesis: an interjection "sur les bancs", and named deputies who applaud, exclaim, protest
# or stand up.
@pytest.mark.parametrize(
    "text",
    [
        "Je poursuis. (« <italique> Oh ! » sur les bancs du groupe EX.)</italique> Voilà.",
        "Je poursuis. (« Ah ! »<italique> sur plusieurs bancs du groupe EX)</italique> Voilà.",
        "Je poursuis. (« C’est faux ! » <italique>sur les bancs du groupe EX.)</italique> Voilà.",
        "Je poursuis. (M. Bruno Exemple lève le poing. – <italique>Mme Chloé Exemple applaudit.)"
        "</italique> Voilà.",
    ],
)
def test_interjections_and_named_deputies_are_left_out_wherever_the_italics_are(text: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", "Je poursuis. Voilà.")]


# 4l (second review). A parenthesis with no italics in or around it is never one of the formulas:
# it is the speaker's words, even when it opens with a civility or a quotation (the archive has no
# formula in roman type).
@pytest.mark.parametrize(
    "text",
    [
        "Je cite notre collègue (M. Exemple, qui proteste toujours, a tort) et je poursuis.",
        "Le ministre (Mme Exemple se lève tôt, paraît-il) se trompe.",
        "Mes collègues (MM. Exemple et Exemple applaudissent les mauvaises idées) ont tort.",
        "Le peuple a crié (« Liberté ! » sur les bancs des écoles) et je poursuis.",
    ],
)
def test_a_roman_parenthesis_that_looks_like_a_formula_is_the_speaker_s(text: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", text)]


# 4j (review). A stage direction in an italic run that the speaker's italic words, punctuation or
# another stage direction opened is left out; so is a denial of the chamber.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Je cite le<italique> Journal officiel. (M. Bruno Exemple applaudit.)</italique>"
            " Voilà.",
            "Je cite le Journal officiel. Voilà.",
        ),
        (
            "Je cite : « Nous tiendrons.<italique>\xa0» (Les députés du groupe EX se lèvent.)"
            "</italique> Voilà.",
            "Je cite : « Nous tiendrons.\xa0» Voilà.",
        ),
        (
            "Je poursuis.<italique> (Exclamations sur les bancs du groupe EX.) (M. le président"
            " coupe le micro de l’orateur.)</italique> Voilà.",
            "Je poursuis. Voilà.",
        ),
        (
            "le magazine<italique> Exemple (Dénégations et rires sur les bancs du groupe EX)"
            "</italique>, qui",
            "le magazine Exemple, qui",
        ),
    ],
)
def test_stage_directions_later_in_an_italic_run_are_left_out(text: str, expected: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# 4m (second review). What the speaker does ("L’orateur montre…") and a deputy named in full
# ("Madame Chloé Exemple opine") are stage directions too, after the speaker's italic words as well.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Dans<italique> Le Journal (L’orateur montre le magazine)</italique>,<italique>…"
            "</italique> il est écrit.",
            "Dans Le Journal,… il est écrit.",
        ),
        (
            "Dans<italique> Le Journal (L’oratrice montre le magazine.)</italique> il est écrit.",
            "Dans Le Journal il est écrit.",
        ),
        (
            "Le terme est excessif (<italique>Madame Chloé Exemple opine</italique>) ;"
            " je poursuis.",
            "Le terme est excessif ; je poursuis.",
        ),
        (
            "Le terme est excessif (<italique>Monsieur Bruno Exemple acquiesce.</italique>) Je"
            " poursuis.",
            "Le terme est excessif Je poursuis.",
        ),
    ],
)
def test_the_speaker_s_gestures_and_deputies_named_in_full_are_left_out(
    text: str, expected: str
) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# 4n (second review). The record sometimes leaves out the "(" of a reaction: an italic run that
# holds nothing but a reaction (after removed stage directions and dashes) and ends with ")" is
# left out; the speaker's own "a)" in italics stays.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Nous les démasquons aujourd’hui.<italique> Applaudissements sur les bancs du groupe"
            " EX. – Protestations sur les bancs du groupe EY.)</italique>",
            "Nous les démasquons aujourd’hui.",
        ),
        (
            "mais assumez ! <italique>(Applaudissements sur les bancs du groupe EX.) – Exclamations"
            " sur les bancs des groupes EY et EZ.) </italique>Voilà la réalité !",
            "mais assumez ! Voilà la réalité !",
        ),
        (
            "Voyez <italique>le point a) du texte</italique> et le point b).",
            "Voyez le point a) du texte et le point b).",
        ),
    ],
)
def test_a_reaction_whose_opening_parenthesis_is_missing_is_left_out(
    text: str, expected: str
) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# 4l (R09, found on the real archive in a point of order): the italics open inside the first word
# of the stage direction, after a space the record adds.
def test_a_stage_direction_whose_first_letter_is_outside_the_italics_is_left_out() -> None:
    text = (
        "Nous demandons des excuses. (A<italique> pplaudissements sur plusieurs bancs du groupe EX."
        " – Exclamations sur quelques bancs des groupes EY et EZ.)</italique>"
    )

    assert texts(sitting(para(1, text))) == [("Q100000001", "Nous demandons des excuses.")]


# 4o (S35, the 15th legislature). A reaction whose "(" the record left out may be split over several
# italics, as the others are.
def test_a_reaction_without_its_opening_parenthesis_over_several_italics_is_left_out() -> None:
    text = (
        "Vous vous trompez. <italique>Applaudissements sur les bancs du groupe EX</italique>"
        "<italique> et sur quelques bancs du groupe EY</italique><italique>.)</italique>"
        "<br/>Je poursuis."
    )

    assert texts(sitting(para(1, text))) == [("Q100000001", "Vous vous trompez.\nJe poursuis.")]


# 4p (S35, the 15th legislature). Named deputies who applaud, without the ")": the stage direction
# ends with its italics, as an unclosed reaction does. In roman type, it stays the speaker's.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Une reprise pour tous. <italique>(MM.</italique><italique> </italique><italique>"
            "Bruno Exemple et Denis Exemple applaudissent.</italique>",
            "Une reprise pour tous.",
        ),
        (
            "Une reprise pour tous. <italique>(Mme Chloé Exemple applaudit.</italique> Voilà.",
            "Une reprise pour tous. Voilà.",
        ),
        (
            "Je cite (<italique>M. Exemple</italique> dit qu’il applaudit, puis se tait.",
            "Je cite (M. Exemple dit qu’il applaudit, puis se tait.",
        ),
    ],
)
def test_unclosed_named_deputies_end_with_their_italics(text: str, expected: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# 4q (S35, the 15th legislature). All in roman type, a parenthesis is still the record's when it
# holds a reaction or an interjection on the benches of a political group, or when named deputies
# who applaud are its whole sentence.
@pytest.mark.parametrize(
    "direction",
    [
        "(« Ah ! » et applaudissements sur les bancs du groupe EX.)",
        "(Mmes et MM. les députés du groupe EX se lèvent et applaudissent longuement."
        " – Applaudissements sur les bancs des groupes EY et EZ.)",
        "(« Oui, des mots ! » sur les bancs du groupe EX)",
        "(«\xa0Ah\xa0!\xa0»sur quelques bancs des groupes EX et EY.)",
        "(Mme Chloé Exemple applaudit.)",
        "(MM. Bruno Exemple, Denis d’Exemple et Mme Chloé Exemple-Essai applaudissent.)",
    ],
)
def test_the_record_s_reactions_in_roman_type_are_left_out(direction: str) -> None:
    text = f"Je conclus. {direction}<br/>Je vous remercie."

    assert texts(sitting(para(1, text))) == [("Q100000001", "Je conclus.\nJe vous remercie.")]


# 4r (S35, the 15th legislature). "Mêmes mouvements." is the record's fixed note: in roman type and
# without its ")", it ends with its full stop, and the speaker's words go on after it.
def test_the_record_s_same_movements_note_without_its_closing_parenthesis_is_left_out() -> None:
    text = "Vous vous trompez ! (Mêmes mouvements. Notre but est simple."

    assert texts(sitting(para(1, text))) == [
        ("Q100000001", "Vous vous trompez ! Notre but est simple.")
    ]


# Guard of 4r: the same words in a sentence of the speaker.
def test_a_speaker_s_unclosed_parenthesis_about_the_same_movements_is_kept() -> None:
    text = "Les mêmes causes (Mêmes mouvements de fond, mêmes effets."

    assert texts(sitting(para(1, text))) == [("Q100000001", text)]


# 4s (S35, the whole archive of the 15th legislature): four slips of the record.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            "Une heure au minimum… <italique>(Nouvelles exclamations sur les bancs du groupe EX."
            "</italique><br/>Je poursuis.",
            "Une heure au minimum…\nJe poursuis.",
            id="a new reaction without its closing parenthesis",
        ),
        pytest.param(
            "C’est ma première. <italique>(Applaudissements sur les bancs du groupe EX.). –"
            " Exclamations sur les bancs du groupe EY.)</italique><br/>Je poursuis.",
            "C’est ma première.\nJe poursuis.",
            id="a full stop and a parenthesis too many between two reactions",
        ),
        pytest.param(
            "Je cite. (M. Bruno Exemple, rapporteur d’information, et Mme Chloé Exemple"
            " applaudissent.) Je poursuis.",
            "Je cite. Je poursuis.",
            id="a deputy named with a role, in roman type",
        ),
        pytest.param(
            "Je vous offre <italique>Les Trains d’exemple. (M.</italique><italique> </italique>"
            "<italique>Bruno Exemple montre un livre et le tend au ministre.) </italique>Voilà.",
            "Je vous offre Les Trains d’exemple. Voilà.",
            id="a gesture in the italics of a title",
        ),
    ],
)
def test_the_slips_of_the_15th_legislature_s_record_are_left_out(text: str, expected: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# Guard of 4s: a role in the speaker's parenthesis, and "montre" in words they quote in italics.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Un collègue (M. Exemple, rapporteur d’information, applaudit) me soutient.",
            "Un collègue (M. Exemple, rapporteur d’information, applaudit) me soutient.",
        ),
        (
            "Je lis : <italique>le débat (M. Exemple montre que c’est faux) continue</italique>.",
            "Je lis : le débat (M. Exemple montre que c’est faux) continue.",
        ),
    ],
)
def test_a_role_or_a_demonstration_in_the_speaker_s_words_is_kept(text: str, expected: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", expected)]


# Guard of 4q, with 4l: a speaker who talks of applause or of the benches in a parenthesis.
@pytest.mark.parametrize(
    "text",
    [
        "Votre succès (quelques applaudissements, tout au plus) ne trompe personne.",
        "Le vote (contesté sur les bancs du groupe EX comme ailleurs) est acquis.",
        "Le stade (des applaudissements sur les bancs des remplaçants) était plein.",
        "Un seul collègue (M. Exemple applaudit) me soutient.",
        "Un collègue (M. Exemple, que cela amuse, applaudit.) me soutient.",
    ],
)
def test_a_speaker_s_parenthesis_about_applause_or_benches_is_kept(text: str) -> None:
    assert texts(sitting(para(1, text))) == [("Q100000001", text)]


# 4k (review). A quotation in italic parentheses is the speaker's words.
def test_a_quotation_in_italic_parentheses_is_kept() -> None:
    text = "le roman (<italique>« Les Années Exemple »</italique>) est au programme."

    assert texts(sitting(para(1, text))) == [
        ("Q100000001", "le roman (« Les Années Exemple ») est au programme.")
    ]


# 5
def test_line_breaks_and_superscripts_stay_text() -> None:
    xml = sitting(
        para(1, "\n          L'article 1<exposant>er</exposant><br/>et la suite\n        "),
    )

    assert texts(xml) == [("Q100000001", "L'article 1er\net la suite")]


# 6
def test_another_speaker_or_agenda_point_ends_a_statement() -> None:
    xml = sitting(
        para(1, "Alice, premier point."),
        para(2, "Bruno, premier point.", actor="PA000002"),
        para(3, "Alice, encore le premier point."),
        para(4, "Alice, second point.", point=2),
    )

    assert texts(xml) == [
        ("Q100000001", "Alice, premier point."),
        ("Q100000002", "Bruno, premier point."),
        ("Q100000001", "Alice, encore le premier point."),
        ("Q100000001", "Alice, second point."),
    ]


# 7
def test_only_registry_speakers_give_entries_and_the_rest_are_counted() -> None:
    reader = adapter()

    entries = reader.sitting(
        sitting(
            para(1, "Un orateur hors registre.", actor="PA000003"),
            para(2, "Alice parle.", actor="PA000001"),
            para(3, "Encore hors registre.", actor="PA000004"),
            para(4, "Toujours le même.", actor="PA000004", point=2),
        )
    )

    assert [entry.person.wikidata_qid for entry in entries] == ["Q100000001"]
    assert reader.report.entries_by_person == {"Q100000001": 1}
    assert reader.report.skipped_speakers == {"PA000003": 1, "PA000004": 2}
    assert reader.report.sittings == 1


# 8
def test_an_entry_carries_its_sitting() -> None:
    [entry] = adapter().sitting(sitting(para(4239899, "Alice parle.")))

    assert entry.language == "fr"
    assert entry.spoken_at == PartialDate(date(2026, 11, 26), DatePrecision.DAY)
    assert (
        entry.source.url == f"https://www.assemblee-nationale.fr/dyn/17/comptes-rendus/seance/{UID}"
    )
    assert entry.source.kind is SourceKind.PARLIAMENT_RECORD
    assert entry.source.external_id == UID
    assert entry.source.title == "Compte rendu de la première séance du jeudi 26 novembre 2026"
    assert entry.source.publisher_domain == "assemblee-nationale.fr"
    assert entry.source.license is Licence.ETALAB_2_0
    assert entry.attribution.method is AttributionMethod.METADATA
    assert entry.attribution.evidence == "id_acteur=PA000001"
    assert entry.provenance.adapter == "an-syceron"
    assert entry.provenance.adapter_version == "7"  # 7: misfiled sittings (S35)
    assert entry.provenance.source_record_id == "4239899"
    assert entry.provenance.retrieved_at == RETRIEVED


# 8b: found on the real archive (50 sittings of the 17th legislature are the only one of their day)
def test_the_only_sitting_of_a_day_is_titled_as_such() -> None:
    [entry] = adapter().sitting(sitting(para(1, "Alice parle."), number="Unique"))

    assert entry.source.title == "Compte rendu de la séance unique du jeudi 26 novembre 2026"


# 9
def test_the_locator_runs_from_the_first_paragraph_to_the_next_speaker() -> None:
    timed, untimed = adapter().sitting(
        sitting(
            para(1, "Alice parle.", stime=100.5),
            para(2, "Bravo !", actor="PA000002", code="INTERRUPTION_1_10", stime=110),
            para(3, "Alice continue.", stime=115),
            para(4, "<italique>(Applaudissements.)</italique>", actor=None, code="X_2_1"),
            para(5, "La parole est à M. Bruno Exemple.", role="president", stime=130.25),
            para(6, "Bruno parle, et la séance s'arrête là.", actor="PA000002", stime=140),
        )
    )

    assert timed.locator is not None
    assert (timed.locator.start_ms, timed.locator.end_ms) == (100_500, 130_250)
    # Nothing timed after the last statement: no end, so no locator rather than half of one.
    assert untimed.locator is None


# 10
def test_invisible_characters_are_removed_and_counted() -> None:
    reader = adapter()

    [entry] = reader.sitting(sitting(para(1, "Alice" + chr(0x200B) + " parle.")))

    assert entry.text == "Alice parle."
    assert reader.report.removed_characters == 1


# 13
@pytest.mark.parametrize(
    "xml",
    [
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
        b"<compteRendu>&e;</compteRendu>",
        b"<compteRendu><uid>broken",
    ],
    ids=["external_entity", "malformed"],
)
def test_unsafe_or_broken_xml_is_refused(xml: bytes) -> None:
    with pytest.raises(SourceReadError):
        adapter().sitting(xml)


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "an"
FIRST, SECOND = "CRSANR5L17S9999O1N001", "CRSANR5L17S9999O1N002"
THIRD = "CRSANR5L17S9999O1N003"  # amendments, an oral question, a point of order (R09)


# 11
def test_every_fixture_entry_validates_and_holds_only_speech() -> None:
    reader = adapter()

    entries = reader.sitting((FIXTURES / f"{FIRST}.xml").read_bytes())

    assert [(entry.person.wikidata_qid, entry.text) for entry in entries] == [
        (
            "Q100000001",
            "Ces mots sont inventés pour le test : Alice Exemple ouvre son propos\n"
            "sur deux lignes.\n"
            "Elle cite l'article 1er et la chanson Ma Chanson.\n"
            "Alice Exemple termine son propos.",
        ),
        ("Q100000002", "Bruno Exemple répond, avec des mots inventés eux aussi."),
        ("Q100000002", "Sur le second point, Bruno Exemple reprend la parole."),
    ]
    assert [
        None if entry.locator is None else (entry.locator.start_ms, entry.locator.end_ms)
        for entry in entries
    ] == [(930_500, 975_250), (980_000, 1_000_000), (1_100_000, 1_200_000)]
    assert reader.report.skipped_speakers == {"PA000003": 1}
    for entry in entries:
        assert EntryV1.model_validate(entry.to_json_dict()) == entry


# 12
def test_every_sitting_of_a_zip_is_read_in_order(tmp_path: Path) -> None:
    archive = tmp_path / "syseron.xml.zip"
    with zipfile.ZipFile(archive, "w") as written:
        for uid in (FIRST, SECOND):
            written.write(FIXTURES / f"{uid}.xml", arcname=f"xml/compteRendu/{uid}.xml")
    reader = adapter()

    entries = list(reader.archive(archive))

    assert [entry.source.external_id for entry in entries] == [FIRST, FIRST, FIRST, SECOND]
    assert (
        entries[-1].source.title == "Compte rendu de la deuxième séance du jeudi 26 novembre 2026"
    )
    assert reader.report.sittings == 2
    assert reader.report.entries_by_person == {"Q100000001": 2, "Q100000002": 2}


def third_sitting() -> list[tuple[str, str]]:
    return [
        (entry.person.wikidata_qid, entry.text)
        for entry in adapter().sitting((FIXTURES / f"{THIRD}.xml").read_bytes())
    ]


# R09 (review M-04): only PAROLE_GENERIQUE was kept, about 3 M words of deputies were left out.
def test_an_amendment_defence_gives_an_entry() -> None:
    entries = third_sitting()

    assert (
        "Q100000001",
        "Cet amendement inventé pour le test, Alice Exemple le défend avec des mots inventés.",
    ) in entries
    # The rapporteur's answer too: the words of a deputy, whatever the code of the paragraph.
    assert (
        "Q100000002",
        "Défavorable : Bruno Exemple répond avec des mots inventés eux aussi.",
    ) in entries


def test_the_chair_and_interruptions_are_still_left_out() -> None:
    xml = sitting(
        para(
            1,
            "Sur l'amendement no 2, la parole est à M. Bruno Exemple.",
            role="president",
            code="DISC_ARTICLES_3_1",
            actor="PA000009",
            speaker="Mme la présidente",
        ),
        # A registered deputy in the chair, named by the title only.
        para(
            2,
            "Quel est l'avis du gouvernement ?",
            code="DISC_ARTICLES_3_9",
            speaker="Mme la présidente",
        ),
        para(3, "Très bien !", actor="PA000002", code="INTERRUPTION_1_10"),
        para(
            4, "La séance est suspendue.", actor="PA000002", code="SUSP_SEAN_PRES_1_1", speaker=None
        ),
        para(
            5,
            "Sur la question no 12, la parole est à Mme Alice Exemple.",
            code="QOSD_2_1",
            speaker="M. le président",
        ),
    )

    assert texts(xml) == []


# R09 (review m-07): the official ID alone decided who spoke; a wrong ID in Wikidata would have
# given another deputy's words to a person of the registry.
def test_a_speaker_whose_name_does_not_match_is_counted() -> None:
    reader = adapter()

    entries = reader.sitting(
        sitting(
            para(1, "Alice parle, nommée comme il faut."),
            para(2, "Ces mots ne sont pas les siens.", speaker="M. Bruno Exemple", point=2),
            para(3, "Alice, avec sa fonction.", speaker="Mme Alice Exemple, rapporteure", point=3),
        )
    )

    assert [entry.text for entry in entries] == [
        "Alice parle, nommée comme il faut.",
        "Alice, avec sa fonction.",
    ]
    assert reader.report.name_mismatches == {("PA000001", "M. Bruno Exemple"): 1}


def test_an_oral_question_gives_an_entry() -> None:
    entries = third_sitting()

    assert (
        "Q100000001",
        "Ma question, inventée pour le test, porte sur la piscine de la ville fictive.",
    ) in entries
    assert (
        "Q100000002",
        "Un rappel au règlement inventé : Bruno Exemple cite un article fictif.",
    ) in entries
    assert len(entries) == 4  # nothing of the chair, nor the suspension


# S35: the 16th legislature's archive holds a sitting of 1 February 2021 (the 15th's) under its own
# number, whose page does not exist; the 15th's archive holds the same words under their true one.
@pytest.mark.parametrize(
    ("legislature", "day"),
    [
        ("16", "20210201"),
        ("15", "20170620"),  # the eve of the 15th
        ("15", "20220622"),  # the first day of the 16th
        ("16", "20240610"),  # the day after the dissolution
        ("17", "20240717"),  # the eve of the 17th's opening
        ("14", "20160601"),  # a legislature whose dates the adapter does not know
    ],
)
def test_a_sitting_dated_outside_its_legislature_gives_no_entry_and_is_counted(
    legislature: str, day: str
) -> None:
    reader = adapter()

    entries = reader.sitting(sitting(para(1, "Des mots."), legislature=legislature, day=day))

    assert entries == []
    assert reader.report.misfiled_sittings == [UID]


# Guard of the test above: the first and the last days of a legislature are within it.
@pytest.mark.parametrize(
    ("legislature", "day"),
    [
        ("15", "20170621"),
        ("15", "20220621"),
        ("16", "20220622"),
        ("16", "20240609"),
        ("17", "20240718"),
        ("17", "20261126"),
    ],
)
def test_a_sitting_dated_within_its_legislature_gives_its_entries(
    legislature: str, day: str
) -> None:
    reader = adapter()

    entries = reader.sitting(sitting(para(1, "Des mots."), legislature=legislature, day=day))

    assert [entry.text for entry in entries] == ["Des mots."]
    assert reader.report.misfiled_sittings == []


# S35: the 16th legislature's records have the 17th's shape, under their own address.
def test_a_16th_legislature_sitting_gives_its_record_address() -> None:
    reader = adapter()

    entries = reader.sitting((FIXTURES / "16" / "CRSANR5L16S9999O1N001.xml").read_bytes())

    assert [(entry.person.wikidata_qid, entry.text) for entry in entries] == [
        ("Q100000001", "Des mots inventés pour la seizième législature."),
        ("Q100000002", "Bruno Exemple répond, toujours avec des mots inventés."),
    ]
    assert {entry.source.url for entry in entries} == {
        "https://www.assemblee-nationale.fr/dyn/16/comptes-rendus/seance/CRSANR5L16S9999O1N001"
    }
    assert [entry.spoken_at for entry in entries] == [
        PartialDate(date(2023, 3, 15), DatePrecision.DAY)
    ] * 2
    assert [
        None if entry.locator is None else (entry.locator.start_ms, entry.locator.end_ms)
        for entry in entries
    ] == [(110_000, 120_500), (130_000, 140_000)]


# S35: most paragraphs of the 15th legislature carry no time (98 %), and a question
# to the Government has its own code; a minister's function after the name does not hide the name.
def test_a_15th_legislature_sitting_without_times_gives_entries_without_a_span() -> None:
    reader = adapter()

    entries = reader.sitting((FIXTURES / "15" / "CRSANR5L15S9999O1N001.xml").read_bytes())

    assert [(entry.person.wikidata_qid, entry.text) for entry in entries] == [
        (
            "Q100000002",
            "Ma question, inventée pour le test, s’adresse à Mme la ministre de l’exemple.",
        ),
        ("Q100000001", "Ma réponse est inventée, elle aussi."),
        ("Q100000002", "Dans la discussion générale, Bruno Exemple dit d’autres mots inventés."),
    ]
    assert [entry.locator for entry in entries] == [None] * 3
    assert {entry.source.url for entry in entries} == {
        "https://www.assemblee-nationale.fr/dyn/15/comptes-rendus/seance/CRSANR5L15S9999O1N001"
    }
    assert reader.report.name_mismatches == {}


RAW = Path(__file__).resolve().parents[3] / "data" / "raw" / "an"
REAL_ARCHIVE = RAW / "17" / "syseron.xml.zip"


def real_archive(legislature: str, *values: object) -> ParameterSet:
    """A case on the local archive of a legislature, skipped when it is not downloaded."""
    path = RAW / legislature / "syseron.xml.zip"
    return pytest.param(
        path,
        *values,
        id=legislature,
        marks=pytest.mark.skipif(
            not path.exists(), reason=f"local archive data/raw/an/{legislature} not downloaded"
        ),
    )


class _Anyone:
    """Any speaker, under one placeholder QID, whatever the record calls them."""

    wikidata_qid = "Q1"

    def is_named(self, label: str) -> bool:
        return True


class _EverySpeaker(dict[str, Speaker]):
    """Maps any speaker to one placeholder, in memory only: the test checks the conversion."""

    def get(self, key: str, default: Speaker | None = None) -> Speaker:  # type: ignore[override]  # any key maps
        return _Anyone()


# 16 (S35: the 16th and the 15th legislatures too)
@pytest.mark.slow
@pytest.mark.parametrize(
    ("archive", "sittings", "misfiled"),
    [
        real_archive("17", 600, []),
        real_archive("16", 600, ["CRSANR5L16S2021O1N144"]),  # a sitting of the 15th
        real_archive("15", 214, []),  # those of the part read on 2026-12-24
    ],
)
def test_a_real_archive_converts(archive: Path, sittings: int, misfiled: list[str]) -> None:
    reader = SyceronAdapter(_EverySpeaker(), retrieved_at=RETRIEVED)

    count = sum(1 for _ in reader.archive(archive))  # each entry is validated when built

    assert reader.report.sittings >= sittings
    assert count > 10_000
    assert reader.report.misfiled_sittings == misfiled


# Reactions of the chamber, as the record writes them: never words of the speaker.
_CHAMBER_WORDS = (
    r"(?:Applaudissements|Vifs applaudissements|Exclamations|Vives exclamations|Protestations"
    r"|Vives protestations|Rires|Sourires|Murmures|Mouvements|Mêmes mouvements|Dénégations"
    r"|Le temps de parole)\b"
)
# A stage direction left in a statement: a reaction of the chamber (closed or not, or closed
# without its "(" after a sentence or a dash), an interjection "sur les bancs", named deputies
# who applaud, exclaim, protest or stand up, a deputy named in full, or the speaker's gestures.
_LEFTOVER = re.compile(
    rf"\((?:\s*{_CHAMBER_WORDS}"
    r"|[^()]*\bsur (?:les|des|plusieurs|quelques|divers|de nombreux|mêmes) bancs\b"
    r"|\s*(?:MM?\.|Mmes?|Madame|Monsieur)\s[^()]*\b(?:applaudi\w*|s’exclam\w*|protest\w*"
    r"|se lèv\w*|montre(?:nt)? (?:un|une|des))\b"
    r"|\s*(?:L’orat(?:eur|rice)|Madame|Monsieur)\s)"
    rf"|(?:[.!?…]\s+|–\s*){_CHAMBER_WORDS}[^()\n]*\)"
)


# 17
@pytest.mark.slow
@pytest.mark.parametrize("archive", [real_archive("17"), real_archive("16"), real_archive("15")])
def test_a_real_archive_leaves_no_stage_direction_in_a_statement(archive: Path) -> None:
    reader = SyceronAdapter(_EverySpeaker(), retrieved_at=RETRIEVED)

    leftovers = [
        match.group()
        for entry in reader.archive(archive)
        for match in _LEFTOVER.finditer(entry.text)
    ]

    assert leftovers == []


# 18 (R09, review M-04)
@pytest.mark.slow
@pytest.mark.skipif(not REAL_ARCHIVE.exists(), reason="local archive data/raw/an/17 not downloaded")
def test_the_real_archive_keeps_every_non_chair_speech_code() -> None:
    reader = SyceronAdapter(_EverySpeaker(), retrieved_at=RETRIEVED)

    words = sum(len(entry.text.split()) for entry in reader.archive(REAL_ARCHIVE))

    # Version 5 kept 14.03 M words (PAROLE_GENERIQUE only); the defences of amendments, the
    # questions and the points of order add about 2.9 M (16.96 M measured on 2026-12-08).
    assert words > 16_500_000
