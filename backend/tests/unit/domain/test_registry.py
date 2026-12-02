# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import date

import pytest
from pydantic import ValidationError

from paroles.domain.enums import DatePrecision, PersonKind, PublisherKind, TrustTier
from paroles.domain.registry import (
    BALANCED_FAMILIES,
    FamilyShortfall,
    PoliticalFamily,
    RegistryPerson,
    RegistryPublisher,
    balance_shortfalls,
    family_counts,
)


def _person(**overrides: object) -> RegistryPerson:
    data: dict[str, object] = {
        "qid": "Q1234567",
        "display_name": "Personne Exemple",
        "family": "center",
        "in_mvp_scope": True,
    }
    return RegistryPerson.model_validate(data | overrides)


def _publisher(**overrides: object) -> RegistryPublisher:
    data: dict[str, object] = {
        "domain": "exemple.example",
        "name": "Éditeur Exemple",
        "kind": "media",
        "trust_tier": "identified_media",
    }
    return RegistryPublisher.model_validate(data | overrides)


def _field(error: ValidationError) -> str:
    return ".".join(str(part) for part in error.errors()[0]["loc"])


def test_person_defaults() -> None:
    person = _person()

    assert person.family is PoliticalFamily.CENTER
    assert person.kind is PersonKind.POLITICIAN
    assert person.country_codes == ("FR",)
    assert person.overrides.match_aliases == ()
    assert person.overrides.affiliations == ()


def test_person_with_overrides() -> None:
    person = _person(
        country_codes=["FR", "BE"],
        overrides={
            "match_aliases": ["P. Exemple"],
            "affiliations": [
                {
                    "org_label": "Parti Exemple",
                    "org_wikidata_qid": "Q42",
                    "role": "member",
                    "start_date": date(2020, 1, 1),
                    "end_date": "2022-06-30",
                }
            ],
        },
    )

    assert person.country_codes == ("FR", "BE")
    assert person.overrides.match_aliases == ("P. Exemple",)
    affiliation = person.overrides.affiliations[0]
    assert affiliation.org_label == "Parti Exemple"
    assert affiliation.end_date == date(2022, 6, 30)


def test_entries_are_immutable() -> None:
    person = _person()

    with pytest.raises(ValidationError, match="frozen"):
        person.display_name = "Autre"  # type: ignore[misc]  # the write must fail at runtime


@pytest.mark.parametrize("qid", ["Q00000", "Q0", "Q", "q123", "123", "Q12a", " ", ""])
def test_person_refuses_an_invalid_qid(qid: str) -> None:
    with pytest.raises(ValidationError) as caught:
        _person(qid=qid)

    assert _field(caught.value) == "qid"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("display_name", ""),
        ("display_name", "   "),
        ("display_name", 12),
        ("family", "centre"),
        ("family", None),
        ("in_mvp_scope", "yes"),
        ("in_mvp_scope", 1),
        ("country_codes", []),
        ("country_codes", ["fr"]),
        ("country_codes", ["FRA"]),
        ("country_codes", "FR"),
    ],
)
def test_person_refuses_an_invalid_field(field: str, value: object) -> None:
    with pytest.raises(ValidationError) as caught:
        _person(**{field: value})

    assert _field(caught.value).split(".")[0] == field


@pytest.mark.parametrize("missing", ["qid", "display_name", "family", "in_mvp_scope"])
def test_person_requires_its_fields(missing: str) -> None:
    data = _person().model_dump(mode="json", exclude={missing, "overrides", "country_codes"})

    with pytest.raises(ValidationError) as caught:
        RegistryPerson.model_validate(data)

    assert _field(caught.value) == missing
    assert caught.value.errors()[0]["type"] == "missing"


def test_person_refuses_an_unknown_field() -> None:
    with pytest.raises(ValidationError) as caught:
        _person(familly="center")

    assert _field(caught.value) == "familly"
    assert caught.value.errors()[0]["type"] == "extra_forbidden"


def test_overrides_refuse_an_unknown_field() -> None:
    with pytest.raises(ValidationError) as caught:
        _person(overrides={"alias": ["P. Exemple"]})

    assert _field(caught.value) == "overrides.alias"


def test_affiliation_refuses_an_end_before_its_start() -> None:
    affiliation = {
        "org_label": "Parti Exemple",
        "start_date": "2022-01-01",
        "end_date": "2021-01-01",
    }

    with pytest.raises(ValidationError, match="end_date is before start_date") as caught:
        _person(overrides={"affiliations": [affiliation]})

    assert _field(caught.value) == "overrides.affiliations.0"


