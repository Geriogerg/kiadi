# SPDX-License-Identifier: AGPL-3.0-or-later
"""The versioned stance prompt (roadmap S10, ADR-0017): its version, and what it tells the model."""

import re
from pathlib import Path

import pytest

from paroles.adapters.ml.stance_prompt import ANSWER_SCHEMA, StancePrompt

BASE = """<!-- section: system -->
Tu classes la relation entre un passage et l'hypothèse formulée par un utilisateur.
<!-- section: examples -->
Exemple : passage "Plantons des arbres."
<!-- section: user -->
Hypothèse : {hypothesis}
Passage : {passage}
Avant : {context_before}
Après : {context_after}
<!-- section: correction -->
Refusée : {reason}.
<!-- section: reasons -->
- not_json : un objet JSON
"""


def load(folder: Path, text: str = BASE, *, examples: bool = True, **options: object) -> str:
    path = folder / "stance_x.md"
    path.write_text(text, encoding="utf-8")
    return StancePrompt.load(path, examples=examples, **options).version  # type: ignore[arg-type]  # schema only, in a test


# S10-T21
def test_prompt_version_names_the_file_and_a_short_hash(tmp_path: Path) -> None:
    few_shot = load(tmp_path)
    zero_shot = load(tmp_path, examples=False)

    assert re.fullmatch(r"stance_x@[0-9a-f]{8}", few_shot)
    assert re.fullmatch(r"stance_x-zero@[0-9a-f]{8}", zero_shot)
    assert load(tmp_path) == few_shot


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Passage : {passage}", "Passage à juger : {passage}"),
        ("Refusée : {reason}.", "Refusée, recommence : {reason}."),
        ("- not_json : un objet JSON", "- not_json : un seul objet JSON"),
        ("Tu classes la relation", "Tu étiquettes la relation"),
    ],
)
def test_prompt_version_changes_with_any_part_of_the_request(
    tmp_path: Path, old: str, new: str
) -> None:
    assert load(tmp_path, BASE.replace(old, new)) != load(tmp_path)
    assert load(tmp_path, BASE.replace(old, new), examples=False) != load(tmp_path, examples=False)


def test_prompt_version_changes_with_the_answer_schema(tmp_path: Path) -> None:
    schema = {**ANSWER_SCHEMA, "required": ["label"]}

    assert load(tmp_path, schema=schema) != load(tmp_path)


def test_the_examples_version_only_the_few_shot_variant(tmp_path: Path) -> None:
    other = BASE.replace("Plantons des arbres.", "Replantons la forêt.")

    assert load(tmp_path, other) != load(tmp_path)
    assert load(tmp_path, other, examples=False) == load(tmp_path, examples=False)
