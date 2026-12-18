# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import pytest

from paroles.adapters.sources.registry_files import load_persons, load_publishers, load_topics
from paroles.domain.enums import PersonKind
from paroles.domain.errors import RegistryError, RegistryIssue

PERSONS = """\
# a comment
persons:
  - qid: Q1234567
    display_name: Personne Exemple
    in_mvp_scope: true
  - qid: Q7654321
    display_name: Autre Exemple
    in_mvp_scope: false
    kind: politician
    country_codes: [FR, BE]
    overrides:
      match_aliases: [A. Exemple]
      affiliations:
        - org_label: Parti Exemple
          start_date: 2020-01-01
"""

PUBLISHERS = """\
publishers:
  - domain: exemple.example
    name: Éditeur Exemple
    kind: media
    trust_tier: identified_media
"""


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _issues(path: Path, *, publishers: bool = False) -> tuple[RegistryIssue, ...]:
    with pytest.raises(RegistryError) as caught:
        (load_publishers if publishers else load_persons)(path)
    return caught.value.issues


def test_load_persons(tmp_path: Path) -> None:
    persons = load_persons(_write(tmp_path, "persons.yaml", PERSONS))

    assert [person.qid for person in persons] == ["Q1234567", "Q7654321"]
    assert persons[0].country_codes == ("FR",)
    assert persons[1].kind is PersonKind.POLITICIAN
    assert persons[1].overrides.affiliations[0].org_label == "Parti Exemple"


def test_load_publishers(tmp_path: Path) -> None:
    publishers = load_publishers(_write(tmp_path, "publishers.yaml", PUBLISHERS))

    assert [publisher.domain for publisher in publishers] == ["exemple.example"]
    assert publishers[0].name == "Éditeur Exemple"


def test_an_invalid_field_is_reported_with_file_entry_and_field(tmp_path: Path) -> None:
    path = _write(tmp_path, "persons.yaml", PERSONS.replace("kind: politician", "kind: politicien"))

    (issue,) = _issues(path)

    assert issue.file == path.as_posix()
    assert issue.entry == "entry 2 (Q7654321)"
    assert issue.field == "kind"
    assert "politician" in issue.message
    assert str(issue).startswith(f"{path.as_posix()}: entry 2 (Q7654321): kind: ")


def test_every_problem_of_a_file_is_reported_at_once(tmp_path: Path) -> None:
    text = PERSONS.replace("qid: Q1234567", "qid: Q00000").replace(
        "start_date: 2020-01-01", "start_date: hier"
    )

    issues = _issues(_write(tmp_path, "persons.yaml", text))

    assert [(issue.entry, issue.field) for issue in issues] == [
        ("entry 1 (Q00000)", "qid"),
        ("entry 2 (Q7654321)", "overrides.affiliations.0.start_date"),
    ]


def test_a_missing_field_is_named(tmp_path: Path) -> None:
    path = _write(tmp_path, "persons.yaml", PERSONS.replace("    in_mvp_scope: true\n", ""))

    (issue,) = _issues(path)

    assert (issue.entry, issue.field) == ("entry 1 (Q1234567)", "in_mvp_scope")


def test_an_unknown_field_is_named(tmp_path: Path) -> None:
    path = _write(tmp_path, "persons.yaml", PERSONS.replace("in_mvp_scope: true", "scope: true"))

    issues = _issues(path)

    assert {issue.field for issue in issues} == {"in_mvp_scope", "scope"}


def test_a_duplicate_qid_is_refused(tmp_path: Path) -> None:
    path = _write(tmp_path, "persons.yaml", PERSONS.replace("Q7654321", "Q1234567"))

    (issue,) = _issues(path)

    assert (issue.entry, issue.field) == ("entry 2 (Q1234567)", "qid")
    assert issue.message == "duplicate of entry 1"


def test_an_x_account_is_never_under_two_persons(tmp_path: Path) -> None:
    # Compared without case, as X compares handles. An account excluded for one person may be
    # another's: Wikidata can give a person someone else's account. Invented handles.
    text = PERSONS.replace(
        "    in_mvp_scope: true\n",
        "    in_mvp_scope: true\n    overrides:\n      x_accounts: [Compte_Fictif]\n",
        1,
    ).replace(
        "      match_aliases: [A. Exemple]\n",
        "      match_aliases: [A. Exemple]\n"
        "      x_accounts: [autre_compte, compte_fictif]\n"
        "      x_accounts_excluded: [homonyme_1]\n",
    )
    shared_exclusion = PERSONS.replace(
        "    in_mvp_scope: true\n",
        "    in_mvp_scope: true\n    overrides:\n      x_accounts: [homonyme_1]\n",
        1,
    ).replace(
        "      match_aliases: [A. Exemple]\n",
        "      match_aliases: [A. Exemple]\n      x_accounts_excluded: [Homonyme_1]\n",
    )

    (issue,) = _issues(_write(tmp_path, "persons.yaml", text))
    persons = load_persons(_write(tmp_path, "other.yaml", shared_exclusion))

    assert (issue.entry, issue.field) == ("entry 2 (Q7654321)", "overrides.x_accounts")
    assert issue.message == "compte_fictif is already an X account of entry 1"
    assert persons[0].overrides.x_accounts == ("homonyme_1",)
    assert persons[1].overrides.x_accounts_excluded == ("Homonyme_1",)