@pytest.mark.parametrize("name", ["start", "end"])
def test_affiliation_refuses_a_precision_without_its_date(name: str) -> None:
    affiliation = {"org_label": "Parti Exemple", f"{name}_precision": "year"}

    with pytest.raises(ValidationError, match=f"{name}_precision is set without {name}_date"):
        _person(overrides={"affiliations": [affiliation]})


def test_affiliation_accepts_a_precision_and_refuses_an_unknown_one() -> None:
    affiliation = {"org_label": "Parti Exemple", "start_date": "2020-01-01"}

    person = _person(overrides={"affiliations": [affiliation | {"start_precision": "month"}]})
    assert person.overrides.affiliations[0].start_precision is DatePrecision.MONTH
    with pytest.raises(ValidationError) as caught:
        _person(overrides={"affiliations": [affiliation | {"start_precision": "decade"}]})
    assert _field(caught.value) == "overrides.affiliations.0.start_precision"


def test_affiliation_requires_a_label() -> None:
    with pytest.raises(ValidationError) as caught:
        _person(overrides={"affiliations": [{"role": "member"}]})

    assert _field(caught.value) == "overrides.affiliations.0.org_label"


def test_publisher_defaults() -> None:
    publisher = _publisher()

    assert publisher.kind is PublisherKind.MEDIA
    assert publisher.trust_tier is TrustTier.IDENTIFIED_MEDIA
    assert publisher.allowlisted_for_av is False
    assert publisher.license is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("domain", "https://exemple.example"),
        ("domain", "exemple.example/page"),
        ("domain", "Exemple.example"),
        ("domain", "exemple"),
        ("domain", ""),
        ("name", ""),
        ("kind", "newspaper"),
        ("trust_tier", "trusted"),
        ("allowlisted_for_av", "true"),
        ("license", ""),
    ],
)
def test_publisher_refuses_an_invalid_field(field: str, value: object) -> None:
    with pytest.raises(ValidationError) as caught:
        _publisher(**{field: value})

    assert _field(caught.value) == field


def test_publisher_refuses_an_unknown_field() -> None:
    with pytest.raises(ValidationError) as caught:
        _publisher(trust="official")

    assert _field(caught.value) == "trust"


def _one_per_family() -> list[RegistryPerson]:
    return [
        _person(qid=f"Q{number}", family=family.value)
        for number, family in enumerate(PoliticalFamily, start=1)
    ]


def test_family_counts_lists_every_family() -> None:
    counts = family_counts([_person(), _person(qid="Q2"), _person(qid="Q3", family="right")])

    assert set(counts) == set(PoliticalFamily)
    assert counts[PoliticalFamily.CENTER] == 2
    assert counts[PoliticalFamily.RIGHT] == 1
    assert counts[PoliticalFamily.FAR_RIGHT] == 0


def test_balance_holds_when_every_partisan_family_reaches_the_minimum() -> None:
    assert balance_shortfalls(_one_per_family(), minimum=1) == ()


def test_balance_fails_for_a_family_under_the_minimum() -> None:
    persons = [person for person in _one_per_family() if person.family != PoliticalFamily.RIGHT]

    assert balance_shortfalls(persons, minimum=1) == (
        FamilyShortfall(family=PoliticalFamily.RIGHT, count=0, minimum=1),
    )


def test_balance_reports_every_family_under_the_minimum() -> None:
    shortfalls = balance_shortfalls(_one_per_family(), minimum=4)

    assert [shortfall.family for shortfall in shortfalls] == list(BALANCED_FAMILIES)
    assert {shortfall.count for shortfall in shortfalls} == {1}


def test_balance_counts_only_persons_in_mvp_scope() -> None:
    persons = [
        person
        if person.family != PoliticalFamily.LEFT_GREEN
        else person.model_copy(update={"in_mvp_scope": False})
        for person in _one_per_family()
    ]

    assert [shortfall.family for shortfall in balance_shortfalls(persons, minimum=1)] == [
        PoliticalFamily.LEFT_GREEN
    ]


def test_non_partisan_profiles_have_no_minimum() -> None:
    persons = [
        person for person in _one_per_family() if person.family != PoliticalFamily.NON_PARTISAN
    ]

    assert PoliticalFamily.NON_PARTISAN not in BALANCED_FAMILIES
    assert balance_shortfalls(persons, minimum=1) == ()


def test_a_minimum_of_zero_never_fails() -> None:
    assert balance_shortfalls([], minimum=0) == ()
