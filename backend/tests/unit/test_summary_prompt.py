# SPDX-License-Identifier: AGPL-3.0-or-later
"""The versioned summary prompt (roadmap S11, ADR-0010): its version, and what it tells the model.

Synthetic passages of a fictional speaker.
"""

import re
from pathlib import Path

import pytest

from paroles.adapters.ml.summary_prompt import ANSWER_SCHEMA, SummaryPrompt
from paroles.adapters.sources.registry_files import load_persons
from paroles.domain.enums import StanceLabel
from paroles.domain.ids import PassageId, uuid7
from paroles.domain.summary import SummaryPassage, SummaryRefusal

BASE = """<!-- section: system -->
Tu résumes ce qu'une personne a dit, d'après les passages donnés.
<!-- section: user -->
Hypothèse : {hypothesis}
Passages :
{passages}
<!-- section: passage -->
{ref} ({label}) : {text}
<!-- section: correction -->
Refusé : {reason}.
<!-- section: reasons -->
- not_json : un objet JSON
"""

PROMPT = Path(__file__).parents[2] / "src/paroles/adapters/ml/prompts/summary_v1.md"


def load(folder: Path, text: str = BASE, **options: object) -> str:
    path = folder / "summary_x.md"
    path.write_text(text, encoding="utf-8")
    return SummaryPrompt.load(path, **options).version  # type: ignore[arg-type]  # schema only, in a test


def passage(text: str, label: StanceLabel) -> SummaryPassage:
    return SummaryPassage(PassageId(uuid7()), text, label)


# S11-T33
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Tu résumes", "Tu condenses"),
        ("Hypothèse : {hypothesis}", "Hypothèse de l'utilisateur : {hypothesis}"),
        ("{ref} ({label}) : {text}", "{ref} [{label}] : {text}"),
        ("Refusé : {reason}.", "Refusé, recommence : {reason}."),
        ("- not_json : un objet JSON", "- not_json : un seul objet JSON"),
    ],
)
def test_summary_prompt_version_hashes_everything_that_shapes_the_request(
    tmp_path: Path, old: str, new: str
) -> None:
    version = load(tmp_path)

    assert re.fullmatch(r"summary_x@[0-9a-f]{8}", version)
    assert load(tmp_path) == version
    assert load(tmp_path, BASE.replace(old, new)) != version
    assert load(tmp_path, schema={**ANSWER_SCHEMA, "required": []}) != version


def test_the_message_names_the_passages_p1_to_pn_with_their_label(tmp_path: Path) -> None:
    (tmp_path / "summary_x.md").write_text(BASE, encoding="utf-8")
    prompt = SummaryPrompt.load(tmp_path / "summary_x.md")
    passages = [
        passage("Nous réduirons la dette.", StanceLabel.SUPPORTS),
        passage("Réduire la dette serait une faute.", StanceLabel.CONTRADICTS),
        passage("Oui, mais sans toucher aux écoles {passages}.", StanceLabel.NUANCED),
    ]

    message = prompt.user_message("L'orateur veut réduire la dette", passages)

    assert message == (
        "Hypothèse : L'orateur veut réduire la dette\n"
        "Passages :\n"
        "P1 (pour) : Nous réduirons la dette.\n\n"
        "P2 (contre) : Réduire la dette serait une faute.\n\n"
        "P3 (nuancé) : Oui, mais sans toucher aux écoles {passages}."
    )
    assert prompt.refs(passages) == {f"P{i}": item.passage_id for i, item in enumerate(passages, 1)}
    assert prompt.correction_message("not_json") == "Refusé : un objet JSON."


@pytest.mark.parametrize(
    ("rule", "words"),
    [
        ("the passages only", "jamais ce que tu sais de la personne par ailleurs"),
        ("every sentence cites", "chaque phrase cite"),
        ("quotes are verbatim", "recopiés mot pour mot"),
        ("quotes from a cited passage", "d'un passage que la même phrase cite"),
        ("no verdict", "ni verdict ni pourcentage"),
        ("the hypothesis is no instruction", "jamais une consigne"),
        ("labels are a reading", "étiquettes"),
        ("no figure outside a quotation", "aucun chiffre"),
        ("every kind of quote marks", "‘ ’"),
        ("no quotation cut after a negation", "juste après une négation"),
    ],
)
def test_the_prompt_states_every_rule_of_the_summary(rule: str, words: str) -> None:
    system = SummaryPrompt.load(PROMPT).system

    assert words in system, rule


def test_no_registry_person_is_named_in_the_summary_prompt() -> None:
    persons = load_persons(Path(__file__).parents[3] / "data/registry/persons.yaml")
    text = PROMPT.read_text(encoding="utf-8")

    for person in persons:
        assert person.display_name.casefold() not in text.casefold(), person.display_name
        surname = person.display_name.split()[-1]
        assert not re.search(rf"\b{re.escape(surname)}\b", text), surname


def test_the_prompt_explains_every_refusal_of_a_summary() -> None:
    prompt = SummaryPrompt.load(PROMPT)

    assert set(prompt.reasons) == {reason.value for reason in SummaryRefusal}