def test_a_duplicate_domain_is_refused(tmp_path: Path) -> None:
    text = PUBLISHERS + PUBLISHERS.split("\n", 1)[1]

    (issue,) = _issues(_write(tmp_path, "publishers.yaml", text), publishers=True)

    assert (issue.entry, issue.field) == ("entry 2 (exemple.example)", "domain")


@pytest.mark.parametrize(
    "claimed",
    ["exemple.example", "videos.exemple.example"],
)
def test_a_host_is_never_another_publishers(tmp_path: Path, claimed: str) -> None:
    text = (
        PUBLISHERS.replace(
            "trust_tier: identified_media",
            "trust_tier: identified_media\n    hosts: [videos.exemple.example]",
        )
        + "  - domain: autre.example\n"
        "    name: Autre Exemple\n"
        "    kind: media\n"
        "    trust_tier: unverified\n"
        f"    hosts: [{claimed}]\n"
    )

    (issue,) = _issues(_write(tmp_path, "publishers.yaml", text), publishers=True)

    assert (issue.entry, issue.field) == ("entry 2 (autre.example)", "hosts")
    assert issue.message == f"{claimed} is already a host of entry 1"


def test_a_publishers_domain_is_never_another_publishers_host(tmp_path: Path) -> None:
    text = (
        PUBLISHERS.replace(
            "trust_tier: identified_media",
            "trust_tier: identified_media\n    hosts: [autre.example]",
        )
        + "  - domain: autre.example\n"
        "    name: Autre Exemple\n"
        "    kind: media\n"
        "    trust_tier: unverified\n"
    )

    (issue,) = _issues(_write(tmp_path, "publishers.yaml", text), publishers=True)

    assert (issue.entry, issue.field) == ("entry 2 (autre.example)", "domain")
    assert issue.message == "autre.example is already a host of entry 1"


def test_an_entry_without_identifier_is_named_by_its_position(tmp_path: Path) -> None:
    text = "persons:\n  - display_name: Personne Exemple\n    in_mvp_scope: true\n"

    (issue,) = _issues(_write(tmp_path, "persons.yaml", text))

    assert (issue.entry, issue.field) == ("entry 1", "qid")


def test_an_entry_that_is_not_a_set_of_fields_is_refused(tmp_path: Path) -> None:
    (issue,) = _issues(_write(tmp_path, "persons.yaml", "persons:\n  - Q1234567\n"))

    assert issue.entry == "entry 1"
    assert issue.message == "an entry must be a set of fields"


def test_a_missing_file_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "persons.yaml"

    (issue,) = _issues(path)

    assert str(issue) == f"{path.as_posix()}: file not found"


def test_invalid_yaml_is_reported_with_its_line(tmp_path: Path) -> None:
    path = _write(tmp_path, "persons.yaml", "persons:\n  - qid: [Q1\n")

    (issue,) = _issues(path)

    assert issue.message.startswith("invalid YAML: ")
    assert issue.entry is not None
    assert issue.entry.startswith("line ")


def test_a_file_that_is_not_utf8_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "persons.yaml"
    path.write_bytes("persons:\n  - display_name: Hélène\n".encode("latin-1"))

    (issue,) = _issues(path)

    assert issue.message.startswith("cannot read the file")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "- qid: Q1\n",
        "people: []\n",
        "persons: []\nextra: 1\n",
        "publishers:\n  - domain: a.example\n",
    ],
)
def test_the_top_level_key_is_required(tmp_path: Path, text: str) -> None:
    (issue,) = _issues(_write(tmp_path, "persons.yaml", text))

    assert issue.message == "the file must hold one top-level key, 'persons'"


@pytest.mark.parametrize("value", ["[]", "{}", "none", "3"])
def test_the_list_must_not_be_empty(tmp_path: Path, value: str) -> None:
    (issue,) = _issues(_write(tmp_path, "persons.yaml", f"persons: {value}\n"))

    assert (issue.field, issue.message) == ("persons", "must be a non-empty list")


TOPICS = """\
topics:
  - slug: sante
    label_fr: Santé
    definition_fr: L'hôpital, les soins, les médicaments et l'assurance maladie.
    examples:
      - Les urgences de nos hôpitaux manquent de lits.
  - slug: retraites
    label_fr: Retraites
    definition_fr: L'âge de départ, les pensions et le financement des régimes de retraite.
"""


def test_load_topics(tmp_path: Path) -> None:
    topics = load_topics(_write(tmp_path, "topics.yaml", TOPICS))

    assert [topic.slug for topic in topics] == ["sante", "retraites"]
    assert topics[0].examples == ("Les urgences de nos hôpitaux manquent de lits.",)
    assert topics[1].examples == ()


def test_topics_file_reports_every_problem(tmp_path: Path) -> None:
    text = (
        TOPICS
        + """\
  - slug: sante
    label_fr: Soins
    definition_fr: Une autre définition.
  - slug: pensions
    label_fr: retraites
    definition_fr: Les pensions.
  - slug: Mauvais Slug
    label_fr: Mauvais
    definition_fr: Une définition.
"""
    )
    path = _write(tmp_path, "topics.yaml", text)

    with pytest.raises(RegistryError) as caught:
        load_topics(path)

    assert [(issue.entry, issue.field) for issue in caught.value.issues] == [
        ("entry 3 (sante)", "slug"),  # the slug of entry 1
        ("entry 4 (pensions)", "label_fr"),  # the label of entry 2, case ignored
        ("entry 5 (Mauvais Slug)", "slug"),
    ]
    assert caught.value.issues[1].message == "same label as entry 2"
    assert all(issue.file == path.as_posix() for issue in caught.value.issues)
