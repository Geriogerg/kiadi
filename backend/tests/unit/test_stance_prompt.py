# SPDX-License-Identifier: AGPL-3.0-or-later
"""The versioned stance prompt (roadmap S10, ADR-0017): its version, and what it tells the model."""

import json
import re
from pathlib import Path

import pytest

from paroles.adapters.ml.stance_prompt import ANSWER_SCHEMA, StancePrompt
from paroles.adapters.sources.registry_files import load_persons
from paroles.domain.enums import StanceFlag, StanceLabel
from paroles.domain.stance import parse_stance_output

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


PROMPT = Path(__file__).parents[2] / "src/paroles/adapters/ml/prompts/stance_v1.md"
_EXAMPLE = re.compile(
    r"Hypothèse : (?P<hypothesis>.+)\nPassage : « (?P<passage>.+) »\nRéponse : (?P<answer>\{.+\})"
)


def examples() -> list[re.Match[str]]:
    full = StancePrompt.load(PROMPT, examples=True).system
    return list(_EXAMPLE.finditer(full))


# S10-T22
@pytest.mark.parametrize(
    ("rule", "words"),
    [
        ("the hypothesis is a user's, maybe false", "l'hypothèse formulée par un utilisateur"),
        ("the hypothesis may be false", "peut être fausse"),
        ("no outside knowledge", "jamais ce que tu sais de la personne par ailleurs"),
        ("the speaker's own position", "la position de la personne qui parle"),
        ("undecidable reported speech", "`nuanced` avec le drapeau `reported_speech`"),
        ("irony only when manifest", "seulement si l'ironie est manifeste"),
        ("unclear irony", "`nuanced` avec le drapeau `irony_suspected`"),
        ("condition", "sous réserve que"),
        ("doubt", "En cas de doute, `nuanced`"),
        ("worst error", "l'erreur la plus grave"),
        ("vague hypothesis", "trop vague pour être jugée"),
        ("context is for reading", "Le contexte sert seulement à lire le passage"),
        ("other speakers", "commence par le nom de son orateur"),
        ("evidence from the passage only", "recopié mot pour mot du passage à juger"),
    ],
)
def test_the_prompt_states_every_rule_of_the_annotation_guide(rule: str, words: str) -> None:
    system = StancePrompt.load(PROMPT, examples=False).system

    assert words in system, rule


@pytest.mark.parametrize(
    "name", [*(label.value for label in StanceLabel), *(f.value for f in StanceFlag)]
)
def test_the_prompt_defines_every_label_and_flag(name: str) -> None:
    system = StancePrompt.load(PROMPT, examples=False).system

    assert f"`{name}` :" in system


# S10-T23
def test_the_examples_cover_reported_speech_irony_condition_and_negation() -> None:
    found = examples()

    labels: set[StanceLabel] = set()
    flags: set[StanceFlag] = set()
    for example in found:
        result = parse_stance_output(example["answer"], example["passage"])  # evidence verbatim
        labels.add(result.label)
        flags.update(result.flags)
    assert len(found) >= 6
    assert labels == set(StanceLabel)
    assert {
        StanceFlag.REPORTED_SPEECH,
        StanceFlag.IRONY_SUSPECTED,
        StanceFlag.CONDITIONAL,
        StanceFlag.NEGATION_SCOPE,
    } <= flags


TESTS = Path(__file__).parents[1]
SMOKE = TESTS / "fixtures/stance/smoke.jsonl"
CASSETTES = TESTS / "cassettes/stance"


def committed_texts() -> dict[str, str]:
    """Every committed file that a prompt, a smoke case or a recorded exchange lives in."""
    files = [*PROMPT.parent.glob("stance_v*.md"), SMOKE, *sorted(CASSETTES.glob("*.jsonl"))]
    return {path.name: path.read_text(encoding="utf-8") for path in files}


# S10-T24
def test_no_registry_person_is_named_in_the_prompt_the_smoke_set_or_the_cassettes() -> None:
    persons = load_persons(Path(__file__).parents[3] / "data/registry/persons.yaml")
    names = {p.display_name for p in persons} | {
        alias for p in persons for alias in p.overrides.match_aliases
    }
    surnames = {p.display_name.split()[-1] for p in persons}

    for file_name, text in committed_texts().items():
        folded = text.casefold()
        for name in names:
            assert name.casefold() not in folded, f"{name} in {file_name}"
        for surname in surnames:
            assert not re.search(rf"\b{re.escape(surname)}\b", text), f"{surname} in {file_name}"


def test_the_prompt_examples_share_no_passage_or_hypothesis_with_the_smoke_set() -> None:
    cases = [json.loads(line) for line in SMOKE.read_text(encoding="utf-8").splitlines()]
    shown = examples()

    assert len(cases) == 30
    assert {c["passage"] for c in cases}.isdisjoint(e["passage"] for e in shown)
    assert {c["hypothesis"] for c in cases}.isdisjoint(e["hypothesis"] for e in shown)


# S10-T68 (evaluation review): GUIDE.md §5 flags `needs_context` when the context shown cannot
# decide; the classifier is shown the context of every smoke case, and a case that it cannot
# decide has no stable gold. The cases where the context decides are context cases, unflagged.
def test_no_smoke_case_is_flagged_as_needing_more_context_than_it_shows() -> None:
    cases = [json.loads(line) for line in SMOKE.read_text(encoding="utf-8").splitlines()]

    assert [c["case_id"] for c in cases if "needs_context" in c["gold_flags"]] == []
